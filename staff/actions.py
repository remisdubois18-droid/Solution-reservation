"""Actions des agents sur les rendez-vous : modifier, déplacer, annuler, présence, lien, saisie (EF-13).

Chaque action suit le même schéma :
1. retrouver le rendez-vous parmi ceux que l'agent peut voir (sinon 404) ;
2. vérifier qu'il a le droit de le gérer (sinon page 403, rien ne change) ;
3. GET : afficher le formulaire ou la page de confirmation, sans rien modifier ;
4. POST : valider le formulaire, appeler le service (core.services.booking), puis rediriger
   avec un message. Les conflits (version périmée, créneau pris, statut incompatible) ne
   perdent aucune donnée et n'écrasent rien.
"""

import re
import uuid
from urllib.parse import urlencode

from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from core import access_log, permissions, security, timeutils
from core.models import Booking, PersonalLink, SiteSettings
from core.permissions import can_edit_contacts
from core.services import availability, categories, personal, priority, tokens
from core.services.booking import (
    Actor,
    BookingError,
    LimitReached,
    PendingCannotReplace,
    PersonalSlotConflict,
    ReplacementRefused,
    SlotUnavailable,
    StudentInput,
    VersionConflict,
    cancel_booking,
    create_booking,
    move_booking,
    revoke_link,
    set_agenda_look,
    set_attendance,
    update_booking,
)
from staff import prioritaires, slots
from staff.common import (
    ANONYMIZED_MESSAGE,
    STALE_PAGE_MESSAGE,
    VERSION_MESSAGE,
    booking_header,
    detail_url,
    finish,
    get_visible_booking,
    log_action,
    managed_teachers,
    message_page,
    nav_section_for,
    next_url_of,
    permissions_of,
    refuse_unless_manager,
    too_many_actions,
    visible_teachers,
)
from staff.forms import (
    AttendanceForm,
    BookingCreateForm,
    BookingEditForm,
    CancelForm,
    DayChoiceForm,
    LinkForm,
    MoveForm,
)
from staff.links import url_with_query

# ---------------------------------------------------------------------------
# Modifier (EF-13)
# ---------------------------------------------------------------------------


def edit_initial(booking, with_contacts):
    initial = {
        "student_last_name": booking.student_last_name,
        "student_first_name": booking.student_first_name,
        "instrument": booking.instrument,
        "version": booking.version,
        "priority_answer": booking.priority_answer,
    }
    if with_contacts:
        initial.update(email=booking.email, phone=booking.phone)
    return initial


# Réponse « Oui » exigée pour prendre un créneau prioritaire déjà réservé avec « Non » (message des agents).
REPLACEMENT_REFUSED_MESSAGE = (
    "Ce créneau prioritaire est déjà réservé avec la réponse «\u00a0Non\u00a0»\u00a0: il ne peut être pris que pour "
    "un élève prioritaire. Répondez «\u00a0Oui\u00a0» à la question, ou choisissez un autre créneau."
)


# Bouton qui envoie la saisie ou le déplacement (staff/booking_create.html, staff/booking_move.html) : le message d'un
# créneau personnel bloquant le nomme, pour que la consigne corresponde à ce que l'agent voit.
CREATE_BUTTON = "Enregistrer le rendez-vous"
MOVE_BUTTON = "Confirmer le déplacement"


def personal_conflict_message(error, starts_at, button=CREATE_BUTTON):
    """Message : créneau bloqué par un créneau personnel, choisi sans la case de confirmation.

    `button` : libellé du bouton de la page (CREATE_BUTTON ou MOVE_BUTTON), cité dans la consigne.
    """
    periods = ", ".join(block.period_label for block in error.blocks)
    return (
        f"Le créneau de {timeutils.format_time(starts_at)} est bloqué par le créneau personnel "
        f"{availability.personal_titles(error.blocks)} ({periods}). Pour y placer quand même le rendez-vous, cochez "
        f"«\u00a0Je confirme\u00a0» sous la liste des créneaux, puis cliquez de nouveau sur «\u00a0{button}\u00a0». "
        "Sinon, choisissez un autre créneau."
    )


def personal_error_list(form, message):
    """Résumé des erreurs, avec celle de la case de confirmation (lien vers la case) s'il y en a une."""
    entries = form.error_list() if form.is_bound else []
    if message:
        entries.append(("id_malgre_personnel", "Créneau personnel", message))
    return entries


def replaced_detail(replaced):
    """Détail du journal de sécurité : le rendez-vous « Non » remplacé, seulement s'il y en a un."""
    return {"replaced": replaced} if replaced else {}


