"""Administration, espace « Formulaire de réservation » (onglet Réglages) : les listes que les familles remplissent en
réservant, aujourd'hui les instruments. Règles communes : administration/views_admin.py.

Choix du propriétaire (version 0.7.0-rc2) : « des espaces bien dédiés, par exemple pour la création d'un formulaire,
pas tout mélanger ». La page n'a que ces listes ; une action principale par ligne (« Modifier »), les autres dans
« Autres actions » (élément details, sans script) : « Retirer du formulaire » / « Remettre dans le formulaire » et
« Supprimer cet instrument » ; l'ordre se change sur sa propre page (« Changer l'ordre », Monter / Descendre).

La classe n'est plus demandée (ni aux familles, ni aux agents) : son ancienne liste n'est plus gérée ici. Ses adresses
(« listes/classes/… ») ramènent à la page des instruments avec une explication, sans rien modifier ; la table
SchoolClass garde ses valeurs (export complet, anonymisation des anciens rendez-vous).

Supprimer un instrument :
- jamais utilisé : la ligne est supprimée ;
- utilisé par des rendez-vous : il est RETIRÉ de la liste (champ `retired`, inactif et caché de la page). Les
  rendez-vous gardent leur libellé en texte ; la ligne cachée sert à l'anonymisation, qui ne garde pour les
  statistiques qu'un instrument connu de la liste (notifications.services._anonymize_booking). Ajouter de nouveau le
  même libellé le remet dans la liste.
Renommer un instrument utilisé garde, de la même façon, son ancien libellé dans une ligne retirée.

Un libellé écrit autrement (« flute » pour « Flûte » : majuscules, accents, espaces) est le même instrument, ici
comme partout (core.instruments.comparable_label) : il compte dans le nombre de rendez-vous de « Flûte », empêche
d'ajouter « Flute » en double, et la ligne cachée « Flûte » le garde à l'anonymisation.
"""

import functools

from django.contrib import messages
from django.db import transaction
from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from administration.common import (
    confirmation_page,
    log,
    move_item,
    page,
    posted_data,
    return_url,
)
from administration.decorators import admin_access
from administration.forms_admin import ListItemForm
from core.instruments import comparable_label, same_label
from core.models import (
    Booking,
    Instrument,
)

# ---------------------------------------------------------------------------
# Liste des instruments
# ---------------------------------------------------------------------------

# Chaque liste : le modèle, la colonne des rendez-vous où la valeur est recopiée en texte, et ses libellés. Les adresses
# gardent le type de liste (« instruments ») : elles étaient partagées avec l'ancienne liste des classes.
LIST_KINDS = {
    "instruments": {
        "model": Instrument,
        "booking_field": "instrument",
        "title": "Instruments",
        "singular": "instrument",
        "the_singular": "l'instrument",  # titre de la page de modification : « Modifier l'instrument … »
        "new_label": "Nouvel instrument",
        "intro": (
            "Les familles et les agents choisissent l'instrument dans cette liste, dans cet ordre. Sans aucun "
            "instrument proposé, le champ «\u00a0Instrument\u00a0» reste une zone de texte libre."
        ),
    },
}

# Anciennes listes, plus gérées : leurs adresses ramènent à la page avec ce message.
RETIRED_KINDS = {
    "classes": (
        "La classe n'est plus demandée dans les formulaires de réservation\u00a0: sa liste n'est plus utilisée. "
        "Les classes saisies pour les anciens rendez-vous restent dans leur historique et dans l'export complet."
    ),
}


class RetiredList(Exception):  # noqa: N818 — signal interne : adresse d'une ancienne liste
    pass


def list_config(kind):
    if kind in RETIRED_KINDS:
        raise RetiredList(kind)
    config = LIST_KINDS.get(kind)
    if config is None:
        raise Http404
    return config


