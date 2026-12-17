"""Déplacer, étirer et dupliquer un élément de l'agenda (agenda « comme Outlook », version 0.6.0).

Demande du propriétaire : glisser-déposer un élément vers un autre jour, une autre heure ou un autre professeur ; tirer
le bas d'une case pour changer sa durée ; copier-coller (Ctrl+C / Ctrl+V) et « Dupliquer » vers un autre jour. Les
boutons existants restent, et tout se fait aussi sans souris et sans JavaScript, par ces deux pages :

- « Déplacer » (`agenda_move`, /gestion/agenda/deplacer/<sorte>/<n>/) : rendez-vous, créneau personnel, ouverture,
  fermeture ;
- « Dupliquer » (`agenda_copy`, /gestion/agenda/dupliquer/<sorte>/<n>/) : créneau personnel, ouverture, fermeture.

GET : formulaire (professeur, date, heures), prérempli par l'adresse (?prof=&jour=&debut=&jour_fin=&fin=, posés par le
script de l'agenda après un glisser-déposer ; `depuis` : début de la case déplacée, pour un morceau d'une fermeture de
plusieurs jours) ou par l'élément. Rien n'est modifié en GET. Avec ?fragment=1, seul le contenu est rendu (boîte de
dialogue de l'agenda). Avec ?direct=1 (créneau personnel, ouverture ou fermeture, glissé dans l'agenda d'un seul
professeur), le formulaire porte `data-auto-submit` quand rien n'est à confirmer : le script l'envoie aussitôt, comme
dans Outlook. Un rendez-vous n'est JAMAIS déplacé sans la fenêtre de confirmation (« Déplacer le rendez-vous de Léa au
jeudi 12 novembre à 14:00 ? »), avec la case « Prévenir la famille » cochée.
POST (jeton CSRF) : l'écriture, par les services habituels — core.services.booking.move_booking pour un rendez-vous
(e-mails habituels, ou aucun e-mail à la famille si la case est décochée), core.services.personal pour un créneau
personnel, core.services.openings pour une ouverture ou une fermeture —, puis retour à l'agenda, sur la semaine de
l'élément.

Droits, à chaque requête, côté serveur : l'élément doit être dans un agenda que l'agent voit (sinon 404, noté au
journal), et que l'agent gère (sinon 403 « Lecture seule ») ; le professeur d'arrivée doit aussi être géré (le
formulaire ne propose qu'eux, la vue le revérifie). Un lecteur ne modifie rien.

Durée d'un rendez-vous (version 0.6.1, décision du propriétaire : « oui si personne n'a réservé là où l'étirement
va, il ne faut pas de chevauchement ») : page « Changer la durée » (`agenda_duration`,
/gestion/agenda/duree/rendez-vous/<n>/), ouverte par la poignée du bas de la case ou par le bouton du détail du
rendez-vous. Même début, nouvelle fin ; toujours une confirmation (« Changer la durée du rendez-vous de Léa :
14:00 – 15:00 ? ») avec la case « Prévenir la famille ». Écriture par core.services.booking.change_duration (refus en
cas de chevauchement, sous le verrou du professeur).
"""

import datetime as dt
import re
from urllib.parse import urlencode

from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from administration.forms_availability import clash_sentence, grid_sentence
from administration.views_availability import opening_warnings
from core import security, timeutils
from core.francais import de
from core.models import AvailabilityException, Booking, PersonalSlot, Teacher
from core.services import availability, categories, openings, personal, series
from core.services.booking import (
    Actor,
    BookingError,
    DurationRefused,
    PendingCannotReplace,
    PersonalSlotConflict,
    ReplacementRefused,
    SlotUnavailable,
    VersionConflict,
    change_duration,
    duration_obstacles,
    minutes_text,
    move_booking,
    outside_opening_hours,
)
from staff.actions import REFRESHED_EMAILS, moved_page
from staff.common import log_action, managed_teachers, message_page, next_url_of, permissions_of, too_many_actions
from staff.forms import BookingDurationForm, ItemMomentForm
from staff.personnels import agenda_after, booking_items, journal_counts, left_in_place_message, under_counts

NBSP = " "

URL_KINDS = {
    "rendez-vous": categories.BOOKING,
    "personnel": categories.PERSONAL,
    "ouverture": categories.OPENING,
    "fermeture": categories.CLOSURE,
}
KIND_SLUGS = {kind: slug for slug, kind in URL_KINDS.items()}
# Ce qu'on déplace ou duplique, dans les titres et les boutons (créneaux prioritaires : opening_noun).
NOUNS = {
    categories.BOOKING: "le rendez-vous",
    categories.PERSONAL: "le créneau personnel",
    categories.OPENING: "les créneaux ponctuels",
    categories.CLOSURE: "la fermeture",
}


def noun_of(kind, item):
    """« le rendez-vous », « les créneaux ponctuels », « les créneaux prioritaires »… (noms retenus de l'agenda)."""
    if kind == categories.OPENING and item.priority:
        return "les créneaux prioritaires"
    return NOUNS[kind]
HOUR = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])")
DIGITS = re.compile(r"[0-9]{1,9}")


# ---------------------------------------------------------------------------
# Outils
# ---------------------------------------------------------------------------


