"""Catégories de l'agenda, page « Catégorie, couleur et rappel » d'un élément, feuille des teintes et rappels.

Version 0.6.0, demande du propriétaire (règles métier : core/services/categories.py).

- « Catégories de l'agenda » (`category_list`, ajout, modification, suppression) : un professeur crée les catégories de
  SON agenda, un agent qui gère un agenda aussi ; un administrateur crée en plus des catégories COMMUNES à tous. Un
  lecteur n'a pas accès à ces pages (403) : il ne crée ni ne modifie rien. Supprimer une catégorie remet ses éléments
  dans leur catégorie de base (page de confirmation, sans script).
- « Catégorie, couleur et rappel » (`item_look`) d'un rendez-vous, d'un créneau personnel, d'une ouverture ou d'une
  fermeture : seulement pour un agent qui GÈRE l'agenda de l'élément (403 sinon ; 404 hors de ses agendas, sans rien
  révéler). Le rappel est propre à l'agent qui le choisit.
- Feuille des teintes (`tints_css`) : une règle de variables CSS par couleur demandée, calculée à partir de couleurs
  revérifiées (core.teacher_colors.case_colors : texte lisible, bordure visible). L'agenda la charge avec la liste des
  couleurs de ses cases : jamais d'attribut « style » (CSP).
- Rappels (`agenda_reminders`) : liste JSON des rappels de l'agent pour les 25 prochaines heures, lue par
  staff/static/staff/rappels.js quand l'agenda est ouvert. Droits relus à chaque appel.

Toute modification se fait en POST avec le jeton CSRF, limitée comme les autres actions (too_many_actions), et notée
au journal de sécurité, sans le nom des catégories (texte libre) ni aucune couleur.
"""

import re
from urllib.parse import urlencode

from django.contrib import messages
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_safe

from core import permissions, security, teacher_colors, timeutils
from core.francais import de
from core.models import AgendaCategory, AvailabilityException, Booking, PersonalSlot, Teacher
from core.services import booking as booking_service
from core.services import categories, personal
from staff.common import message_page, next_url_of, permissions_of, too_many_actions
from staff.forms import COMMON_CHOICE, CategoryForm, ItemLookForm

NBSP = " "

# Sortes d'éléments dans les adresses (« /gestion/agenda/apparence/rendez-vous/12/ ») et ce que les pages en disent.
URL_KINDS = {
    "rendez-vous": categories.BOOKING,
    "personnel": categories.PERSONAL,
    "ouverture": categories.OPENING,
    "fermeture": categories.CLOSURE,
}
KIND_SLUGS = {kind: slug for slug, kind in URL_KINDS.items()}
KIND_LABELS = {
    categories.BOOKING: "Rendez-vous",
    categories.PERSONAL: "Créneau personnel",
    categories.OPENING: "Ouverture",
    categories.CLOSURE: "Fermeture",
}
# Couleurs acceptées par la feuille des teintes : 6 chiffres hexadécimaux en minuscules, 300 au plus.
TINT = re.compile(r"^[0-9a-f]{6}$")
MAX_TINTS = 300

READ_ONLY_TEXT = (
    "Votre compte permet de consulter l'agenda, pas de créer ni de modifier des catégories. Adressez-vous à un "
    "gestionnaire ou à l'administrateur."
)


# ---------------------------------------------------------------------------
# Outils
# ---------------------------------------------------------------------------


def look_url(kind, pk, next_url=""):
    """Adresse de la page « Catégorie, couleur et rappel » d'un élément, avec le retour à la page d'où vient
    l'agent."""
    url = reverse("staff:item_look", args=[KIND_SLUGS[kind], pk])
    return f"{url}?{urlencode({'next': next_url})}" if next_url else url


def tint_class(color):
    """Classe CSS d'une teinte (« ag-tint-2c6e49 ») pour une couleur « #rrggbb » ; vide sinon."""
    color = categories.clean_color(color)
    return f"ag-tint-{color[1:]}" if color else ""


def tints_url(colors):
    """Adresse de la feuille des teintes pour ces couleurs (« #rrggbb »), vide s'il n'y en a pas."""
    values = sorted({categories.clean_color(color)[1:] for color in colors if categories.clean_color(color)})
    if not values:
        return ""
    return f"{reverse('staff:agenda_tints_css')}?{urlencode({'c': '-'.join(values[:MAX_TINTS])})}"