def replacement_note(booking):
    """(phrase, identifiant) quand le rendez-vous a pris la place d'un rendez-vous « Non » ; sinon ("", None)."""
    replaced = booking.replaced.select_related("teacher").first()
    if replaced is None:
        return "", None
    return (
        f" Il remplace le rendez-vous {replaced.reference} ({replaced.student_name}), pris avec la réponse "
        "«\u00a0Non\u00a0»\u00a0: sa famille est prévenue par e-mail et peut choisir un autre créneau.",
        replaced.pk,
    )


@require_http_methods(["GET", "HEAD", "POST"])
def booking_edit(request, pk):
    """Modification des informations de l'élève ; e-mail et téléphone seulement si l'agent y est habilité."""
    booking = get_visible_booking(request, pk)
    next_url = next_url_of(request)
    refused = refuse_unless_manager(request, booking, "edit")
    if refused:
        return refused
    if booking.anonymized_at is not None or booking.status == Booking.Status.CANCELLED:
        messages.error(request, ANONYMIZED_MESSAGE if booking.anonymized_at else "Ce rendez-vous est annulé.")
        return redirect(detail_url(booking.pk, next_url))

    allow_contacts = can_edit_contacts(request.user, booking)
    current = {"instrument": booking.instrument}
    # Rendez-vous pris sur un créneau prioritaire : la réponse à la question se corrige ici.
    question = priority.question(booking.priority_reason) if booking.priority_reason else ""
    status = 200

    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        form = BookingEditForm(
            request.POST, with_contacts=allow_contacts, current=current, priority_question=question
        )
        if form.has_error("version"):
            messages.error(request, STALE_PAGE_MESSAGE)
            return redirect(detail_url(booking.pk, next_url))
        if form.is_valid():
            try:
                _booking, diff = update_booking(
                    booking_id=booking.pk,
                    expected_version=form.cleaned_data["version"],
                    actor=Actor.staff(request.user),
                    changes=form.student_values(),
                    allow_contacts=allow_contacts,
                )
            except VersionConflict:
                # On garde la saisie à l'écran, mais on ne l'enregistre pas : l'agent compare avec la version à jour.
                form.add_error(None, VERSION_MESSAGE)
                status = 409
            except BookingError as error:
                messages.error(request, error.message)
                return redirect(detail_url(booking.pk, next_url))
            else:
                if diff:
                    log_action(request, "staff_booking_updated", booking.pk, fields=sorted(diff))
                    text = "Les modifications ont été enregistrées."
                    if "email" in diff:
                        text += " La famille reçoit une nouvelle confirmation, avec un nouveau lien personnel."
                    if getattr(_booking, "answer_warning", None) is not None:
                        # Réponse passée à « Non » : la famille est prévenue qu'elle peut perdre sa place
                        # (core.services.booking.warn_answer_no).
                        text += (
                            f" La famille est prévenue par e-mail qu'{priority.someone(_booking.priority_reason)} "
                            f"peut prendre sa place jusqu'au {priority.deadline_text(_booking.answer_warning)}."
                        )
                    messages.success(request, text)
                else:
                    messages.info(request, "Aucune modification à enregistrer.")
                return finish(request, booking.pk, next_url)
    else:
        initial = edit_initial(booking, allow_contacts)
        form = BookingEditForm(
            initial=initial, with_contacts=allow_contacts, current=current, priority_question=question
        )

    if allow_contacts and (booking.email or booking.phone):
        # Formulaire prérempli (ou réaffiché) avec les coordonnées : consultation (core/access_log.py).
        access_log.record(request, access_log.Kind.EDIT, [booking.reference])
    context = {
        "nav_section": nav_section_for(next_url),
        "booking": booking_header(booking, timeutils.now()),
        "booking_id": booking.pk,
        "form": form,
        "error_list": form.error_list() if form.is_bound else [],
        "allow_contacts": allow_contacts,
        "next_url": next_url,
        "detail_url": detail_url(booking.pk, next_url),
        # Ce que « Non » et « Oui » impliquent pour CE rendez-vous, avec la date limite exacte.
        "answer_note": prioritaires.edit_answer_note(booking, timeutils.now()) if question else "",
    }
    return render(request, "staff/booking_edit.html", context, status=status)


# ---------------------------------------------------------------------------
# Déplacer (EF-13)
# ---------------------------------------------------------------------------


def picker_query(prof, next_url):
    """Fabrique la fonction qui donne les paramètres d'adresse d'un jour (liens de la semaine)."""

    def query_for(day):
        params = {"prof": prof, "jour": day.isoformat()}
        if next_url:
            params["next"] = next_url
        return urlencode(params)

    return query_for