def load_item(request, kind, pk, action):
    """Élément demandé s'il est dans un agenda que l'agent voit ; 404 sinon (noté au journal s'il existe)."""
    visible = permissions_of(request).visible
    if kind == categories.BOOKING:
        queryset = (
            Booking.objects.select_related("teacher", "category")
            .defer("email", "phone")
            .exclude(status=Booking.Status.CLAIM)
        )
    elif kind == categories.PERSONAL:
        queryset = PersonalSlot.objects.select_related("teacher", "category")
    else:
        wanted = AvailabilityException.Kind.OPEN if kind == categories.OPENING else AvailabilityException.Kind.CLOSED
        queryset = AvailabilityException.objects.select_related("teacher", "category").filter(kind=wanted)
    item = queryset.filter(pk=pk, teacher_id__in=visible).first()
    if item is None:
        if queryset.filter(pk=pk).exists():
            security.log_event(
                "staff_action_refused", request, user=request.user, action=action, item_kind=kind, item_id=pk
            )
        raise Http404("Élément introuvable.")
    return item


def refuse_read_only(request, item, kind, action):
    """Page 403 si l'agent ne gère pas l'agenda de cet élément (noté au journal) ; sinon None."""
    if permissions_of(request).manages_kind(kind, item.teacher_id):
        return None
    security.log_event(
        "staff_action_refused", request, user=request.user, action=action, item_kind=kind, item_id=item.pk
    )
    return message_page(
        request,
        403,
        "Lecture seule",
        f"Cet élément est dans l'agenda {de(item.teacher.display_name)}. Vous pouvez le consulter, mais vous n'avez "
        "pas le droit de le modifier.",
    )


def moment_text(starts_at):
    """« jeudi 12 novembre 2026 à 14:00 »."""
    local = timeutils.to_local(starts_at)
    return f"{timeutils.format_day(local.date())} à {local:%H:%M}"


def period_text(starts_at, ends_at):
    """« jeudi 12 novembre 2026, de 14:00 à 15:30 », ou « du … à … au … à … » sur plusieurs jours."""
    start, end = timeutils.to_local(starts_at), timeutils.to_local(ends_at)
    if start.date() == end.date():
        return f"{timeutils.format_day(start.date())}, de {start:%H:%M} à {end:%H:%M}"
    first, last = timeutils.format_day(start.date()), timeutils.format_day(end.date())
    return f"du {first} à {start:%H:%M} au {last} à {end:%H:%M}"


def item_title(kind, item):
    if kind == categories.BOOKING:
        return f"Rendez-vous {de(item.student_first_name or item.student_name)}"
    if kind == categories.PERSONAL:
        return f"Créneau personnel «{NBSP}{item.title}{NBSP}»"
    if kind == categories.OPENING:
        return "Créneaux prioritaires" if item.priority else "Créneaux ponctuels"
    return "Fermeture"


def _hour(value):
    match = HOUR.fullmatch((value or "")[:5])
    return f"{match.group(1)}:{match.group(2)}" if match else None


def form_data(request, item, kind, *, copying):
    """Valeurs du formulaire en GET : (données, liées ?).

    Sans paramètre : les valeurs de l'élément (une copie : le lendemain, aux mêmes heures). Avec ?jour=&debut= (dépôt
    d'une case) : l'élément décalé d'autant de jours et de minutes, à l'heure de l'horloge de Paris (sa durée ne change
    pas ; `depuis` : début de la case glissée, quand elle ne montre qu'un morceau de l'élément). Avec ?fin= (et
    ?jour_fin=) seul : nouvelle fin (étirer). ?prof= : un autre agenda.
    """
    params = request.GET
    start, end = item.starts_at, item.ends_at
    bound = False
    if copying and not params.get("jour"):
        start, end = series.wall_shift(start, days=1), series.wall_shift(end, days=1)
    day, hour = timeutils.parse_iso_date(params.get("jour")), _hour(params.get("debut"))
    if day is not None and hour is None and not params.get("debut"):
        # Jour seul (« Coller ici » sur une journée) : mêmes heures que l'élément, ce jour-là.
        reference = timeutils.parse_iso_datetime(params.get("depuis") or "") or item.starts_at
        hour = f"{timeutils.to_local(reference):%H:%M}"
    if day is not None and hour is not None:
        bound = True
        wanted = timeutils.aware(day, dt.time.fromisoformat(hour))
        reference = timeutils.parse_iso_datetime(params.get("depuis") or "") or item.starts_at
        days, minutes = series.wall_delta(reference, wanted)
        start = series.wall_shift(item.starts_at, days=days, minutes=minutes)
        end = series.wall_shift(item.ends_at, days=days, minutes=minutes)
    end_hour = _hour(params.get("fin"))
    if end_hour is not None and kind != categories.BOOKING:
        bound = True
        end_day = timeutils.parse_iso_date(params.get("jour_fin")) or timeutils.to_local(start).date()
        end = timeutils.aware(end_day, dt.time.fromisoformat(end_hour))
    teacher = item.teacher_id
    if DIGITS.fullmatch(params.get("prof") or ""):
        teacher = int(params["prof"])
        bound = True
    local_start, local_end = timeutils.to_local(start), timeutils.to_local(end)
    data = {
        "prof": str(teacher),
        "jour": local_start.date().isoformat(),
        "debut": f"{local_start:%H:%M}",
        "jour_fin": local_end.date().isoformat(),
        "fin": f"{local_end:%H:%M}",
    }
    if kind == categories.BOOKING:
        data.update(version=str(item.version), prevenir_vu="1")
        if params.get("prevenir") != "0":  # case décochée avant que la question soit rechargée : elle le reste
            data["prevenir"] = "on"
    if kind == categories.PERSONAL and not copying:
        data["modifie"] = item.updated_at.isoformat()
    return data, bound