def known_list(view):
    """Vue d'une valeur de liste : 404 pour un type inconnu, retour à la page pour une ancienne liste."""

    @functools.wraps(view)
    def wrapper(request, kind, *args, **kwargs):
        try:
            list_config(kind)
        except RetiredList:
            messages.info(request, RETIRED_KINDS[kind])
            return redirect("administration:lists")
        return view(request, kind, *args, **kwargs)

    return wrapper


def shown_items(config):
    """Valeurs affichées sur la page (les instruments retirés de la liste sont cachés)."""
    return config["model"].objects.filter(retired=False)


def _labels_in_use(config):
    """[(libellé tel qu'enregistré dans les rendez-vous, nombre de rendez-vous)] pour une liste."""
    field = config["booking_field"]
    rows = Booking.objects.exclude(**{field: ""}).values(field).annotate(total=Count("id")).order_by()
    return [(row[field], row["total"]) for row in rows]


def usage_counts(config):
    """{forme comparable du libellé: nombre de rendez-vous} pour une liste (le rendez-vous garde le libellé en texte).

    Même comparaison que partout ailleurs (core.instruments.comparable_label) : un rendez-vous « flute » compte pour
    l'instrument « Flûte ». Lire le nombre d'une valeur avec `counts.get(comparable_label(nom), 0)`.
    """
    counts = {}
    for label, total in _labels_in_use(config):
        key = comparable_label(label)
        counts[key] = counts.get(key, 0) + total
    return counts


def usage_of(config, name):
    """(nombre de rendez-vous, libellés enregistrés) d'une valeur : « flute » compte pour « Flûte ».

    Les libellés (triés, sans doublon) servent à dire à l'administrateur comment les rendez-vous l'écrivent quand
    ce n'est pas exactement le libellé de la liste.
    """
    key = comparable_label(name)
    total, labels = 0, set()
    for label, count in _labels_in_use(config):
        if comparable_label(label) == key:
            total += count
            labels.add(label)
    return total, sorted(labels, key=lambda label: (comparable_label(label), label))


def other_spellings(name, labels):
    """Vrai si un rendez-vous écrit la valeur autrement que la liste (« flute » pour « Flûte »)."""
    return any(label != name for label in labels)


def quoted(labels):
    return ", ".join(f"«\u00a0{label}\u00a0»" for label in labels)


def spellings_note(used, labels):
    """Phrase qui donne les libellés enregistrés dans les rendez-vous (quand l'un d'eux s'écrit autrement)."""
    if len(labels) == 1:
        start = "Libellé enregistré dans ce rendez-vous" if used == 1 else "Libellé enregistré dans ces rendez-vous"
    else:
        start = "Libellés enregistrés dans ces rendez-vous"
    return f"{start}\u00a0: {quoted(labels)}."


def lists_url(kind):
    """La liste, à sa section (ancre) : liens « Retour », « Annuler », et retour de « Monter / Descendre » (sans
    message)."""
    return f"{reverse('administration:lists')}#liste-{kind}"


def lists_message_url():
    """La liste SANS ancre, après une action qui affiche un message (ajout, modification, retrait, suppression) : le
    message, en haut de page, reçoit le focus (core/static/resco/js/app.js) et un lecteur d'écran le lit. Avec une
    ancre, le navigateur ferait défiler la page jusqu'à la section APRÈS ce focus : le message serait hors de l'écran
    et le focus perdu."""
    return reverse("administration:lists")


def _next_position(model):
    last = model.objects.order_by("-position").values_list("position", flat=True).first()
    return (last or 0) + 1


def _put_back(model, retired, name):
    """Remet dans la liste un instrument retiré (même libellé), sous le libellé saisi, à la fin de la liste."""
    duplicates = same_label(model.objects.filter(retired=True).exclude(pk=retired.pk), name)
    duplicates.delete()  # lignes cachées en double : le libellé remis dans la liste les couvre (même comparaison)
    retired.name, retired.active, retired.retired = name, True, False
    retired.position = _next_position(model)
    retired.save(update_fields=["name", "active", "retired", "position"])
    return retired


