"""Créneaux prioritaires, côté lien personnel (core/services/priority.py).

- Rendez-vous remplacé par un élève prioritaire, ou demande prioritaire qui n'a pas abouti à sa confirmation : la page
  « Mon rendez-vous » explique ce qui s'est passé et propose de choisir un autre créneau chez le même professeur, SANS
  rien ressaisir (`elsewhere_home`, puis `choose`). Ouvrir le lien reçu à cette adresse prouve l'adresse : le nouveau
  rendez-vous est confirmé tout de suite (core.services.booking.rebook_elsewhere).
- Le choix suit les règles de la réservation : un créneau prioritaire pose la question « Oui / Non » ; un créneau déjà
  réservé avec « Non » n'est possible qu'avec « Oui ».
Comme le reste du lien personnel : GET n'enregistre rien ; POST protégé par le jeton CSRF, référence du rendez-vous
affiché contrôlée (`other_booking`), limitation de débit par lien.
"""

import datetime as dt
from urllib.parse import urlencode

from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from core import security, timeutils
from core.models import Booking, PersonalLink, SiteSettings
from core.services import availability, priority
from core.services.booking import (
    AddressBlocked,
    BookingError,
    InvalidStatus,
    LimitReached,
    PriorityAnswerRequired,
    ReplacementRefused,
    SlotUnavailable,
    can_rebook_elsewhere,
    rebook_elsewhere,
    rebookings_elsewhere_of,
)
from personal import display
from personal.forms import DayChoiceForm, SlotChoiceForm
from personal.views import (
    CHANGE_LIMIT,
    CHANGE_WINDOW_SECONDS,
    SESSION_KEY,
    family_session_required,
    first_day_with_free,
    free_day_link,
    other_booking,
    private_page,
    too_many_attempts,
    week_days,
)

CHOSEN_MESSAGE = (
    "Votre nouveau rendez-vous est réservé et confirmé. Un e-mail de confirmation va vous être envoyé avec un nouveau "
    "lien personnel ; gardez-le : il permet de consulter, déplacer ou annuler ce rendez-vous."
)
ALREADY_CHOSEN_MESSAGE = (
    "Vous avez déjà choisi un autre créneau (référence {reference}). Voici ce rendez-vous ; gardez l'e-mail de "
    "confirmation reçu pour lui."
)
CHOSEN_ELSEWHERE_MESSAGE = (
    "Vous avez déjà choisi un autre créneau (référence {reference}). Pour le consulter, utilisez le lien reçu dans son "
    "e-mail de confirmation, ou contactez le conservatoire."
)
TAKEN_MESSAGE = "Ce créneau vient d'être pris. Choisissez un autre créneau."
PRIORITY_ONLY_MESSAGE = (
    "Ce créneau est déjà réservé : il reste possible seulement pour {someone}. Choisissez un autre créneau."
)
ANSWER_MESSAGE = "Répondez à la question posée pour ce créneau prioritaire : « Oui » ou « Non »."
ANSWER_ERROR = "reponse"  # paramètre « erreur » de la page après un envoi sans réponse
REFUSED_MESSAGE = "Réservation impossible en ligne pour le moment. Contactez le conservatoire."


def choose_url(reference, day=None, slot=None):
    """Adresse de la page « Choisir un autre créneau » (jour affiché, créneau choisi)."""
    query = {"ref": reference}
    if day is not None:
        query["jour"] = day.isoformat()
    if slot is not None:
        query["creneau"] = slot.iso
    url = f"{reverse('personal:choose')}?{urlencode(query)}"
    return url + ("#confirmer" if slot is not None else "#creneaux" if day is not None else "")


def reached_rebooking(old):
    """Rendez-vous déjà pris depuis ce lien et toujours actif, avec son lien s'il est accessible (même adresse)."""
    rebooked = rebookings_elsewhere_of(old).first()
    if rebooked is None or rebooked.status == Booking.Status.CANCELLED:
        return None, None
    if rebooked.email != old.email or rebooked.anonymized_at is not None:
        return rebooked, None
    link = PersonalLink.objects.filter(booking=rebooked, revoked_at__isnull=True).order_by("-created_at").first()
    return rebooked, link


