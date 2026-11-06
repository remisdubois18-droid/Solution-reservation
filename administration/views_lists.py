"""Administration : liste des instruments proposés dans le formulaire de réservation. Règles communes :
administration/views_admin.py.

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
"""

import functools

from django.contrib import messages
from django.db import transaction
from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST

from administration.common import (
    confirmation_page,
    log,
    move_item,
    page,
    posted_data,
    return_url,
)
from administration.decorators import administrator_required
from administration.forms_admin import ListItemForm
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
            "Valeurs proposées dans le champ «\u00a0Instrument\u00a0» du formulaire de réservation, dans cet ordre. "
            "Dès qu'une valeur active existe, les familles et les agents choisissent dans une liste déroulante, "
            "sans saisie libre. Sans aucune valeur active, le champ reste une zone de texte libre."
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


def usage_counts(config):
    """{libellé en minuscules: nombre de rendez-vous} pour une liste (le rendez-vous garde le libellé en texte)."""
    field = config["booking_field"]
    counts = {}
    for row in Booking.objects.exclude(**{field: ""}).values(field).annotate(total=Count("id")).order_by():
        key = row[field].lower()
        counts[key] = counts.get(key, 0) + row["total"]
    return counts


def lists_url(kind):
    return f"{reverse('administration:lists')}#liste-{kind}"


def _next_position(model):
    last = model.objects.order_by("-position").values_list("position", flat=True).first()
    return (last or 0) + 1


def _put_back(model, retired, name):
    """Remet dans la liste un instrument retiré (même libellé), sous le libellé saisi, à la fin de la liste."""
    duplicates = model.objects.filter(name__iexact=name, retired=True).exclude(pk=retired.pk)
    duplicates.delete()  # lignes cachées en double : le libellé remis dans la liste les couvre (même comparaison)
    retired.name, retired.active, retired.retired = name, True, False
    retired.position = _next_position(model)
    retired.save(update_fields=["name", "active", "retired", "position"])
    return retired


@administrator_required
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
        return redirect(lists_url(posted_kind))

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
                "rows": [
                    {
                        "item": item,
                        "used": counts.get(item.name.lower(), 0),
                        "is_first": index == 0,
                        "is_last": index == len(items) - 1,
                    }
                    for index, item in enumerate(items)
                ],
            }
        )
    return page(
        request,
        "administration/admin_lists.html",
        "lists",
        "Instruments",
        "Cette liste alimente le formulaire de réservation. Vous pouvez ajouter, renommer, désactiver, supprimer et "
        "changer l'ordre des instruments\u00a0: les rendez-vous déjà pris gardent toujours l'instrument choisi.",
        sections=sections,
        error_form=next((f for f in add_forms.values() if f.errors), None),
    )


@administrator_required
@require_http_methods(["GET", "POST"])
@known_list
def list_item_edit(request, kind, pk):
    config = list_config(kind)
    item = get_object_or_404(shown_items(config), pk=pk)  # affichage
    editable = config["model"].objects.get(pk=pk)
    form = ListItemForm(posted_data(request), model=config["model"], instance=editable)
    used = usage_counts(config).get(item.name.lower(), 0)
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
                    model.objects.filter(name__iexact=new_name, retired=True).exclude(pk=pk).delete()
                editable.name, editable.active = new_name, new_active
                editable.save(update_fields=["name", "active"])
                keep_old_name = (
                    "name" in changes
                    and used
                    and item.name.lower() != new_name.lower()
                    and not model.objects.filter(name__iexact=item.name).exists()
                )
                if keep_old_name:
                    # Les rendez-vous gardent l'ancien libellé : il reste connu de la liste, caché (anonymisation).
                    model.objects.create(name=item.name, active=False, retired=True, position=item.position)
            log(request, "admin_list_item_updated", list=kind, item=item.pk, changes=changes)
            text = f"«\u00a0{new_name}\u00a0» est enregistré."
            if "name" in changes and used:
                old_label = f"«\u00a0{item.name}\u00a0»"
                if used == 1:  # accord selon le nombre
                    text += (
                        f" Le rendez-vous déjà pris garde l'ancien libellé {old_label}\u00a0: il reste tel qu'il a "
                        "été saisi."
                    )
                else:
                    text += (
                        f" Les {used} rendez-vous déjà pris gardent l'ancien libellé {old_label}\u00a0: ils restent "
                        "tels qu'ils ont été saisis."
                    )
            messages.success(request, text)
        else:
            messages.info(request, "Aucune modification à enregistrer.")
        return redirect(lists_url(kind))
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
    )


@administrator_required
@require_POST
@known_list
def list_item_toggle(request, kind, pk):
    config = list_config(kind)
    with transaction.atomic():
        item = get_object_or_404(shown_items(config).select_for_update(), pk=pk)
        item.active = not item.active
        item.save(update_fields=["active"])
    log(request, "admin_list_item_activation", list=kind, item=item.name, active=item.active)
    if item.active:
        messages.success(request, f"«\u00a0{item.name}\u00a0» est de nouveau proposé dans le formulaire.")
    else:
        messages.success(request, f"«\u00a0{item.name}\u00a0» n'est plus proposé dans le formulaire.")
    return redirect(return_url(request, lists_url(kind)))


@administrator_required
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


@administrator_required
@require_http_methods(["GET", "POST"])
@known_list
def list_item_delete(request, kind, pk):
    """Suppression d'une valeur. Jamais utilisée : supprimée. Utilisée : retirée de la liste (voir l'en-tête)."""
    config = list_config(kind)
    item = get_object_or_404(shown_items(config), pk=pk)
    used = usage_counts(config).get(item.name.lower(), 0)
    if request.method == "POST":
        name = item.name
        with transaction.atomic():
            locked = get_object_or_404(shown_items(config).select_for_update(), pk=pk)
            used = usage_counts(config).get(locked.name.lower(), 0)
            if used:
                locked.active, locked.retired = False, True
                locked.save(update_fields=["active", "retired"])
            else:
                locked.delete()
        log(request, "admin_list_item_deleted", list=kind, item=name, used=used)
        text = f"«\u00a0{name}\u00a0» est supprimé de la liste."
        if used:
            if used == 1:  # accord selon le nombre
                text += " Le rendez-vous qui l'utilise garde ce libellé."
            else:
                text += f" Les {used} rendez-vous qui l'utilisent gardent ce libellé."
            text += " Pour le proposer de nouveau, ajoutez-le à la liste."
        messages.success(request, text)
        return redirect(lists_url(kind))
    if used:
        label = f"«\u00a0{item.name}\u00a0»"
        if used == 1:  # accord selon le nombre
            lead = f"1 rendez-vous utilise {label}. Il garde ce libellé, dans sa fiche, les rapports et les exports."
        else:
            lead = (
                f"{used} rendez-vous utilisent {label}. Ils gardent ce libellé, dans leur fiche, les rapports et "
                "les exports."
            )
        lead += " L'instrument ne sera plus proposé aux familles ni aux agents."
        points = [
            "Pour le retirer seulement pour un temps, choisissez plutôt «\u00a0Désactiver\u00a0» dans la liste.",
            "Pour le proposer de nouveau plus tard, ajoutez-le à la liste avec le même libellé.",
        ]
    else:
        lead = f"Aucun rendez-vous n'utilise cette valeur de la liste des {config['title'].lower()}."
        points = ["Cette action est irréversible."]
    return confirmation_page(
        request,
        f"Supprimer «\u00a0{item.name}\u00a0»\u00a0?",
        lead,
        "Supprimer cette valeur",
        lists_url(kind),
        points=points,
        danger=True,
    )