@require_http_methods(["GET", "HEAD", "POST"])
def booking_move(request, pk):
    """Déplacement vers un créneau libre de la liste (éventuellement chez un autre professeur géré). Le rendez-vous
    prend le créneau choisi tel qu'il est proposé, début et fin (version 0.7.0-rc2 : la durée peut changer selon
    l'heure) ; seul le glisser-déposer de l'agenda garde la durée de la case (staff/agenda_moves.py)."""
    snapshot = permissions_of(request)
    booking = get_visible_booking(request, pk)
    next_url = next_url_of(request)
    refused = refuse_unless_manager(request, booking, "move")
    if refused:
        return refused
    now = timeutils.now()
    if booking.anonymized_at is not None:
        messages.error(request, ANONYMIZED_MESSAGE)
        return redirect(detail_url(booking.pk, next_url))
    if booking.status not in Booking.UPCOMING_STATUSES or booking.starts_at <= now:
        messages.error(request, "Ce rendez-vous ne peut plus être déplacé : il est annulé, terminé ou déjà commencé.")
        return redirect(detail_url(booking.pk, next_url))

    teachers = managed_teachers(request)
    form = (
        MoveForm(request.POST)
        if request.method == "POST"
        else MoveForm(initial={"version": booking.version, "priority_answer": booking.priority_answer})
    )
    # Créneau bloqué par un créneau personnel : l'agent confirme avec une case (sinon, message et page réaffichée).
    allow_personal = request.method == "POST" and request.POST.get("malgre_personnel") == "1"
    personal_error = ""

    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        if form.has_error("version"):
            messages.error(request, STALE_PAGE_MESSAGE)
            return redirect(detail_url(booking.pk, next_url))
        if form.is_valid():
            target_id = form.cleaned_data["prof"]
            if target_id not in snapshot.managed:
                # Déplacer chez un professeur que l'agent ne gère pas : refusé, rien ne change.
                security.log_event(
                    "staff_action_refused", request, user=request.user, booking=booking.pk, action="move_target"
                )
                return message_page(
                    request,
                    403,
                    "Action non autorisée",
                    "Vous ne pouvez pas déplacer un rendez-vous vers ce professeur.",
                )
            starts_at = form.cleaned_data["creneau"]
            if target_id == booking.teacher_id and starts_at == booking.starts_at:
                # Même professeur, même horaire : rien à déplacer (et pas d'e-mail inutile à la famille).
                messages.error(request, "Ce créneau est déjà celui du rendez-vous. Choisissez un autre horaire.")
                return redirect(url_with_query("staff:booking_move", booking.pk, prof=target_id, next=next_url))
            try:
                moved = move_booking(
                    booking_id=booking.pk,
                    new_starts_at=starts_at,
                    expected_version=form.cleaned_data["version"],
                    actor=Actor.staff(request.user),
                    new_teacher_id=target_id,
                    now=now,
                    priority_answer=form.priority_answer_value(),
                    allow_personal=allow_personal,
                    notify_family=form.notify_family(),
                    keep_duration=False,
                )
            except PersonalSlotConflict as error:
                # Rien n'est modifié : la page est réaffichée avec le créneau choisi et la case de confirmation.
                personal_error = personal_conflict_message(error, starts_at, MOVE_BUTTON)
                moved = None
            except ReplacementRefused as error:
                # Réservation pas encore confirmée (PendingCannotReplace) : son propre message ; sinon, « Oui » exigé.
                text = error.message if isinstance(error, PendingCannotReplace) else REPLACEMENT_REFUSED_MESSAGE
                messages.error(request, text)
                day = timeutils.to_local(starts_at).date().isoformat()
                return redirect(
                    url_with_query("staff:booking_move", booking.pk, prof=target_id, jour=day, next=next_url)
                )
            except SlotUnavailable:
                messages.error(
                    request,
                    "Ce créneau vient d'être pris ou n'est plus disponible. "
                    "Le rendez-vous n'a pas été modifié : choisissez un autre créneau.",
                )
                day = timeutils.to_local(starts_at).date().isoformat()
                return redirect(
                    url_with_query("staff:booking_move", booking.pk, prof=target_id, jour=day, next=next_url)
                )
            except VersionConflict:
                messages.error(request, VERSION_MESSAGE)
                return redirect(detail_url(booking.pk, next_url))
            except BookingError as error:
                messages.error(request, error.message)
                return redirect(detail_url(booking.pk, next_url))
            if moved is not None:
                return moved_page(
                    request,
                    booking,
                    moved,
                    next_url,
                    over_personal=allow_personal,
                    family_notified=form.notify_family(),
                )
        # Formulaire invalide (créneau non choisi) ou créneau personnel à confirmer : on réaffiche la page.
        source = request.POST
    else:
        source = request.GET
    return move_page(request, booking, form, snapshot, teachers, next_url, now, source, personal_error)


# E-mail à la famille encore en file, renvoyé au nouvel horaire après un déplacement « sans prévenir la famille ».
REFRESHED_EMAILS = {
    "family_confirmation": "la confirmation de sa réservation",
    "family_moved": "l'e-mail d'un déplacement précédent",
    "family_new_link": "son nouveau lien personnel",
    "family_link_resent": "son lien personnel, qu'elle avait redemandé",
}


