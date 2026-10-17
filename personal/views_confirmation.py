"""Confirmation par e-mail des réservations en ligne, côté lien personnel (core/services/confirmation.py).

L'e-mail de demande de confirmation contient le lien personnel habituel. Tant que la réservation n'est pas
confirmée, la page « Mon rendez-vous » est remplacée par celle-ci :
- en attente : récapitulatif, échéance et bouton « Confirmer ma réservation » (formulaire POST : ouvrir le lien,
  ce que font les antivirus de messagerie, ne confirme rien) ;
- délai dépassé : message clair, et proposition de réserver de nouveau le même créneau s'il est encore libre ;
- annulée par le conservatoire avant confirmation : message et lien vers les disponibilités.
Une fois la réservation confirmée, la page « Mon rendez-vous » habituelle s'affiche avec le même lien.
"""

from urllib.parse import urlencode

from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core import security, timeutils
from core.models import Booking
from core.services import availability, confirmation
from personal import display
from personal.views import (
    CHANGE_LIMIT,
    CHANGE_WINDOW_SECONDS,
    family_session_required,
    private_page,
    too_many_attempts,
)

CONFIRMED_MESSAGE = (
    "Votre réservation est confirmée. Un e-mail de confirmation vous a été envoyé\u00a0; "
    "gardez-le\u00a0: son lien permet de consulter, déplacer ou annuler ce rendez-vous."
)


def rebook_url(booking, now):
    """Adresse du formulaire de réservation pour le même créneau s'il est encore libre, sinon None."""
    teacher = booking.teacher
    if not teacher.active or booking.starts_at <= now:
        return None
    slot = availability.find_slot(teacher, booking.starts_at, now=now)
    if slot is None:
        return None
    url = reverse("public:booking_form", kwargs={"teacher_id": teacher.pk})
    return f"{url}?{urlencode({'debut': slot.iso})}"


def unconfirmed_home(request, link):
    """Page « Mon rendez-vous » d'une réservation jamais confirmée (appelée par personal.views.home)."""
    booking = link.booking
    now = timeutils.now()
    if booking.status == Booking.Status.PENDING and confirmation.is_overdue(booking, now):
        # Échéance passée, minuteur pas encore passé : on libère le créneau tout de suite.
        booking = confirmation.expire_if_overdue(booking_id=booking.pk, now=now)
    state = confirmation.outcome_of(booking)
    context = {
        "summary": display.booking_summary(booking, now),
        "state": state,
        "deadline": booking.confirm_by,
        "rebook_url": rebook_url(booking, now) if state == confirmation.EXPIRED else None,
        "availability_url": reverse("public:availability", kwargs={"teacher_id": booking.teacher_id})
        if booking.teacher.active
        else reverse("public:home"),
    }
    return render(request, "personal/unconfirmed.html", context)


@private_page
@require_POST
@family_session_required
def confirm(request, link):
    """POST /rendez-vous/confirmer/ : la famille confirme sa réservation (protégé par le jeton CSRF)."""
    if not security.allow(f"personal-change:{link.pk}", CHANGE_LIMIT, CHANGE_WINDOW_SECONDS):
        return too_many_attempts(request)
    booking, outcome = confirmation.confirm(booking_id=link.booking_id)
    if outcome == confirmation.CONFIRMED:
        security.log_event("personal_confirm", request, booking=booking.pk)
        messages.success(request, CONFIRMED_MESSAGE)
    elif outcome == confirmation.ALREADY_CONFIRMED:
        # Double clic ou deuxième onglet : même résultat que si la confirmation venait de réussir.
        messages.success(request, "Votre réservation est déjà confirmée.")
    # Délai dépassé ou réservation annulée : la page du rendez-vous l'explique.
    return redirect("personal:home")