@admin_access("settings_admin")
@require_http_methods(["GET", "POST"])
def lists(request):
    """La liste des instruments, avec son formulaire d'ajout."""
    posted_kind = request.POST.get("kind") if request.method == "POST" else None
    if request.method == "POST":
        try:
            list_config(posted_kind)  # 404 si le type de liste est inconnu
        except RetiredList:
            messages.info(request, RETIRED_KINDS[posted_kind])
            return redirect("administration:lists")
    add_forms = {}
    for kind, config in LIST_KINDS.items():
        data = posted_data(request) if kind == posted_kind else None
        add_forms[kind] = ListItemForm(data, model=config["model"], prefix=kind)
        add_forms[kind].fields["name"].label = config["new_label"]  # un libellé distinct par liste
    if posted_kind and add_forms[posted_kind].is_valid():
        config = list_config(posted_kind)
        model = config["model"]
        form = add_forms[posted_kind]
        name = form.cleaned_data["name"]
        with transaction.atomic():
            retired = form.retired_match()
            if retired is not None:
                item = _put_back(model, retired, name)
            else:
                item = model.objects.create(name=name, position=_next_position(model))
        log(request, "admin_list_item_created", list=posted_kind, item=item.name)
        messages.success(request, f"«\u00a0{item.name}\u00a0» est ajouté à la liste des {config['title'].lower()}.")
        return redirect(lists_message_url())

    sections = []
    for kind, config in LIST_KINDS.items():
        counts = usage_counts(config)
        items = list(shown_items(config))
        sections.append(
            {
                "kind": kind,
                "title": config["title"],
                "singular": config["singular"],
                "intro": config["intro"],
                "form": add_forms[kind],
                "rows": [{"item": item, "used": counts.get(comparable_label(item.name), 0)} for item in items],
                "order_url": reverse("administration:list_order", kwargs={"kind": kind}),
                "next_url": lists_message_url(),
            }
        )
    return page(
        request,
        "administration/admin_lists.html",
        "lists",
        "Formulaire de réservation",
        "Ce que les familles choisissent en réservant. Les rendez-vous déjà pris gardent toujours l'instrument choisi.",
        sections=sections,
        error_form=next((f for f in add_forms.values() if f.errors), None),
    )


@admin_access("settings_admin")
@require_safe
@known_list
def list_order(request, kind):
    """« Changer l'ordre » : une page avec « Monter » / « Descendre » (le numéro d'ordre ne se saisit plus).

    Chaque bouton poste vers list_item_move (POST + jeton CSRF), qui revient ici (champ « next »)."""
    config = list_config(kind)
    items = list(shown_items(config))
    rows = [
        {
            "pk": item.pk,
            "name": item.name,
            "retired": not item.active,
            "move_url": reverse("administration:list_item_move", kwargs={"kind": kind, "pk": item.pk}),
            "is_first": index == 0,
            "is_last": index == len(items) - 1,
        }
        for index, item in enumerate(items)
    ]
    return page(
        request,
        "administration/admin_list_order.html",
        "lists",
        f"Changer l'ordre des {config['title'].lower()}",
        "Les familles voient la liste dans cet ordre. Chaque bouton déplace l'instrument d'une place.",
        rows=rows,
        kind=kind,
        config=config,
        here=reverse("administration:list_order", kwargs={"kind": kind}),
        back_url=lists_url(kind),
        back_label="Retour au formulaire de réservation",
        list_label=f"{config['title']}, dans l'ordre où les familles les voient",
        retired_label="Retiré",
        empty_title="Aucun instrument dans la liste",
    )