def booking_check(booking, form, now):
    """Ce que le serveur sait déjà du créneau visé (GET) : (état, créneau, autres heures libres ce jour-là).

    États : « ok », « same » (déjà l'heure du rendez-vous), « personal » (bloqué par un créneau personnel : case de
    confirmation), « replace » (pris par un élève « Non » remplaçable : page « Déplacer »), « unavailable ».
    """
    target = Teacher.objects.filter(pk=form.teacher_id()).first()
    if target is None:
        return "unavailable", None, []
    options = {
        "duration": booking.duration,
        "now": now,
        "exclude_booking_id": booking.pk,
        "enforce_horizon": False,
        "include_replaceable": True,
        "include_personal": True,
    }
    day = timeutils.to_local(form.starts_at).date()
    day_slots = availability.free_slots(target, day, **options)
    wanted = series.utc(form.starts_at)
    slot = next((each for each in day_slots if series.utc(each.starts_at) == wanted), None)
    others = [each for each in day_slots if each.replaces is None and series.utc(each.starts_at) != wanted]
    if target.pk == booking.teacher_id and series.utc(booking.starts_at) == wanted:
        return "same", None, others
    if slot is None:
        return "unavailable", None, others
    if slot.replaces is not None:
        return "replace", slot, others
    if slot.personal:
        return "personal", slot, others
    return "ok", slot, others


def slot_links(request, kind, item, others, form):
    """Autres heures libres ce jour-là, en liens (GET) vers la même page : choisir au clavier, sans glisser."""
    base = request.path
    next_url = next_url_of(request)
    links = []
    for slot in others[:24]:
        local = timeutils.to_local(slot.starts_at)
        query = {"prof": form.cleaned_data["prof"], "jour": local.date().isoformat(), "debut": f"{local:%H:%M}"}
        if next_url:
            query["next"] = next_url
        links.append({"label": f"{local:%H:%M}", "url": f"{base}?{urlencode(query)}"})
    return links


def render_page(request, context):
    template = "staff/item_moment_fragment.html" if request.GET.get("fragment") == "1" else "staff/item_moment.html"
    return render(request, template, context, status=context.pop("status", 200))


def base_context(request, kind, item, form, *, copying, next_url):
    noun = noun_of(kind, item)
    return {
        "nav_section": "agenda",
        "kind": kind,
        "item": item,
        "form": form,
        "error_list": form.error_list() if form.is_bound else [],
        "copying": copying,
        "item_title": item_title(kind, item),
        "current": period_text(item.starts_at, item.ends_at),
        "verb": "Dupliquer" if copying else "Déplacer",
        "noun": noun,
        "next_url": next_url,
        "back_url": next_url or reverse("staff:agenda"),
        "action_url": request.path,
        "single_teacher": len(form.fields["prof"].choices) == 2,
    }


def opening_grid_error(form, item, *, copying):
    """Ouverture déplacée, étirée ou dupliquée dont les heures ne tombent pas sur le découpage des rendez-vous du jour
    d'arrivée (horaires habituels ou autre ouverture qu'elle chevauche ou touche, core.services.availability) : même
    règle et même phrase que la page « Modifier une ouverture ». L'erreur est ajoutée au formulaire, les heures
    proposées remplacent celles du formulaire (l'agent les relit et confirme) ; rien n'est enregistré. Vrai s'il y a
    une erreur. Formulaire valide seulement (form.starts_at et form.ends_at connus)."""
    teacher = Teacher.objects.filter(pk=form.teacher_id()).first()
    if teacher is None:
        return False
    excluded = set() if copying else {item.pk}
    # Les créneaux gardent leur durée d'un rendez-vous (la leur, sinon celle du professeur d'arrivée) : deux durées
    # différentes ne vont jamais sur les mêmes heures (même règle que la page « Modifier »).
    minutes = item.duration or teacher.default_duration
    clash = availability.opening_duration_clash(
        teacher, form.starts_at, form.ends_at, minutes=minutes, exclude_ids=excluded
    )
    if clash is not None:
        if clash.proposed_minutes is None:
            # Plusieurs durées déjà en place sur ces heures : changer la durée de ces créneaux ne suffirait pas.
            advice = "choisissez d'autres heures, qui ne couvrent qu'une seule de ces durées."
        else:
            advice = "choisissez d'autres heures, ou changez d'abord leur durée avec «\u00a0Modifier\u00a0»."
        form.add_error(
            "debut",
            f"{clash_sentence(clash)} Ces créneaux durent {availability.duration_text(minutes)}{NBSP}: {advice}",
        )
        return True
    problem = availability.opening_misalignment(
        teacher, form.starts_at, form.ends_at, exclude_ids=excluded, duration=minutes
    )
    if problem is None:
        return False
    message = grid_sentence(problem)
    field = "debut"
    if problem.proposed is None:
        message += " Choisissez une heure de début et une heure de fin qui tombent sur ce découpage."
    else:
        message += f" Nous proposons {problem.proposed_label}{NBSP}: vérifiez puis confirmez."
        start, end = (timeutils.to_local(moment) for moment in problem.proposed)
        if start == timeutils.to_local(form.starts_at):
            field = "fin"
        data = form.data.copy()  # QueryDict.update ajouterait des valeurs : chaque champ est remplacé un à un.
        data["jour"], data["debut"], data["fin"] = start.date().isoformat(), f"{start:%H:%M}", f"{end:%H:%M}"
        if "jour_fin" in form.fields:
            data["jour_fin"] = end.date().isoformat()
        form.data = data
    form.add_error(field, message)
    return True