def elsewhere_home(request, link):
    """« Mon rendez-vous » d'un rendez-vous remplacé ou d'une demande prioritaire qui n'a pas abouti."""
    booking = link.booking
    rebooked, rebooked_link = reached_rebooking(booking)
    context = {
        "summary": display.booking_summary(booking),
        "replaced": priority.was_replaced(booking),
        "someone": priority.someone(booking.priority_reason),
        "rebooked": rebooked,
        "rebooked_reachable": rebooked_link is not None,
        "can_choose": rebooked is None and booking.teacher.active,
        "choose_url": choose_url(booking.reference),
    }
    return render(request, "personal/elsewhere.html", context)


@private_page
@require_http_methods(["GET", "HEAD", "POST"])
@family_session_required
def choose(request, link):
    """Choisir un autre créneau chez le même professeur, sans rien ressaisir (rendez-vous remplacé, demande non
    aboutie). GET : semaine, créneaux du jour, puis le créneau choisi avec la question éventuelle ; POST : réservation.
    """
    mismatch = other_booking(request, link)
    if mismatch is not None:
        return mismatch
    booking = link.booking
    if not can_rebook_elsewhere(booking) or not booking.teacher.active:
        return redirect("personal:home")
    if request.method == "POST":
        return perform_choose(request, link)
    if reached_rebooking(booking)[0] is not None:
        return redirect("personal:home")

    now = timeutils.now()
    site_settings = SiteSettings.load()
    today = timeutils.local_today(now)
    last_day = today + dt.timedelta(days=site_settings.booking_horizon_days)
    reference = booking.reference

    chosen = None
    slot_form = SlotChoiceForm(request.GET if "creneau" in request.GET else None)
    if slot_form.is_bound and slot_form.is_valid():
        chosen = availability.find_slot(
            booking.teacher,
            slot_form.cleaned_data["creneau"],
            now=now,
            settings=site_settings,
            include_replaceable=True,
            for_family=True,
        )
        if chosen is None:
            messages.error(request, TAKEN_MESSAGE)

    form = DayChoiceForm(request.GET if "jour" in request.GET else None, first_day=today, last_day=last_day)
    chosen_day = form.cleaned_data["jour"] if form.is_valid() else None
    if chosen is not None:
        chosen_day = timeutils.to_local(chosen.starts_at).date()
    start_day = chosen_day or min(max(today, timeutils.to_local(booking.starts_at).date()), last_day)
    monday = timeutils.monday_of(start_day)
    # Créneaux tels qu'ils sont proposés aux familles : le nouveau rendez-vous prend celui qui est choisi (durée de sa
    # grille), comme une réservation en ligne (core.services.booking.rebook_elsewhere).
    by_day = availability.free_slots_by_day(
        booking.teacher,
        monday,
        monday + dt.timedelta(days=6),
        now=now,
        settings=site_settings,
        include_replaceable=True,
        for_family=True,
    )
    selected_day = chosen_day
    if selected_day is None:
        # Premier jour qui a des créneaux libres (à défaut, des créneaux « Déjà réservé »), comme le déplacement.
        selected_day = first_day_with_free(week_days(monday, None, by_day, today, last_day), start_day)
    day_slots = by_day.get(selected_day, []) if today <= selected_day <= last_day else []

    def day_link(day):
        return choose_url(reference, day) if today <= day <= last_day and by_day[day] else ""

    days = week_days(monday, selected_day, by_day, today, last_day, reference)
    for day in days:
        day["url"] = day_link(day["date"])
    previous_week, next_week = monday - dt.timedelta(days=7), monday + dt.timedelta(days=7)
    next_url = choose_url(reference, next_week) if next_week <= last_day else ""
    context = {
        "summary": display.booking_summary(booking, now),
        "replaced": priority.was_replaced(booking),
        "reference": reference,
        "form": form,
        "week_title": display.week_label(monday),
        "days": days,
        "week_has_replaceable": any(day["replaceable"] for day in days),
        "week_audience": priority.audience_of(
            slot for day in days if day["in_range"] for slot in by_day[day["date"]]
        ),
        "previous_url": choose_url(reference, max(previous_week, today))
        if previous_week + dt.timedelta(days=6) >= today
        else "",
        "next_url": next_url,
        "next_free": free_day_link(days, selected_day, next_url),
        "is_current_week": monday == timeutils.monday_of(today),
        "current_week_url": choose_url(reference, today),
        "selected_day": selected_day,
        "shown": priority.slot_groups(day_slots, lambda slot: choose_url(reference, slot=slot)),
        "has_slots": bool(day_slots),
        "first_day": today,
        "last_day": last_day,
        "chosen": chosen,
        "priority_warning": priority.form_warning(chosen, now),
        # Demande prioritaire qui n'a pas abouti : la famille avait répondu « Oui » ; sa réponse est reprise.
        "answer": booking.priority_answer if chosen is not None and chosen.priority else "",
        # Envoi sans réponse : l'erreur s'affiche aussi dans la question, et le titre commence par « Erreur : ».
        "answer_error": ANSWER_MESSAGE
        if chosen is not None and chosen.priority and request.GET.get("erreur") == ANSWER_ERROR
        else "",
    }
    return render(request, "personal/choose.html", context)