def moved_page(request, booking, moved, next_url, over_personal=False, family_notified=True):
    """Après un déplacement réussi : journal, message selon le lien de la famille, puis retour.

    `family_notified` faux : case « Prévenir la famille » décochée (aucun e-mail du déplacement ; une réservation en
    attente de confirmation reçoit quand même sa nouvelle demande)."""
    note, replaced = replacement_note(moved)
    # Rendez-vous placé (après confirmation) sur un créneau personnel qui bloque les réservations : noté au journal.
    over = {}
    if over_personal and personal.blocks_between(moved.teacher_id, moved.starts_at, moved.ends_at):
        over = {"over_personal_slot": True}
    silent = not family_notified and moved.status != Booking.Status.PENDING
    # Case décochée, mais un e-mail à la famille encore en file citait l'ancien horaire : il part au nouvel horaire
    # (core.services.booking._refresh_unsent_family_email).
    refreshed = getattr(moved, "family_email_refreshed", None) if silent else None
    if silent:
        over["family_notified"] = False
    if refreshed:
        over["family_email_refreshed"] = True
    log_action(
        request, "staff_booking_moved", booking.pk, teacher=moved.teacher_id, **replaced_detail(replaced), **over
    )
    if refreshed:
        waiting = REFRESHED_EMAILS.get(refreshed, "un e-mail")
        messages.success(
            request,
            f"Le rendez-vous a été déplacé. La famille n'avait pas encore reçu {waiting}\u00a0: ce message lui est "
            "envoyé avec le nouvel horaire, à la place de l'ancien. Elle ne reçoit pas d'autre e-mail." + note,
        )
    elif silent:
        messages.success(
            request,
            "Le rendez-vous a été déplacé. La famille n'a pas reçu d'e-mail, comme vous l'avez choisi : pensez à la "
            "prévenir vous-même." + note,
        )
    elif not tokens.links_revoked(moved):
        messages.success(request, "Le rendez-vous a été déplacé. La famille en est informée par e-mail." + note)
    elif moved.status == Booking.Status.PENDING:
        # Lien révoqué par un agent : il n'est pas recréé (audit bugs-fonctionnels#6), et une demande de
        # confirmation sans lien ne servirait à rien.
        messages.success(
            request,
            "Le rendez-vous a été déplacé. La famille n'a plus de lien personnel actif\u00a0: aucun e-mail ne "
            "lui est envoyé. Pour qu'elle puisse confirmer, envoyez-lui un nouveau lien depuis la fiche du "
            "rendez-vous.",
        )
    else:
        messages.success(
            request,
            "Le rendez-vous a été déplacé. La famille en est informée par e-mail, sans lien personnel (son "
            "lien a été désactivé)\u00a0: pour lui en donner un nouveau, utilisez «\u00a0Envoyer un nouveau "
            "lien à la famille\u00a0» sur la fiche du rendez-vous.",
        )
    return finish(request, booking.pk, next_url)


def move_page(request, booking, form, snapshot, teachers, next_url, now, source, personal_error=""):
    """Page « Déplacer » : semaine, créneaux du jour choisi (créneaux personnels marqués), formulaire."""
    day_form = DayChoiceForm(source, teachers=teachers)
    day_form.is_valid()
    target = next((t for t in teachers if str(t.pk) == (day_form.cleaned_data.get("prof") or "")), None)
    target = target or next((t for t in teachers if t.pk == booking.teacher_id), booking.teacher)
    chosen_day = day_form.cleaned_data.get("jour")
    booking_day = timeutils.to_local(booking.starts_at).date()
    awaiting = booking.status == Booking.Status.PENDING
    picker = slots.build_slot_picker(
        target,
        chosen_day=chosen_day,
        default_day=booking_day,
        duration=None,  # chaque créneau avec la durée de sa grille
        now=now,
        settings=SiteSettings.load(),
        query_for=picker_query(target.pk, next_url),
        enforce_horizon=False,
        exclude_booking_id=booking.pk,
        hide_start=booking.starts_at if target.pk == booking.teacher_id else None,
        # Réservation en attente de confirmation : elle ne prend la place de personne (core.services.booking,
        # PendingCannotReplace), les créneaux « Déjà réservé » ne lui sont donc pas proposés.
        include_replaceable=not awaiting,
        # Créneaux bloqués par un créneau personnel : proposés, marqués, avec une case de confirmation.
        include_personal=True,
    )
    posted = request.method == "POST"
    chosen_slot = request.POST.get("creneau", "") if posted else ""
    context = {
        "nav_section": nav_section_for(next_url),
        "booking": booking_header(booking, now),
        "awaiting_confirmation": awaiting,
        "booking_id": booking.pk,
        "form": form,
        "error_list": personal_error_list(form, personal_error) if form.is_bound else day_form.error_list(),
        "day_form": day_form,
        "picker": picker,
        "target": target,
        "teachers": teachers,
        "page_url": reverse("staff:booking_move", args=[booking.pk]),
        "next_url": next_url,
        "version": booking.version,
        "detail_url": detail_url(booking.pk, next_url),
        # Ce que la réponse « Non » implique, avec la date limite (staff/slots.py, SlotPicker.answer_note).
        "answer_note": picker.answer_note(chosen_slot),
        "chosen_slot": chosen_slot,
        "personal_error": personal_error,
        "personal_confirmed": posted and request.POST.get("malgre_personnel") == "1",
    }
    return render(request, "staff/booking_move.html", context)