def stale(item, now):
    """Vrai si l'élément est commencé ou terminé : il ne se déplace plus (sa copie, si)."""
    return item.starts_at <= now if isinstance(item, Booking) else item.ends_at <= now


# ---------------------------------------------------------------------------
# Déplacer, étirer
# ---------------------------------------------------------------------------


@require_http_methods(["GET", "HEAD", "POST"])
def agenda_move(request, kind_slug, pk):
    """Déplacer (ou étirer) un élément de l'agenda : formulaire et confirmation (GET), écriture (POST)."""
    kind = URL_KINDS.get(kind_slug)
    if kind is None:
        raise Http404("Élément introuvable.")
    item = load_item(request, kind, pk, "agenda_move")
    refused = refuse_read_only(request, item, kind, "agenda_move")
    if refused:
        return refused
    next_url = next_url_of(request)
    now = timeutils.now()
    if kind == categories.BOOKING and (
        item.status not in Booking.UPCOMING_STATUSES or item.anonymized_at is not None
    ) or stale(item, now):
        return message_page(
            request,
            409,
            "Déplacement impossible",
            "Cet élément est annulé, terminé ou déjà commencé : il ne peut plus être déplacé.",
        )
    teachers = managed_teachers(request, kind)
    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        form = ItemMomentForm(request.POST, teachers=teachers, kind=kind)
        if form.is_valid():
            # Garde-fou : la liste ne propose qu'eux.
            if form.teacher_id() not in permissions_of(request).kind_teachers(kind):
                security.log_event(
                    "staff_action_refused", request, user=request.user, action="agenda_move_target", item_kind=kind,
                    item_id=item.pk,
                )
                return message_page(request, 403, "Action non autorisée", "Vous ne pouvez pas modifier cet agenda.")
            if kind == categories.OPENING and opening_grid_error(form, item, copying=False):
                return render_page(request, move_context(request, kind, item, form, next_url, now))
            handler = {
                categories.BOOKING: _move_booking,
                categories.PERSONAL: _move_personal,
            }.get(kind, _move_exception)
            return handler(request, kind, item, form, next_url, now)
        return render_page(request, move_context(request, kind, item, form, next_url, now))
    data, bound = form_data(request, item, kind, copying=False)
    form = ItemMomentForm(data if bound else None, initial=data, teachers=teachers, kind=kind)
    return render_page(request, move_context(request, kind, item, form, next_url, now))


def move_context(request, kind, item, form, next_url, now, conflict=None, personal_error="", copying=False):
    """Contexte des pages « Déplacer » et « Dupliquer » : ce qui changera, et ce qu'il faut confirmer."""
    context = base_context(request, kind, item, form, copying=copying, next_url=next_url)
    direct = request.GET.get("direct") == "1" and request.method != "POST" and kind != categories.BOOKING
    context.update(state="", slot_links=[], conflict=[], conflict_counts={}, kept=0, personal_error=personal_error)
    valid = form.is_bound and form.is_valid() and form.starts_at is not None
    if valid and form.teacher_id() not in permissions_of(request).kind_teachers(kind):
        valid = False
    if valid and kind == categories.OPENING and opening_grid_error(form, item, copying=copying):
        # Heures proposées dans les champs, erreur en tête : jamais d'envoi direct après un glisser-déposer.
        context["error_list"] = form.error_list()
        valid = False
    if valid:
        target = next((t for t, label in form.fields["prof"].choices if t == str(form.teacher_id())), None)
        context["target_name"] = dict(form.fields["prof"].choices).get(target, "")
        context["teacher_changes"] = form.teacher_id() != item.teacher_id
    if kind == categories.BOOKING:
        context["awaiting"] = item.status == Booking.Status.PENDING
        if valid:
            state, _slot, others = booking_check(item, form, now)
            context["state"] = state
            context["slot_links"] = slot_links(request, kind, item, others, form)
            context["question"] = (
                f"Déplacer le rendez-vous {de(item.student_first_name or item.student_name)} au "
                f"{moment_text(form.starts_at)}"
                + (f" chez {context['target_name']}" if context["teacher_changes"] else "")
                + f"{NBSP}?"
            )
            # Ce que la question montre : renvoyé avec le formulaire, revérifié avant d'écrire (_move_booking).
            context["shown_key"] = form.shown_key()
        context["move_page_url"] = (
            f"{reverse('staff:booking_move', args=[item.pk])}?{urlencode({'next': next_url})}"
            if next_url
            else reverse("staff:booking_move", args=[item.pk])
        )
        return context
    if valid:
        context["question"] = f"{period_text(form.starts_at, form.ends_at)}".capitalize()
        warnings = False
        if kind == categories.PERSONAL:
            items = conflict
            if items is None and item.blocks_bookings:
                already = set()
                if form.teacher_id() == item.teacher_id and not copying:
                    old = personal.bookings_under(item.teacher_id, item.starts_at, item.ends_at, now)
                    already = {booking.pk for booking in old}
                found = personal.bookings_under(form.teacher_id(), form.starts_at, form.ends_at, now)
                items = [b for b in found if b.pk not in already]
            context["conflict"] = booking_items(items or [], now)
            context["conflict_counts"] = under_counts(context["conflict"])
            context["conflict_ids"] = ",".join(str(b.pk) for b in items or [])
            warnings = bool(items)
        elif kind == categories.CLOSURE:
            context["kept"] = openings.kept_bookings(form.teacher_id(), form.starts_at, form.ends_at, now)
            warnings = bool(context["kept"])
        elif kind == categories.OPENING and request.method != "POST":
            # Ouverture prioritaire : un glisser-déposer qui préviendrait des familles (date limite de remplacement
            # repoussée) n'est jamais envoyé directement ; la fenêtre le dit avant de confirmer.
            context["families"] = openings.families_to_notify(
                item.pk,
                starts_at=form.starts_at,
                ends_at=form.ends_at,
                teacher_id=form.teacher_id(),
                copying=copying,
                now=now,
            )
            warnings = bool(context["families"])
        context["auto_submit"] = direct and not warnings and not context.get("teacher_changes")
    return context