def _owners(request):
    """Agendas où l'agent peut créer une catégorie : [(valeur, libellé)]."""
    owners = []
    if categories.can_create_common(request.user):
        owners.append((COMMON_CHOICE, "Commune à tous les agendas"))
    managed = Teacher.objects.filter(pk__in=permissions_of(request).managed).order_by("position", "display_name")
    owners += [(str(teacher.pk), f"Agenda {de(teacher.display_name)}") for teacher in managed]
    return owners


def _refuse_reader(request, action):
    """Page 403 pour un agent qui ne gère aucun agenda (lecteur…), notée au journal ; sinon None."""
    if permissions_of(request).managed or categories.can_create_common(request.user):
        return None
    security.log_event("staff_action_refused", request, user=request.user, action=action)
    return message_page(request, 403, "Lecture seule", READ_ONLY_TEXT)


def _editable_category(request, pk, action):
    """Catégorie que l'agent peut modifier ; 404 si elle n'existe pas ou n'est pas dans ses agendas (rien n'est
    révélé ; noté au journal si elle existe), page 403 (renvoyée en second) si elle est commune et qu'il n'est pas
    administrateur."""
    category = AgendaCategory.objects.select_related("teacher").filter(pk=pk).first()
    visible = permissions_of(request).visible
    if category is None or (category.teacher_id is not None and category.teacher_id not in visible):
        if category is not None:
            # Catégorie d'un agenda que l'agent ne voit pas : 404 comme pour un élément, mais la tentative est notée.
            security.log_event("staff_action_refused", request, user=request.user, action=action, category=pk)
        raise Http404("Catégorie introuvable.")
    if not categories.can_manage(request.user, category):
        security.log_event("staff_action_refused", request, user=request.user, action=action, category=pk)
        text = (
            "Seul un administrateur modifie une catégorie commune à tous les agendas."
            if category.is_common
            else f"Cette catégorie appartient à l'agenda {de(category.teacher.display_name)}, que vous ne gérez pas."
        )
        return category, message_page(request, 403, "Lecture seule", text)
    return category, None


def _back(request):
    return next_url_of(request) or reverse("staff:category_list")


# ---------------------------------------------------------------------------
# Liste et gestion des catégories
# ---------------------------------------------------------------------------


@require_safe
def category_list(request):
    """Catégories de base, catégories communes et catégories des agendas que l'agent gère."""
    refused = _refuse_reader(request, "category_list")
    if refused:
        return refused
    snapshot = permissions_of(request)
    is_admin = categories.can_create_common(request.user)
    managed = list(Teacher.objects.filter(pk__in=snapshot.managed).order_by("position", "display_name"))
    found = list(
        AgendaCategory.objects.filter(teacher__isnull=True)
        | AgendaCategory.objects.filter(teacher_id__in=[teacher.pk for teacher in managed])
    )
    counts = categories.usage_counts([category.pk for category in found])
    next_url = request.get_full_path()

    def entry(category):
        editable = categories.can_manage(request.user, category)
        query = urlencode({"next": next_url})
        return {
            "category": category,
            "tint": tint_class(category.color),
            "count": counts.get(category.pk, 0),
            "edit_url": f"{reverse('staff:category_edit', args=[category.pk])}?{query}" if editable else "",
            "delete_url": f"{reverse('staff:category_delete', args=[category.pk])}?{query}" if editable else "",
        }

    common = [entry(category) for category in sorted(found, key=_order) if category.teacher_id is None]
    groups = []
    for teacher in managed:
        items = [entry(category) for category in sorted(found, key=_order) if category.teacher_id == teacher.pk]
        add_url = f"{reverse('staff:category_add')}?{urlencode({'prof': teacher.pk, 'next': next_url})}"
        groups.append(
            {"teacher": teacher, "title": f"Agenda {de(teacher.display_name)}", "items": items, "add_url": add_url}
        )
    context = {
        "nav_section": "agenda",
        "base_categories": [
            (categories.BASE_NAMES[categories.OPENING], categories.BASE_DESCRIPTIONS[categories.OPENING]),
            (categories.BASE_NAMES[categories.PERSONAL], categories.BASE_DESCRIPTIONS[categories.PERSONAL]),
        ],
        "common": common,
        "groups": groups,
        "is_admin": is_admin,
        "add_url": f"{reverse('staff:category_add')}?{urlencode({'next': next_url})}",
        "add_common_url": f"{reverse('staff:category_add')}?{urlencode({'prof': COMMON_CHOICE, 'next': next_url})}",
        "tints_url": tints_url(category.color for category in found),
        "display_url": f"{reverse('staff:agenda_display')}?{urlencode({'next': next_url})}",
    }
    return render(request, "staff/categories.html", context)