def renamed_note(old_name, used, labels):
    """Suite du message après le renommage d'une valeur utilisée : les rendez-vous gardent le libellé enregistré."""
    if other_spellings(old_name, labels):  # « flute » pour « Flûte » : chacun garde SON libellé
        singular = f"Le rendez-vous déjà pris garde son libellé {quoted(labels)}"
        plural = f"Les {used} rendez-vous déjà pris gardent leur libellé ({quoted(labels)})"
    else:
        old_label = f"«\u00a0{old_name}\u00a0»"
        singular = f"Le rendez-vous déjà pris garde l'ancien libellé {old_label}"
        plural = f"Les {used} rendez-vous déjà pris gardent l'ancien libellé {old_label}"
    if used == 1:  # accord selon le nombre
        return f" {singular}\u00a0: il reste tel qu'il a été saisi."
    return f" {plural}\u00a0: ils restent tels qu'ils ont été saisis."


@admin_access("settings_admin")
@require_http_methods(["GET", "POST"])
@known_list
def list_item_edit(request, kind, pk):
    config = list_config(kind)
    item = get_object_or_404(shown_items(config), pk=pk)  # affichage
    editable = config["model"].objects.get(pk=pk)
    form = ListItemForm(posted_data(request), model=config["model"], instance=editable)
    used, labels = usage_of(config, item.name)
    if request.method == "POST" and form.is_valid():
        new_name, new_active = form.cleaned_data["name"], form.cleaned_data["active"]
        changes = {}
        if new_name != item.name:
            changes["name"] = {"old": item.name, "new": new_name}
        if new_active != item.active:
            changes["active"] = {"old": item.active, "new": new_active}
        if changes:
            model = config["model"]
            with transaction.atomic():
                if "name" in changes:
                    # Lignes retirées qui portent le nouveau libellé : il les couvre désormais (même comparaison).
                    same_label(model.objects.filter(retired=True).exclude(pk=pk), new_name).delete()
                editable.name, editable.active = new_name, new_active
                editable.save(update_fields=["name", "active"])
                keep_old_name = (
                    "name" in changes
                    and used
                    and comparable_label(item.name) != comparable_label(new_name)
                    and not same_label(model.objects.exclude(pk=pk), item.name).exists()
                )
                if keep_old_name:
                    # Les rendez-vous gardent l'ancien libellé : il reste connu de la liste, caché (anonymisation).
                    model.objects.create(name=item.name, active=False, retired=True, position=item.position)
            log(request, "admin_list_item_updated", list=kind, item=item.pk, changes=changes)
            text = f"«\u00a0{new_name}\u00a0» est enregistré."
            if "name" in changes and used:
                text += renamed_note(item.name, used, labels)
            messages.success(request, text)
        else:
            messages.info(request, "Aucune modification à enregistrer.")
        return redirect(lists_message_url())
    return page(
        request,
        "administration/admin_list_item_form.html",
        "lists",
        f"Modifier {config['the_singular']} «\u00a0{item.name}\u00a0»",
        form=form,
        item=item,
        config=config,
        kind=kind,
        used=used,
        spellings=spellings_note(used, labels) if other_spellings(item.name, labels) else "",
    )


@admin_access("settings_admin", write=True)
@require_POST
@known_list
def list_item_toggle(request, kind, pk):
    """« Retirer du formulaire » / « Remettre dans le formulaire » (POST + jeton CSRF, sans confirmation).

    Le champ « active » (« 1 » ou « 0 »), envoyé par les boutons, dit l'état voulu : un double envoi, un second onglet
    ou une page qui n'est plus à jour (un collègue vient d'agir) ne défait pas l'action. Si l'instrument est déjà dans
    cet état, rien n'est enregistré ni inscrit au journal, et un message le dit. Sans ce champ (ancien formulaire),
    l'état est inversé, comme avant (même règle que views_teachers.teacher_toggle)."""
    config = list_config(kind)
    wanted = request.POST.get("active")
    with transaction.atomic():
        item = get_object_or_404(shown_items(config).select_for_update(), pk=pk)
        target = (wanted == "1") if wanted in ("0", "1") else not item.active
        changed = target != item.active
        if changed:
            item.active = target
            item.save(update_fields=["active"])
    if not changed:
        if item.active:
            messages.info(request, f"«\u00a0{item.name}\u00a0» est déjà dans le formulaire de réservation.")
        else:
            messages.info(request, f"«\u00a0{item.name}\u00a0» est déjà retiré du formulaire de réservation.")
        return redirect(return_url(request, lists_message_url()))
    log(request, "admin_list_item_activation", list=kind, item=item.name, active=item.active)
    if item.active:
        messages.success(request, f"«\u00a0{item.name}\u00a0» est remis dans le formulaire de réservation.")
    else:
        messages.success(
            request,
            f"«\u00a0{item.name}\u00a0» est retiré du formulaire de réservation. Les rendez-vous déjà pris le gardent.",
        )
    return redirect(return_url(request, lists_message_url()))