def _back_to_agenda(next_url, item):
    return redirect(agenda_after(next_url, item))


def _move_booking(request, kind, booking, form, next_url, now):
    if not form.question_seen():
        # L'agent a changé le professeur, la date ou l'heure après avoir lu la question (ou ne l'a jamais vue : page
        # ouverte sans moment choisi) : rien ne bouge, la question est reposée avec ces valeurs et leur état.
        context = move_context(request, kind, booking, form, next_url, now)
        context["question_changed"] = "changed" if form.cleaned_data.get("vu") else "new"
        return render_page(request, context)
    allow_personal = request.POST.get("malgre_personnel") == "1"
    notify = form.notify_family()
    try:
        moved = move_booking(
            booking_id=booking.pk,
            new_starts_at=form.starts_at,
            expected_version=form.cleaned_data["version"],
            actor=Actor.staff(request.user),
            new_teacher_id=form.teacher_id(),
            now=now,
            allow_personal=allow_personal,
            notify_family=notify,
        )
    except PersonalSlotConflict as error:
        text = (
            f"Ce créneau est bloqué par le créneau personnel {availability.personal_titles(error.blocks)}. Pour y "
            "placer quand même le rendez-vous, cochez «\u00a0Je confirme\u00a0» puis cliquez de nouveau sur "
            "«\u00a0Confirmer le déplacement\u00a0»."
        )
        return render_page(request, move_context(request, kind, booking, form, next_url, now, personal_error=text))
    except ReplacementRefused as error:
        text = error.message if isinstance(error, PendingCannotReplace) else (
            "Ce créneau est déjà pris par un élève qui a répondu « Non ». Pour prendre sa place, utilisez la "
            "page « Déplacer » du rendez-vous, qui pose la question."
        )
        form.add_error(None, text)
        return render_page(request, move_context(request, kind, booking, form, next_url, now))
    except SlotUnavailable:
        form.add_error(
            "debut",
            "Ce créneau n'est pas libre (déjà pris, fermé, ou en dehors des heures du professeur). Le rendez-vous n'a "
            "pas été modifié : choisissez une autre heure.",
        )
        return render_page(request, move_context(request, kind, booking, form, next_url, now))
    except VersionConflict:
        messages.error(
            request,
            "Ce rendez-vous a été modifié entre-temps par une autre personne. Rien n'a été déplacé : vérifiez-le "
            "puis recommencez.",
        )
        return _back_to_agenda(next_url, booking)
    except BookingError as error:
        messages.error(request, error.message)
        return _back_to_agenda(next_url, booking)
    return moved_page(
        request,
        booking,
        moved,
        agenda_after(next_url, moved) if next_url else "",
        over_personal=allow_personal,
        family_notified=notify,
    )