def perform_choose(request, link):
    """POST : réserve le créneau choisi pour le même élève, à la même adresse (rebook_elsewhere)."""
    booking = link.booking
    reference = booking.reference
    if not security.allow(f"personal-change:{link.pk}", CHANGE_LIMIT, CHANGE_WINDOW_SECONDS):
        return too_many_attempts(request)
    form = SlotChoiceForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Ce créneau n'est pas valide. Choisissez-en un autre.")
        return redirect(choose_url(reference))
    starts_at = form.cleaned_data["creneau"]
    day = timeutils.to_local(starts_at).date()
    answer = request.POST.get("priority_answer") or None
    try:
        new, created = rebook_elsewhere(booking_id=booking.pk, starts_at=starts_at, priority_answer=answer)
    except PriorityAnswerRequired:
        messages.error(request, ANSWER_MESSAGE)
        # « erreur=reponse » : la page affiche aussi l'erreur dans la question (voir choose).
        query = urlencode({"creneau": starts_at.isoformat(), "erreur": ANSWER_ERROR})
        return redirect(f"{choose_url(reference)}&{query}#confirmer")
    except ReplacementRefused:
        messages.error(request, PRIORITY_ONLY_MESSAGE.format(someone=priority.someone(booking.priority_reason)))
        return redirect(choose_url(reference, day))
    except SlotUnavailable:
        messages.error(request, TAKEN_MESSAGE)
        return redirect(choose_url(reference, day))
    except (LimitReached, AddressBlocked):
        messages.error(request, REFUSED_MESSAGE)
        return redirect("personal:home")
    except (InvalidStatus, BookingError):
        return redirect("personal:home")
    rebooked, new_link = reached_rebooking(booking)
    if new_link is None:
        messages.info(request, CHOSEN_ELSEWHERE_MESSAGE.format(reference=new.reference))
        return redirect("personal:home")
    request.session[SESSION_KEY] = new_link.pk
    if created:
        # Événement propre (et non « personal_rebook », réservation refaite après le délai de confirmation) : autre
        # créneau choisi après un remplacement ou une demande prioritaire qui n'a pas abouti.
        security.log_event(
            "personal_rebook_elsewhere", request, booking=new.pk, previous=booking.pk, **priority.log_detail(new)
        )
        messages.success(request, CHOSEN_MESSAGE)
    else:
        messages.info(request, ALREADY_CHOSEN_MESSAGE.format(reference=new.reference))
    return redirect("personal:home")