# ---------------------------------------------------------------------------
# Annuler (EF-13)
# ---------------------------------------------------------------------------


@require_http_methods(["GET", "HEAD", "POST"])
def booking_cancel(request, pk):
    """Annulation après confirmation : motif obligatoire, famille prévenue par e-mail (case cochée par défaut)."""
    booking = get_visible_booking(request, pk)
    next_url = next_url_of(request)
    refused = refuse_unless_manager(request, booking, "cancel")
    if refused:
        return refused
    if booking.anonymized_at is not None:
        messages.error(request, ANONYMIZED_MESSAGE)
        return redirect(detail_url(booking.pk, next_url))
    if booking.status not in (*Booking.UPCOMING_STATUSES, Booking.Status.CLAIM):
        messages.error(
            request, "Ce rendez-vous ne peut pas être annulé : il est déjà annulé ou sa présence est renseignée."
        )
        return redirect(detail_url(booking.pk, next_url))
    # Réservation en attente de confirmation par e-mail : l'adresse n'est pas vérifiée, personne n'est prévenu
    # (core.services.booking._apply_cancel), la case « prévenir la famille » n'est donc pas proposée.
    # Une demande prioritaire à confirmer (CLAIM) se traite comme une réservation en attente de confirmation.
    pending = booking.status in Booking.AWAITING_STATUSES
    # Rendez-vous déjà commencé (présence « À renseigner ») : l'annulation reste possible (famille qui avait prévenu
    # par téléphone, enregistrée après coup), mais l'e-mail « choisissez un autre créneau » n'est plus envoyé par
    # défaut, et la page propose plutôt « Absent » (audit bugs-fonctionnels#9).
    started = booking.starts_at <= timeutils.now()

    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        form = CancelForm(request.POST)
        if form.has_error("version"):
            messages.error(request, STALE_PAGE_MESSAGE)
            return redirect(detail_url(booking.pk, next_url))
        if form.is_valid():
            notify = form.cleaned_data["prevenir"] and not pending
            try:
                cancel_booking(
                    booking_id=booking.pk,
                    expected_version=form.cleaned_data["version"],
                    actor=Actor.staff(request.user),
                    reason=form.cleaned_data["motif"],
                    notify_family=notify,
                )
            except VersionConflict:
                messages.error(request, VERSION_MESSAGE)
                return redirect(detail_url(booking.pk, next_url))
            except BookingError as error:
                messages.error(request, error.message)
                return redirect(detail_url(booking.pk, next_url))
            log_action(request, "staff_booking_cancelled", booking.pk, family_notified=notify)
            text = "Le rendez-vous a été annulé."
            messages.success(request, text + (" La famille a été prévenue par e-mail." if notify else ""))
            return finish(request, booking.pk, next_url)
    else:
        form = CancelForm(initial={"version": booking.version, "prevenir": not started})

    context = {
        "nav_section": nav_section_for(next_url),
        "booking": booking_header(booking, timeutils.now()),
        "booking_id": booking.pk,
        "form": form,
        "error_list": form.error_list() if form.is_bound else [],
        "next_url": next_url,
        "detail_url": detail_url(booking.pk, next_url),
        "pending": pending,
        "started": started,
    }
    return render(request, "staff/booking_cancel.html", context)


# ---------------------------------------------------------------------------
# Présence (EF-13)
# ---------------------------------------------------------------------------


@require_http_methods(["GET", "HEAD", "POST"])
def booking_attendance(request, pk):
    """Présence : venu, absent, ou remise à « À renseigner ».

    POST uniquement : un GET ne fait que renvoyer au détail du rendez-vous.
    """
    booking = get_visible_booking(request, pk)
    next_url = next_url_of(request)
    if request.method != "POST":
        return redirect(detail_url(booking.pk, next_url))
    refused = refuse_unless_manager(request, booking, "attendance")
    if refused:
        return refused
    limited = too_many_actions(request)
    if limited:
        return limited
    form = AttendanceForm(request.POST)
    if form.has_error("version"):
        messages.error(request, STALE_PAGE_MESSAGE)
        return redirect(detail_url(booking.pk, next_url))
    if not form.is_valid():
        messages.error(request, "La présence demandée n'est pas valide. Rien n'a été modifié.")
        return redirect(detail_url(booking.pk, next_url))
    status = form.cleaned_data["statut"]
    try:
        set_attendance(
            booking_id=booking.pk,
            expected_version=form.cleaned_data["version"],
            actor=Actor.staff(request.user),
            status=status,
        )
    except VersionConflict:
        messages.error(request, VERSION_MESSAGE)
        return redirect(detail_url(booking.pk, next_url))
    except BookingError as error:  # annulé, pas encore commencé…
        messages.error(request, error.message)
        return redirect(detail_url(booking.pk, next_url))
    log_action(request, "staff_booking_attendance", booking.pk, status=status)
    labels = {"attended": "Venu", "absent": "Absent", "confirmed": "À renseigner"}
    messages.success(request, f"La présence a été enregistrée : {labels[status]}.")
    return finish(request, booking.pk, next_url)