def _move_personal(request, kind, slot, form, next_url, now):
    confirmed = form.cleaned_data["rdv_vus"] if request.POST.get("confirmer") == "1" else None
    try:
        saved, before, under, fields = personal.reschedule(
            slot.pk,
            starts_at=form.starts_at,
            ends_at=form.ends_at,
            teacher_id=form.teacher_id(),
            expected_updated_at=form.cleaned_data.get("modifie"),
            confirmed_ids=confirmed,
            now=now,
        )
    except personal.BookingsUnderSlot as conflict:
        context = move_context(request, kind, slot, form, next_url, now, conflict=conflict.bookings)
        context["conflict_changed"] = conflict.changed
        return render_page(request, context)
    except (personal.SlotChanged, personal.SlotGone) as error:
        messages.error(request, error.message)
        return _back_to_agenda(next_url, slot)
    except personal.PersonalSlotError as error:
        form.add_error(None, error.message)
        return render_page(request, move_context(request, kind, slot, form, next_url, now))
    if not fields:
        messages.info(request, "Aucune modification à enregistrer.")
        return _back_to_agenda(next_url, saved)
    security.log_event(
        "staff_personal_slot_updated",
        request,
        user=request.user,
        teacher=saved.teacher_id,
        personal_slot=saved.pk,
        before=before,
        after={**personal.snapshot(saved), "teacher": saved.teacher_id},
        fields=fields,
        **journal_counts(under),
    )
    text = f"Créneau personnel déplacé : « {saved.title} », {period_text(saved.starts_at, saved.ends_at)}."
    if saved.series is not None:
        text += " Les autres dates de la série ne changent pas."
    messages.success(request, text)
    left_in_place_message(request, under)
    return _back_to_agenda(next_url, saved)


def _move_exception(request, kind, item, form, next_url, now):
    try:
        outcome = openings.reschedule(
            item.pk, starts_at=form.starts_at, ends_at=form.ends_at, teacher_id=form.teacher_id(), now=now
        )
    except openings.ItemGone as error:
        messages.error(request, error.message)
        return _back_to_agenda(next_url, item)
    except openings.OpeningError as error:
        form.add_error(None, error.message)
        return render_page(request, move_context(request, kind, item, form, next_url, now))
    saved = outcome.item
    if kind == categories.OPENING:
        security.log_event(
            "availability_open_updated",
            request,
            user=request.user,
            teacher=saved.teacher_id,
            opening=saved.pk,
            before=outcome.before,
            after=openings.snapshot(saved),
            families_notified=outcome.notified,
        )
        text = f"{item_title(kind, saved)} déplacés : {period_text(saved.starts_at, saved.ends_at)}."
        if saved.series is not None:
            text += " Les autres dates de la série ne changent pas."
    else:
        security.log_event(
            "availability_closure_updated",
            request,
            user=request.user,
            teacher=saved.teacher_id,
            closure=saved.pk,
            before=outcome.before,
            after=openings.snapshot(saved),
            bookings_kept=outcome.kept,
        )
        text = f"Fermeture déplacée : {period_text(saved.starts_at, saved.ends_at)}."
    messages.success(request, text)
    if kind == categories.OPENING:
        # Mêmes avertissements que la page « Modifier une ouverture » : plage mal découpée, fermeture dessus.
        opening_warnings(request, saved.teacher, saved)
    _after_messages(request, outcome)
    return _back_to_agenda(next_url, saved)


def _after_messages(request, outcome):
    if outcome.kept:
        count = f"{outcome.kept}{NBSP}rendez-vous" if outcome.kept > 1 else "Un rendez-vous"
        verb = "restent" if outcome.kept > 1 else "reste"
        messages.info(
            request,
            f"{count} déjà pris sur ces heures {verb} en place : rien n'est annulé. Ouvrez-les depuis l'agenda pour "
            "les déplacer ou les annuler si besoin.",
        )
    if outcome.notified:
        families = (
            "1 famille concernée est prévenue"
            if outcome.notified == 1
            else f"{outcome.notified}{NBSP}familles concernées sont prévenues"
        )
        messages.info(request, f"La date limite de remplacement est repoussée : {families} par e-mail.")


# ---------------------------------------------------------------------------
# Dupliquer (copier-coller)
# ---------------------------------------------------------------------------


@require_http_methods(["GET", "HEAD", "POST"])
def agenda_copy(request, kind_slug, pk):
    """Dupliquer un créneau personnel, une ouverture ou une fermeture à un autre moment (et, au choix, dans l'agenda
    d'un autre professeur géré). Un rendez-vous ne se duplique pas : il appartient à une famille."""
    kind = URL_KINDS.get(kind_slug)
    if kind is None:
        raise Http404("Élément introuvable.")
    item = load_item(request, kind, pk, "agenda_copy")
    refused = refuse_read_only(request, item, kind, "agenda_copy")
    if refused:
        return refused
    next_url = next_url_of(request)
    if kind == categories.BOOKING:
        return message_page(
            request,
            409,
            "Un rendez-vous ne se duplique pas",
            "Un rendez-vous est celui d'une famille : on ne le copie pas. Pour un autre rendez-vous du même élève, "
            "utilisez « Nouveau rendez-vous » dans l'agenda.",
        )
    now = timeutils.now()
    teachers = managed_teachers(request, kind)
    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        form = ItemMomentForm(request.POST, teachers=teachers, kind=kind)
        if form.is_valid():
            if form.teacher_id() not in permissions_of(request).kind_teachers(kind):
                security.log_event(
                    "staff_action_refused", request, user=request.user, action="agenda_copy_target", item_kind=kind,
                    item_id=item.pk,
                )
                return message_page(request, 403, "Action non autorisée", "Vous ne pouvez pas modifier cet agenda.")
            if kind == categories.PERSONAL:
                return _copy_personal(request, kind, item, form, next_url, now)
            if kind == categories.OPENING and opening_grid_error(form, item, copying=True):
                return render_page(request, copy_context(request, kind, item, form, next_url, now))
            return _copy_exception(request, kind, item, form, next_url, now)
        return render_page(request, copy_context(request, kind, item, form, next_url, now))
    data, bound = form_data(request, item, kind, copying=True)
    form = ItemMomentForm(data if bound else None, initial=data, teachers=teachers, kind=kind)
    return render_page(request, copy_context(request, kind, item, form, next_url, now))