@admin_access("settings_admin", write=True)
@require_POST
@known_list
def list_item_move(request, kind, pk):
    config = list_config(kind)
    direction = request.POST.get("direction")
    if direction not in ("up", "down"):
        raise Http404
    move_item(config["model"], pk, direction, queryset=shown_items(config))
    log(request, "admin_list_item_reordered", list=kind, item=pk, direction=direction)
    return redirect(return_url(request, lists_url(kind)))


@admin_access("settings_admin", write=True)
@require_http_methods(["GET", "POST"])
@known_list
def list_item_delete(request, kind, pk):
    """Suppression d'une valeur. Jamais utilisée : supprimée. Utilisée : retirée de la liste (voir l'en-tête)."""
    config = list_config(kind)
    item = get_object_or_404(shown_items(config), pk=pk)
    used, labels = usage_of(config, item.name)
    if request.method == "POST":
        name = item.name
        with transaction.atomic():
            locked = get_object_or_404(shown_items(config).select_for_update(), pk=pk)
            used, labels = usage_of(config, locked.name)
            if used:
                locked.active, locked.retired = False, True
                locked.save(update_fields=["active", "retired"])
            else:
                locked.delete()
        log(request, "admin_list_item_deleted", list=kind, item=name, used=used)
        text = f"«\u00a0{name}\u00a0» est supprimé de la liste."
        if used:
            exact = not other_spellings(name, labels)
            if used == 1:  # accord selon le nombre
                text += f" Le rendez-vous qui l'utilise garde {'ce' if exact else 'son'} libellé."
            else:
                text += f" Les {used} rendez-vous qui l'utilisent gardent {'ce' if exact else 'leur'} libellé."
            text += " Pour le proposer de nouveau, ajoutez-le à la liste."
        messages.success(request, text)
        return redirect(lists_message_url())
    if used:
        label = f"«\u00a0{item.name}\u00a0»"
        exact = not other_spellings(item.name, labels)
        if used == 1:  # accord selon le nombre
            lead = (
                f"1 rendez-vous utilise {label}. Il garde {'ce' if exact else 'son'} libellé, dans sa fiche, les "
                "rapports et les exports."
            )
        else:
            lead = (
                f"{used} rendez-vous utilisent {label}. Ils gardent {'ce' if exact else 'leur'} libellé, dans leur "
                "fiche, les rapports et les exports."
            )
        lead += " L'instrument ne sera plus proposé aux familles ni aux agents."
        points = [] if exact else [spellings_note(used, labels)]
        points += [
            "Pour le retirer seulement pour un temps, choisissez plutôt «\u00a0Retirer du formulaire\u00a0».",
            "Pour le proposer de nouveau plus tard, ajoutez-le à la liste avec le même libellé.",
        ]
    else:
        lead = f"Aucun rendez-vous n'utilise {config['the_singular']} «\u00a0{item.name}\u00a0»."
        points = ["Cette action est irréversible."]
    return confirmation_page(
        request,
        f"Supprimer «\u00a0{item.name}\u00a0»\u00a0?",
        lead,
        f"Supprimer cet {config['singular']}",
        lists_url(kind),
        points=points,
        danger=True,
        section="lists",
    )