# ---------------------------------------------------------------------------
# Lien personnel de la famille (EF-06)
# ---------------------------------------------------------------------------


@require_http_methods(["GET", "HEAD", "POST"])
def booking_link(request, pk):
    """Lien personnel de la famille : en envoyer un nouveau (l'ancien est désactivé), ou le désactiver sans en
    envoyer. Audit UTI-02 : la fiche du rendez-vous envoie ici directement « Envoyer un nouveau lien à la famille »
    (POST, nouveau_lien=on) ; les droits, la version et la limite de débit sont les mêmes pour les deux actions."""
    booking = get_visible_booking(request, pk)
    next_url = next_url_of(request)
    refused = refuse_unless_manager(request, booking, "link")
    if refused:
        return refused
    if booking.anonymized_at is not None or booking.status == Booking.Status.CANCELLED:
        messages.error(request, "Le lien personnel d'un rendez-vous annulé ou effacé n'est plus utile.")
        return redirect(detail_url(booking.pk, next_url))
    link_active = PersonalLink.objects.filter(booking_id=booking.pk, revoked_at__isnull=True).exists()

    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        form = LinkForm(request.POST)
        if form.has_error("version"):
            messages.error(request, STALE_PAGE_MESSAGE)
            return redirect(detail_url(booking.pk, next_url))
        if form.is_valid():
            if form.cleaned_data["version"] != booking.version:
                messages.error(request, VERSION_MESSAGE)
                return redirect(detail_url(booking.pk, next_url))
            send_new = form.cleaned_data["nouveau_lien"]
            try:
                revoke_link(booking_id=booking.pk, actor=Actor.staff(request.user), send_new=send_new)
            except BookingError as error:
                messages.error(request, error.message)
                return redirect(detail_url(booking.pk, next_url))
            log_action(request, "staff_link_revoked", booking.pk, new_link_sent=send_new)
            if send_new and booking.status in Booking.AWAITING_STATUSES:
                # Réservation pas encore confirmée : le nouveau lien part dans une nouvelle demande de confirmation.
                messages.success(
                    request,
                    "Une nouvelle demande de confirmation, avec un nouveau lien, est envoyée à la famille. L'ancien "
                    "lien ne fonctionne plus.",
                )
            elif send_new:
                messages.success(
                    request, "Le lien personnel a été remplacé. La famille reçoit un e-mail avec le nouveau lien."
                )
            else:
                messages.success(
                    request,
                    "Le lien personnel a été désactivé. L'ancien lien ne fonctionne plus et la famille n'a rien reçu.",
                )
            return finish(request, booking.pk, next_url)
    else:
        form = LinkForm(initial={"version": booking.version, "nouveau_lien": not link_active})

    context = {
        "nav_section": nav_section_for(next_url),
        "booking": booking_header(booking, timeutils.now()),
        "booking_id": booking.pk,
        "form": form,
        "error_list": form.error_list() if form.is_bound else [],
        "link_active": link_active,
        "next_url": next_url,
        "detail_url": detail_url(booking.pk, next_url),
    }
    return render(request, "staff/booking_link.html", context)


# ---------------------------------------------------------------------------
# Saisie d'un rendez-vous par un agent (téléphone, guichet)
# ---------------------------------------------------------------------------

KEY_PATTERN = re.compile(r"^[0-9a-f]{32}$")


def idempotency_key(user, token):
    """Clé qui protège du double clic : le même formulaire envoyé deux fois ne crée qu'un rendez-vous."""
    if not KEY_PATTERN.match(token or ""):
        return None
    return f"staff-{user.pk}-{token}"


def look_categories(teachers):
    """Catégories proposées à la saisie d'un rendez-vous : communes et celles des agendas proposés (version 0.6.0)."""
    return categories.for_teachers([teacher.pk for teacher in teachers])