def copy_context(request, kind, item, form, next_url, now, conflict=None):
    """Une copie n'a rien « déjà dessous » : tous les rendez-vous sous la nouvelle plage sont à confirmer."""
    return move_context(request, kind, item, form, next_url, now, conflict=conflict, copying=True)


def _copy_personal(request, kind, slot, form, next_url, now):
    confirmed = form.cleaned_data["rdv_vus"] if request.POST.get("confirmer") == "1" else None
    try:
        copy, under = personal.copy(
            slot.pk,
            starts_at=form.starts_at,
            ends_at=form.ends_at,
            teacher_id=form.teacher_id(),
            user=request.user,
            confirmed_ids=confirmed,
            now=now,
        )
    except personal.BookingsUnderSlot as conflict:
        context = copy_context(request, kind, slot, form, next_url, now, conflict=conflict.bookings)
        context["conflict_changed"] = conflict.changed
        return render_page(request, context)
    except personal.SlotGone as error:
        messages.error(request, error.message)
        return _back_to_agenda(next_url, slot)
    except personal.PersonalSlotError as error:
        form.add_error(None, error.message)
        return render_page(request, copy_context(request, kind, slot, form, next_url, now))
    security.log_event(
        "staff_personal_slot_added",
        request,
        user=request.user,
        teacher=copy.teacher_id,
        personal_slot=copy.pk,
        starts_at=personal.journal_moment(copy.starts_at),
        ends_at=personal.journal_moment(copy.ends_at),
        blocks_bookings=copy.blocks_bookings,
        copied_from=slot.pk,
        **journal_counts(under),
    )
    messages.success(
        request,
        f"Créneau personnel dupliqué : « {copy.title} », {period_text(copy.starts_at, copy.ends_at)}.",
    )
    left_in_place_message(request, under)
    return _back_to_agenda(next_url, copy)


def _copy_exception(request, kind, item, form, next_url, now):
    try:
        outcome = openings.copy(
            item.pk,
            starts_at=form.starts_at,
            ends_at=form.ends_at,
            teacher_id=form.teacher_id(),
            user=request.user,
            now=now,
        )
    except openings.OpeningError as error:
        form.add_error(None, error.message)
        return render_page(request, copy_context(request, kind, item, form, next_url, now))
    copy = outcome.item
    if kind == categories.OPENING:
        detail = {
            "starts_at": timeutils.to_local(copy.starts_at).isoformat(),
            "ends_at": timeutils.to_local(copy.ends_at).isoformat(),
            "priority": copy.priority,
            "copied_from": item.pk,
        }
        if copy.priority:
            detail["families_notified"] = outcome.notified
        security.log_event(
            "availability_open_added", request, user=request.user, teacher=copy.teacher_id, opening=copy.pk, **detail
        )
        text = f"{item_title(kind, copy)} dupliqués : {period_text(copy.starts_at, copy.ends_at)}."
    else:
        security.log_event(
            "availability_closure_created",
            request,
            user=request.user,
            teacher=copy.teacher_id,
            closure=copy.pk,
            starts_at=copy.starts_at.isoformat(),
            ends_at=copy.ends_at.isoformat(),
            cancel_bookings=False,
            bookings_kept=outcome.kept,
            copied_from=item.pk,
        )
        text = f"Fermeture dupliquée : {period_text(copy.starts_at, copy.ends_at)}."
    messages.success(request, text)
    if kind == categories.OPENING:
        # Mêmes avertissements que la page « Modifier une ouverture » : plage mal découpée, fermeture dessus.
        opening_warnings(request, copy.teacher, copy)
    _after_messages(request, outcome)
    return _back_to_agenda(next_url, copy)


# ---------------------------------------------------------------------------
# Changer la durée d'un rendez-vous (poignée du bas de la case, ou bouton du détail ; version 0.6.1)
# ---------------------------------------------------------------------------


@require_http_methods(["GET", "HEAD", "POST"])
def agenda_duration(request, kind_slug, pk):
    """« Changer la durée » d'un rendez-vous : question de confirmation (GET, ?fin=HH:MM posé par la poignée de
    l'agenda), écriture (POST) par core.services.booking.change_duration. Rien ne change en GET."""
    if URL_KINDS.get(kind_slug) != categories.BOOKING:
        raise Http404("Élément introuvable.")
    kind = categories.BOOKING
    booking = load_item(request, kind, pk, "agenda_duration")
    refused = refuse_read_only(request, booking, kind, "agenda_duration")
    if refused:
        return refused
    next_url = next_url_of(request)
    now = timeutils.now()
    if booking.status not in Booking.UPCOMING_STATUSES or booking.anonymized_at is not None or stale(booking, now):
        return message_page(
            request,
            409,
            "Durée impossible à changer",
            "Ce rendez-vous est annulé, terminé ou déjà commencé : sa durée ne peut plus changer.",
        )
    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        form = BookingDurationForm(request.POST, booking=booking)
        if form.is_valid():
            return _change_duration(request, booking, form, next_url, now)
        return render_duration(request, duration_context(request, booking, form, next_url))
    data = {"version": str(booking.version), "prevenir_vu": "1"}
    end_hour = _hour(request.GET.get("fin"))
    bound = end_hour is not None
    data["fin"] = end_hour or f"{timeutils.to_local(booking.ends_at):%H:%M}"
    if request.GET.get("prevenir") != "0":
        data["prevenir"] = "on"
    form = BookingDurationForm(data if bound else None, initial=data, booking=booking)
    return render_duration(request, duration_context(request, booking, form, next_url))