def _order(category):
    return (category.name.casefold(), category.pk)


@require_http_methods(["GET", "HEAD", "POST"])
def category_add(request):
    refused = _refuse_reader(request, "category_add")
    if refused:
        return refused
    owners = _owners(request)
    back_url = _back(request)
    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        form = CategoryForm(request.POST, owners=owners)
        if form.is_valid():
            teacher_id = form.owner_teacher_id()
            try:
                category = categories.create(
                    name=form.cleaned_data["name"],
                    color=form.cleaned_data["color"],
                    teacher_id=teacher_id,
                    user=request.user,
                )
            except categories.CategoryError as error:
                form.add_error("name", error.message)
            else:
                security.log_event(
                    "staff_category_added",
                    request,
                    user=request.user,
                    category=category.pk,
                    teacher=teacher_id if teacher_id is not None else "commune",
                )
                messages.success(request, f"Catégorie «{NBSP}{category.name}{NBSP}» ajoutée.")
                return redirect(back_url)
    else:
        initial = {"color": "#4f6d8f"}
        wanted = request.GET.get("prof", "")
        if any(value == wanted for value, _label in owners):
            initial["owner"] = wanted
        elif len(owners) == 1:
            initial["owner"] = owners[0][0]
        form = CategoryForm(initial=initial, owners=owners)
    return _category_form_page(request, form, back_url, adding=True)


def _category_form_page(request, form, back_url, adding, category=None):
    context = {
        "nav_section": "agenda",
        "form": form,
        "error_list": form.error_list() if form.is_bound else [],
        "adding": adding,
        "category": category,
        "back_url": back_url,
        "next_url": next_url_of(request),
    }
    return render(request, "staff/category_form.html", context)


@require_http_methods(["GET", "HEAD", "POST"])
def category_edit(request, pk):
    category, refused = _editable_category(request, pk, "category_edit")
    if refused:
        return refused
    back_url = _back(request)
    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        form = CategoryForm(request.POST)
        if form.is_valid():
            try:
                fields = categories.update(
                    category, name=form.cleaned_data["name"], color=form.cleaned_data["color"], user=request.user
                )
            except categories.CategoryError as error:
                form.add_error("name", error.message)
            else:
                if fields:
                    security.log_event(
                        "staff_category_updated", request, user=request.user, category=category.pk, fields=fields
                    )
                messages.success(request, f"Catégorie «{NBSP}{category.name}{NBSP}» enregistrée.")
                return redirect(back_url)
    else:
        form = CategoryForm(initial={"name": category.name, "color": category.color})
    return _category_form_page(request, form, back_url, adding=False, category=category)


@require_http_methods(["GET", "HEAD", "POST"])
def category_delete(request, pk):
    """GET : page de confirmation (nombre d'éléments qui reprennent leur catégorie de base) ; POST : suppression."""
    category, refused = _editable_category(request, pk, "category_delete")
    if refused:
        return refused
    back_url = _back(request)
    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        name = category.name
        try:
            count = categories.delete(category, user=request.user)
        except categories.CategoryError as error:
            return message_page(request, 403, "Lecture seule", error.message)
        security.log_event(
            "staff_category_deleted", request, user=request.user, category=pk, items_back_to_base=count
        )
        text = f"Catégorie «{NBSP}{name}{NBSP}» supprimée."
        if count == 1:
            text += f" 1{NBSP}élément de l'agenda reprend sa catégorie de base."
        elif count:
            text += f" {count}{NBSP}éléments de l'agenda reprennent leur catégorie de base."
        messages.success(request, text)
        return redirect(back_url)
    count = categories.usage_counts([category.pk])[category.pk]
    context = {
        "nav_section": "agenda",
        "category": category,
        "tint": tint_class(category.color),
        "tints_url": tints_url([category.color]),
        "count": count,
        "owner_label": "Commune à tous les agendas"
        if category.is_common
        else f"Agenda {de(category.teacher.display_name)}",
        "back_url": back_url,
        "next_url": next_url_of(request),
    }
    return render(request, "staff/category_delete.html", context)


