"""Administration : listes des instruments et des classes proposées aux familles. Règles communes :
administration/views_admin.py.
"""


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
    SchoolClass,
)

# ---------------------------------------------------------------------------
# Listes : instruments et classes
# ---------------------------------------------------------------------------

# Chaque liste : le modèle, la colonne des rendez-vous où la valeur est recopiée en texte, et ses libellés.
LIST_KINDS = {
    "instruments": {
        "model": Instrument,
        "booking_field": "instrument",
        "title": "Instruments",
        "singular": "instrument",
        "new_label": "Nouvel instrument",
        "intro": (
            "Valeurs proposées dans le champ «\u00a0Instrument\u00a0» du formulaire de réservation. Dès qu'une valeur "
            "active existe, les familles et les agents choisissent dans une liste déroulante, sans saisie libre. "
            "Sans aucune valeur active, le champ reste une zone de texte libre."
        ),
    },
    "classes": {
        "model": SchoolClass,
        "booking_field": "class_name",
        "title": "Classes",
        "singular": "classe",
        "new_label": "Nouvelle classe",
        "intro": (
            "Valeurs proposées dans le champ «\u00a0Classe\u00a0» du formulaire de réservation. Dès qu'une valeur "
            "active existe, les familles et les agents choisissent dans une liste déroulante, sans saisie libre. "
            "Sans aucune valeur active, le champ reste une zone de texte libre."
        ),
    },
}


def list_config(kind):
    config = LIST_KINDS.get(kind)
    if config is None:
        raise Http404
    return config


def usage_counts(config):
    """{libellé en minuscules: nombre de rendez-vous} pour une liste (le rendez-vous garde le libellé en texte)."""
    field = config["booking_field"]
    counts = {}
    for row in Booking.objects.exclude(**{field: ""}).values(field).annotate(total=Count("id")):
        key = row[field].lower()
        counts[key] = counts.get(key, 0) + row["total"]
    return counts


def lists_url(kind):
    return f"{reverse('administration:lists')}#liste-{kind}"


@administrator_required
@require_http_methods(["GET", "POST"])
def lists(request):
    """Les deux listes sur une seule page, avec un formulaire d'ajout pour chacune."""
    posted_kind = request.POST.get("kind") if request.method == "POST" else None
    if request.method == "POST":
        list_config(posted_kind)  # 404 si le type de liste est inconnu
    add_forms = {}
    for kind, config in LIST_KINDS.items():
        data = posted_data(request) if kind == posted_kind else None
        add_forms[kind] = ListItemForm(data, model=config["model"], prefix=kind)
        add_forms[kind].fields["name"].label = config["new_label"]  # un libellé distinct par liste
    if posted_kind and add_forms[posted_kind].is_valid():
        config = list_config(posted_kind)
        model = config["model"]
        last = model.objects.order_by("-position").values_list("position", flat=True).first()
        item = model.objects.create(name=add_forms[posted_kind].cleaned_data["name"], position=(last or 0) + 1)
        log(request, "admin_list_item_created", list=posted_kind, item=item.name)
        messages.success(request, f"«\u00a0{item.name}\u00a0» est ajouté à la liste des {config['title'].lower()}.")
        return redirect(lists_url(posted_kind))

    sections = []
    for kind, config in LIST_KINDS.items():
        counts = usage_counts(config)
        items = list(config["model"].objects.all())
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
        "Instruments et classes",
        "Ces listes alimentent le formulaire de réservation. Une valeur déjà utilisée par un rendez-vous "
        "ne se supprime pas\u00a0: on la désactive, et elle disparaît du formulaire.",
        sections=sections,
        error_form=next((f for f in add_forms.values() if f.errors), None),
    )


@administrator_required
@require_http_methods(["GET", "POST"])
def list_item_edit(request, kind, pk):
    config = list_config(kind)
    item = get_object_or_404(config["model"], pk=pk)  # affichage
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
            editable.name, editable.active = new_name, new_active
            editable.save(update_fields=["name", "active"])
            log(request, "admin_list_item_updated", list=kind, item=item.pk, changes=changes)
            text = f"«\u00a0{new_name}\u00a0» est enregistré."
            if "name" in changes and used:
                text += (
                    f" Les {used} rendez-vous déjà pris gardent l'ancien libellé «\u00a0{item.name}\u00a0»\u00a0: "
                    "ils restent tels que la famille les a saisis."
                )
            messages.success(request, text)
        else:
            messages.info(request, "Aucune modification à enregistrer.")
        return redirect(lists_url(kind))
    return page(
        request,
        "administration/admin_list_item_form.html",
        "lists",
        f"Modifier {config['singular']} «\u00a0{item.name}\u00a0»",
        form=form,
        item=item,
        config=config,
        kind=kind,
        used=used,
    )


@administrator_required
@require_POST
def list_item_toggle(request, kind, pk):
    config = list_config(kind)
    with transaction.atomic():
        item = get_object_or_404(config["model"].objects.select_for_update(), pk=pk)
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
def list_item_move(request, kind, pk):
    config = list_config(kind)
    direction = request.POST.get("direction")
    if direction not in ("up", "down"):
        raise Http404
    move_item(config["model"], pk, direction)
    log(request, "admin_list_item_reordered", list=kind, item=pk, direction=direction)
    return redirect(return_url(request, lists_url(kind)))


@administrator_required
@require_http_methods(["GET", "POST"])
def list_item_delete(request, kind, pk):
    """Suppression d'une valeur jamais utilisée. Sinon : désactivation seulement."""
    config = list_config(kind)
    item = get_object_or_404(config["model"], pk=pk)
    used = usage_counts(config).get(item.name.lower(), 0)
    if used:
        messages.error(
            request,
            f"«\u00a0{item.name}\u00a0» est utilisé par {used} rendez-vous\u00a0: il ne peut pas être supprimé. "
            "Désactivez-le pour ne plus le proposer.",
        )
        return redirect(lists_url(kind))
    if request.method == "POST":
        name = item.name
        item.delete()
        log(request, "admin_list_item_deleted", list=kind, item=name)
        messages.success(request, f"«\u00a0{name}\u00a0» est supprimé de la liste.")
        return redirect(lists_url(kind))
    return confirmation_page(
        request,
        f"Supprimer «\u00a0{item.name}\u00a0»\u00a0?",
        f"Aucun rendez-vous n'utilise cette valeur de la liste des {config['title'].lower()}.",
        "Supprimer cette valeur",
        lists_url(kind),
        points=["Cette action est irréversible."],
        danger=True,
    )