def render_duration(request, context):
    fragment = request.GET.get("fragment") == "1"
    template = "staff/booking_duration_fragment.html" if fragment else "staff/booking_duration.html"
    return render(request, template, context, status=context.pop("status", 200))


def duration_context(request, booking, form, next_url, obstacles=None):
    """Ce que la page montre : durée actuelle, question, ce qui chevaucherait, avertissement hors des heures."""
    name = booking.student_first_name or booking.student_name
    context = {
        "nav_section": "agenda",
        "item": booking,
        "form": form,
        "error_list": form.error_list() if form.is_bound else [],
        "item_title": item_title(categories.BOOKING, booking),
        "current": period_text(booking.starts_at, booking.ends_at),
        "current_minutes": minutes_text(booking.duration),
        "next_url": next_url,
        "back_url": next_url or reverse("staff:agenda"),
        "action_url": request.path,
        "awaiting": booking.status == Booking.Status.PENDING,
        "obstacles": [],
        "outside_hours": False,
        "same": False,
    }
    if form.is_bound and form.is_valid() and form.ends_at is not None:
        start = timeutils.to_local(booking.starts_at)
        end = timeutils.to_local(form.ends_at)
        minutes = int((series.utc(form.ends_at) - series.utc(booking.starts_at)).total_seconds() // 60)
        context["question"] = f"Changer la durée du rendez-vous {de(name)}{NBSP}: {start:%H:%M} – {end:%H:%M}{NBSP}?"
        context["new_minutes"] = minutes_text(minutes)
        context["shown_key"] = form.shown_key()
        context["same"] = series.utc(form.ends_at) == series.utc(booking.ends_at)
        found = duration_obstacles(booking, form.ends_at) if obstacles is None else obstacles
        context["obstacles"] = [item.text for item in found]
        context["outside_hours"] = not found and outside_opening_hours(booking, form.ends_at)
    return context


def _change_duration(request, booking, form, next_url, now):
    if not form.question_seen():
        # Heure de fin changée après avoir lu la question (ou question jamais vue) : rien ne change, elle est reposée.
        context = duration_context(request, booking, form, next_url)
        context["question_changed"] = "changed" if form.cleaned_data.get("vu") else "new"
        return render_duration(request, context)
    notify = form.notify_family()
    before_minutes = booking.duration
    try:
        changed = change_duration(
            booking_id=booking.pk,
            new_ends_at=form.ends_at,
            expected_version=form.cleaned_data["version"],
            actor=Actor.staff(request.user),
            notify_family=notify,
            now=now,
        )
    except DurationRefused as error:
        form.add_error("fin", error.message)
        context = duration_context(request, booking, form, next_url, obstacles=error.obstacles or None)
        return render_duration(request, context)
    except VersionConflict:
        messages.error(
            request,
            "Ce rendez-vous a été modifié entre-temps par une autre personne. Sa durée n'a pas changé : vérifiez-le "
            "puis recommencez.",
        )
        return _back_to_agenda(next_url, booking)
    except BookingError as error:
        messages.error(request, error.message)
        return _back_to_agenda(next_url, booking)
    pending = changed.status == Booking.Status.PENDING
    detail = {"minutes_before": before_minutes, "minutes_after": changed.duration}
    if changed.outside_hours:
        detail["outside_hours"] = True
    silent = not notify and not pending
    if silent:
        detail["family_notified"] = False
    if silent and changed.family_email_refreshed:
        detail["family_email_refreshed"] = True
    log_action(request, "staff_booking_duration_changed", booking.pk, teacher=changed.teacher_id, **detail)
    text = (
        f"Durée du rendez-vous changée : {period_text(changed.starts_at, changed.ends_at)} "
        f"({minutes_text(changed.duration)})."
    )
    if pending:
        text += " La famille reçoit une nouvelle demande de confirmation avec cet horaire."
    elif silent and changed.family_email_refreshed:
        waiting = REFRESHED_EMAILS.get(changed.family_email_refreshed, "un e-mail")
        text += (
            f" La famille n'avait pas encore reçu {waiting}\u00a0: ce message lui est envoyé avec le nouvel horaire, "
            "à la place de l'ancien."
        )
    elif silent:
        text += " La famille n'a pas reçu d'e-mail, comme vous l'avez choisi : pensez à la prévenir vous-même."
    else:
        text += " La famille en est informée par e-mail."
    messages.success(request, text)
    if changed.outside_hours:
        messages.warning(
            request,
            "Le rendez-vous dépasse les horaires habituels du professeur ce jour-là. Vérifiez qu'il est "
            "disponible.",
        )
    return _back_to_agenda(next_url, changed)