# ---------------------------------------------------------------------------
# « Catégorie, couleur et rappel » d'un élément de l'agenda
# ---------------------------------------------------------------------------


def _load_item(request, kind, pk):
    """Élément demandé s'il est dans un agenda que l'agent voit ; 404 sinon (noté au journal s'il existe)."""
    visible = permissions_of(request).visible
    if kind == categories.BOOKING:
        queryset = Booking.objects.select_related("teacher").defer("email", "phone").exclude(
            status=Booking.Status.CLAIM
        )
    elif kind == categories.PERSONAL:
        queryset = PersonalSlot.objects.select_related("teacher")
    else:
        wanted = AvailabilityException.Kind.OPEN if kind == categories.OPENING else AvailabilityException.Kind.CLOSED
        queryset = AvailabilityException.objects.select_related("teacher").filter(kind=wanted)
    item = queryset.filter(pk=pk, teacher_id__in=visible).first()
    if item is None:
        if queryset.filter(pk=pk).exists():
            security.log_event(
                "staff_action_refused", request, user=request.user, action="item_look", item_kind=kind, item_id=pk
            )
        raise Http404("Élément introuvable.")
    return item


def _item_title(kind, item):
    if kind == categories.BOOKING:
        return f"Rendez-vous {de(item.student_name)}"
    if kind == categories.PERSONAL:
        return f"Créneau personnel «{NBSP}{item.title}{NBSP}»"
    return KIND_LABELS[kind]


def _item_period(item):
    start, end = timeutils.to_local(item.starts_at), timeutils.to_local(item.ends_at)
    if start.date() == end.date():
        return f"{timeutils.format_day(start.date())}, de {start:%H:%M} à {end:%H:%M}"
    return (
        f"du {timeutils.format_day(start.date())} à {start:%H:%M} au {timeutils.format_day(end.date())} à "
        f"{end:%H:%M}"
    )


def _agenda_of(item):
    monday = timeutils.monday_of(timeutils.to_local(item.starts_at).date())
    return f"{reverse('staff:agenda')}?{urlencode({'semaine': monday.isoformat(), 'prof': item.teacher_id})}"


@require_http_methods(["GET", "HEAD", "POST"])
def item_look(request, kind_slug, pk):
    kind = URL_KINDS.get(kind_slug)
    if kind is None:
        raise Http404("Page introuvable.")
    item = _load_item(request, kind, pk)
    if item.teacher_id not in permissions_of(request).managed:
        security.log_event(
            "staff_action_refused", request, user=request.user, action="item_look", item_kind=kind, item_id=pk
        )
        return message_page(
            request,
            403,
            "Lecture seule",
            f"Cet élément appartient à l'agenda {de(item.teacher.display_name)}. Vous pouvez le consulter, mais "
            "vous n'avez pas le droit de le modifier.",
        )
    if kind == categories.BOOKING and (item.status == Booking.Status.CANCELLED or item.anonymized_at):
        return message_page(
            request, 409, "Rendez-vous annulé", "Ce rendez-vous est annulé ou effacé : il n'est plus modifiable."
        )
    next_url = next_url_of(request)
    back_url = next_url or _agenda_of(item)
    category_list = categories.for_teacher(item.teacher_id)
    form_args = {
        "category_list": category_list,
        "base_name": categories.BASE_NAMES[kind],
        "teacher_id": item.teacher_id,
    }
    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        form = ItemLookForm(request.POST, **form_args)
        if form.is_valid():
            category_id, color, minutes = form.look_values()
            try:
                fields = _save_look(kind, item, category_id, color)
            except (categories.CategoryError, personal.PersonalSlotError, booking_service.BookingError) as error:
                form.add_error("category", getattr(error, "message", None) or str(error))
            else:
                if fields is None:
                    raise Http404("Élément introuvable.")
                before = categories.reminder_of(request.user, kind, item.pk)
                saved_minutes = categories.set_reminder(request.user, kind, item.pk, minutes)
                detail = {"item_kind": kind, "item_id": item.pk}
                if fields:
                    detail["fields"] = fields
                if saved_minutes != before:
                    detail["reminder"] = saved_minutes
                security.log_event("staff_item_look_saved", request, user=request.user, **detail)
                messages.success(request, _saved_message(kind, saved_minutes))
                return redirect(back_url)
    else:
        initial = ItemLookForm.look_initial(item, categories.reminder_of(request.user, kind, item.pk))
        form = ItemLookForm(initial=initial, **form_args)
    context = {
        "nav_section": "agenda",
        "form": form,
        "error_list": form.error_list() if form.is_bound else [],
        "title": _item_title(kind, item),
        "kind_label": KIND_LABELS[kind],
        "period": _item_period(item),
        "teacher_name": item.teacher.display_name,
        "base_name": categories.BASE_NAMES[kind],
        "categories_url": f"{reverse('staff:category_list')}?{urlencode({'next': request.get_full_path()})}",
        "back_url": back_url,
        "next_url": next_url,
    }
    return render(request, "staff/item_look.html", context)