def save_new_booking_look(request, booking, form):
    """Catégorie, couleur propre et rappel choisis à la saisie : écrits après la création (core.services.booking pour
    le rendez-vous, rappel propre à l'agent). Une catégorie devenue impossible entre-temps est simplement ignorée : le
    rendez-vous, lui, est enregistré."""
    if "category" not in form.fields:
        return
    category_id, color, minutes = form.look_values()
    if category_id or color:
        try:
            set_agenda_look(booking_id=booking.pk, category_id=category_id, color=color)
        except (categories.CategoryError, BookingError):
            pass
    if minutes:
        categories.set_reminder(request.user, categories.BOOKING, booking.pk, minutes)


@require_http_methods(["GET", "HEAD", "POST"])
def booking_create(request):
    """Choix du professeur, du jour et d'un créneau libre, puis saisie des informations de l'élève.

    Tout agent qui consulte l'agenda d'un professeur peut y saisir un rendez-vous (version 0.7.0-rc3, demande du
    conservatoire : pas besoin de repasser par le site des familles). Ce qui touche à l'agenda ou à un autre rendez-vous
    reste à qui gère l'agenda : prendre la place d'un rendez-vous « Non » (créneau prioritaire), placer le rendez-vous
    sur un créneau personnel, choisir sa catégorie et sa couleur. Ensuite, le déplacer, le modifier ou l'annuler reste
    aussi réservé à qui gère l'agenda.
    """
    if not permissions.can_book(request.user):
        # Constat d'audit DRO-03 : profil en consultation seule (case « saisir un rendez-vous » décochée), en GET
        # comme en POST.
        security.log_event("staff_action_refused", request, user=request.user, action="create")
        return message_page(
            request,
            403,
            "Saisie non autorisée",
            "Votre profil permet de consulter les agendas, pas d'y enregistrer un rendez-vous.",
            nav_section="bookings",
        )
    snapshot = permissions_of(request)
    teachers = [t for t in visible_teachers(request) if t.active]
    managed = [t for t in teachers if t.pk in snapshot.managed]
    next_url = next_url_of(request)
    if not teachers:
        return message_page(
            request,
            403,
            "Saisie impossible",
            "Aucun agenda que vous consultez ne propose de rendez-vous : vous ne pouvez pas en enregistrer.",
            nav_section="bookings",
        )

    form = None
    posted = request.POST if request.method == "POST" else {}
    # Professeur envoyé : il décide des options réservées à qui gère son agenda (formulaire, liste des créneaux).
    posted_manages = (posted.get("prof") or "") in {str(t.pk) for t in managed}
    # Créneau bloqué par un créneau personnel : l'agent qui gère l'agenda confirme avec une case (sinon, message et
    # saisie gardée).
    allow_personal = posted_manages and posted.get("malgre_personnel") == "1"
    personal_error = ""
    if request.method == "POST":
        limited = too_many_actions(request, "create")
        if limited:
            return limited
        form = BookingCreateForm(
            request.POST,
            priority_question=posted_priority_question(request.POST, teachers),
            category_list=look_categories(managed) if posted_manages else None,
        )
        if form.is_valid():
            teacher_id = form.cleaned_data["prof"]
            if teacher_id not in snapshot.visible or teacher_id not in {t.pk for t in teachers}:
                security.log_event(
                    "staff_action_refused", request, user=request.user, teacher=teacher_id, action="create"
                )
                return message_page(
                    request,
                    403,
                    "Saisie non autorisée",
                    "Vous ne pouvez pas enregistrer de rendez-vous pour ce professeur.",
                    nav_section="bookings",
                )
            values = form.student_values()
            student = StudentInput(
                student_last_name=values["student_last_name"],
                student_first_name=values["student_first_name"],
                email=values["email"],
                instrument=values["instrument"],
                phone=values.get("phone", ""),
            )
            manages = teacher_id in snapshot.managed
            try:
                created, is_new = create_booking(
                    teacher_id=teacher_id,
                    starts_at=form.cleaned_data["creneau"],
                    student=student,
                    idempotency_key=idempotency_key(request.user, request.POST.get("cle")),
                    actor=Actor.staff(request.user),
                    priority_answer=values.get("priority_answer"),
                    allow_personal=allow_personal and manages,
                    allow_replace=manages,
                )
            except PersonalSlotConflict as error:
                if manages:
                    # Rien n'est enregistré : la saisie reste à l'écran, avec le créneau choisi et la case à cocher.
                    personal_error = personal_conflict_message(error, form.cleaned_data["creneau"], CREATE_BUTTON)
                else:
                    # Agenda consulté sans le gérer : un créneau personnel du professeur n'est pas un créneau libre.
                    form.add_error(None, SlotUnavailable.message)
            except ReplacementRefused:
                form.add_error(None, REPLACEMENT_REFUSED_MESSAGE)
            except (SlotUnavailable, LimitReached) as error:
                # La saisie reste à l'écran ; la liste des créneaux ci-dessous est recalculée.
                form.add_error(None, error.message)
            except BookingError as error:
                form.add_error(None, error.message)
            else:
                note, replaced = replacement_note(created)
                if is_new:
                    save_new_booking_look(request, created, form)
                    # Placé (après confirmation) sur un créneau personnel qui bloque les réservations : noté au journal.
                    over = {}
                    if allow_personal and personal.blocks_between(teacher_id, created.starts_at, created.ends_at):
                        over = {"over_personal_slot": True}
                    log_action(
                        request,
                        "staff_booking_created",
                        created.pk,
                        teacher=teacher_id,
                        **replaced_detail(replaced),
                        **over,
                    )
                messages.success(
                    request,
                    "Le rendez-vous a été enregistré. "
                    "La famille reçoit un e-mail de confirmation avec son lien personnel." + note,
                )
                return redirect(detail_url(created.pk, next_url))
        source = request.POST
    else:
        source = request.GET

    day_form = DayChoiceForm(source, teachers=teachers)
    day_form.is_valid()
    # Sans choix : le seul agenda consulté, sinon le seul agenda géré (un professeur arrive sur le sien, et choisit
    # dans la liste celui d'un collègue qu'il consulte).
    default = teachers if len(teachers) == 1 else managed if len(managed) == 1 else []
    chosen = day_form.cleaned_data.get("prof") or (str(default[0].pk) if default else "")
    teacher = next((t for t in teachers if str(t.pk) == chosen), None)
    manages = teacher is not None and teacher.pk in snapshot.managed
    now = timeutils.now()
    picker = None
    if teacher is not None:
        picker = slots.build_slot_picker(
            teacher,
            chosen_day=day_form.cleaned_data.get("jour"),
            default_day=timeutils.local_today(now),
            duration=None,  # chaque créneau avec la durée de sa grille (durées différentes selon l'heure)
            now=now,
            settings=SiteSettings.load(),
            query_for=picker_query(teacher.pk, next_url),
            enforce_horizon=True,  # comme pour les familles : create_booking applique l'horizon
            # Agent qui gère l'agenda : il peut placer un élève prioritaire sur un créneau « Non », et un rendez-vous
            # sur un créneau personnel (marqué, confirmation demandée). Agenda seulement consulté : créneaux libres.
            include_replaceable=manages,
            include_personal=manages,
        )
    if form is None:
        # Arrivée depuis l'agenda (créneau prioritaire libre, « Remplacer par un élève prioritaire ») : le créneau et
        # la réponse sont déjà choisis.
        answer = request.GET.get("reponse", "")
        answer = answer if answer in priority.ANSWERS else ""
        if teacher is not None:
            category_list = look_categories([teacher]) if manages else None
        else:
            category_list = look_categories(managed) if managed else None
        form = BookingCreateForm(
            initial={
                "prof": teacher.pk if teacher else "",
                "priority_answer": answer,
                **(BookingCreateForm.look_initial() if category_list is not None else {}),
            },
            priority_question=picker.priority_slot.priority_question if picker and picker.priority_slot else "",
            category_list=category_list,
        )
    chosen_slot = request.POST.get("creneau", "") if request.method == "POST" else request.GET.get("creneau", "")
    context = {
        "nav_section": "bookings",
        "form": form,
        "error_list": personal_error_list(form, personal_error) if form.is_bound else day_form.error_list(),
        "day_form": day_form,
        "picker": picker,
        "target": teacher,
        "teachers": teachers,
        "page_url": reverse("staff:booking_create"),
        "personal_error": personal_error,
        "personal_confirmed": allow_personal,
        # Agenda consulté sans le gérer : la page dit que la suite (déplacer, modifier, annuler) revient à qui le gère.
        "read_only_teacher": teacher is not None and not manages,
        "next_url": next_url,
        "key": uuid.uuid4().hex,
        "chosen_slot": chosen_slot,
        # Ce que la réponse « Non » implique, avec la date limite (staff/slots.py, SlotPicker.answer_note).
        "answer_note": picker.answer_note(chosen_slot) if picker else "",
        "back_url": next_url or reverse("staff:agenda"),
    }
    return render(request, "staff/booking_create.html", context)


def posted_priority_question(data, teachers):
    """Question du créneau prioritaire envoyé (formulaire de saisie), ou "" si le créneau n'est pas prioritaire.

    Le champ de la réponse n'existe dans le formulaire que pour un créneau prioritaire : il est relu ici, côté serveur,
    à partir du professeur et du créneau envoyés.
    """
    teacher = next((t for t in teachers if str(t.pk) == (data.get("prof") or "")), None)
    starts_at = timeutils.parse_iso_datetime(data.get("creneau") or "")
    if teacher is None or starts_at is None:
        return ""
    slot = availability.find_slot(teacher, starts_at, include_replaceable=True, include_personal=True)
    return slot.priority_question if slot is not None and slot.priority else ""