def _save_look(kind, item, category_id, color):
    """Écrit la catégorie et la couleur par le service de chaque sorte d'élément. Renvoie les champs modifiés, ou
    None si l'élément n'existe plus."""
    if kind == categories.BOOKING:
        _booking, fields = booking_service.set_agenda_look(booking_id=item.pk, category_id=category_id, color=color)
        return fields
    if kind == categories.PERSONAL:
        try:
            _slot, fields = personal.set_look(item.pk, category_id=category_id, color=color)
        except personal.SlotGone:
            return None
        return fields
    found, fields = categories.set_exception_look(item.pk, category_id=category_id, color=color)
    return None if found is None else fields


def _saved_message(kind, minutes):
    text = "Catégorie et couleur enregistrées."
    if minutes:
        text += (
            f" Rappel{NBSP}: {categories.reminder_label(minutes).lower()}, dans votre navigateur quand votre agenda "
            "est ouvert."
        )
    return text


# ---------------------------------------------------------------------------
# Feuille des teintes et rappels
# ---------------------------------------------------------------------------


@require_safe
def tints_css(request):
    """Une règle de variables CSS par couleur demandée (?c=2c6e49-f0c808…), comme la feuille « mes couleurs » : fond,
    texte lisible dessus, bordure visible et seconde teinte des motifs. Toute valeur illisible est ignorée."""
    wanted = (request.GET.get("c") or "")[: MAX_TINTS * 7]
    lines = []
    for value in sorted({part for part in wanted.split("-") if TINT.match(part)})[:MAX_TINTS]:
        colors = teacher_colors.case_colors(f"#{value}")
        lines.append(
            f".ag-tint-{value}{{--ag-fill:{colors['fill']};--ag-fill-alt:{colors['fill_alt']};"
            f"--ag-ink:{colors['ink']};--ag-edge:{colors['edge']}}}"
        )
    return HttpResponse("\n".join(lines) + ("\n" if lines else ""), content_type="text/css; charset=utf-8")


def _detail_url(entry):
    if entry.kind == categories.BOOKING:
        return reverse("staff:booking_detail", args=[entry.item_id])
    if entry.kind == categories.PERSONAL:
        return reverse("staff:personal_slot_detail", args=[entry.item_id])
    monday = timeutils.monday_of(timeutils.to_local(entry.starts_at).date())
    return f"{reverse('staff:agenda')}?{urlencode({'semaine': monday.isoformat(), 'prof': entry.teacher_id})}"


@require_safe
def agenda_reminders(request):
    """Rappels de l'agent connecté pour les 25 prochaines heures (JSON, instants en millisecondes UTC).

    `now` : l'heure du serveur, pour que le script corrige une horloge du poste mal réglée.
    """
    now = timeutils.now()
    entries = categories.due_reminders(request.user, now, visible_ids=permissions.visible_teacher_ids(request.user))
    data = {
        "now": int(now.timestamp() * 1000),
        "reminders": [
            {
                "key": entry.key,
                "alert_at": int(entry.alert_at.timestamp() * 1000),
                "starts_at": int(entry.starts_at.timestamp() * 1000),
                "text": entry.text,
                "url": _detail_url(entry),
            }
            for entry in entries
        ],
    }
    return JsonResponse(data)
