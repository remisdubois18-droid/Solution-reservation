"""Confirmation par e-mail des réservations en ligne, côté lien personnel (core/services/confirmation.py).

L'e-mail de demande de confirmation contient le lien personnel habituel. Tant que la réservation n'est pas
confirmée, la page « Mon rendez-vous » est remplacée par celle-ci :
- en attente : échéance, bouton « Confirmer ma réservation » tout de suite visible (formulaire POST : ouvrir le
  lien, ce que font les antivirus de messagerie, ne confirme rien), récapitulatif, et « Annuler cette réservation »
  pour la famille qui s'est trompée ;
- délai dépassé : message clair, et « Réserver de nouveau ce créneau » s'il est encore libre, en un clic : la
  nouvelle réservation reprend l'élève et l'adresse, et elle est confirmée tout de suite (ouvrir le lien reçu à
  cette adresse vient de prouver qu'elle fonctionne) ;
- annulée par le conservatoire avant confirmation : message et lien vers les disponibilités.
Une fois la réservation confirmée, la page « Mon rendez-vous » habituelle s'affiche avec le même lien.
"""

from urllib.parse import urlencode

from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core import security, timeutils
from core.models import Booking, PersonalLink
from core.services import availability, confirmation
from core.services.booking import AddressBlocked, BookingError, LimitReached, SlotUnavailable, rebook_after_expiry
from personal import display
from personal.views import (
    CHANGE_LIMIT,
    CHANGE_WINDOW_SECONDS,
    SESSION_KEY,
    cancelled_by_family,
    family_can_cancel_pending,
    family_session_required,
    other_booking,
    private_page,
    too_many_attempts,
)

CONFIRMED_MESSAGE = (
    "Votre réservation est confirmée. Un e-mail de confirmation vous a été envoyé ; "
    "gardez-le : son lien permet de consulter, déplacer ou annuler ce rendez-vous."
)
REBOOKED_MESSAGE = (
    "Votre rendez-vous est réservé et confirmé. Un e-mail de confirmation vous a été envoyé avec un nouveau lien "
    "personnel ; gardez-le : il permet de consulter, déplacer ou annuler ce rendez-vous."
)
REBOOK_TAKEN_MESSAGE = "Ce créneau vient d'être pris. Choisissez un autre créneau."
# Plafond par adresse ou liste de blocage : même message neutre que la réservation en ligne.
REBOOK_REFUSED_MESSAGE = "Réservation impossible en ligne pour le moment. Contactez le conservatoire."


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
    if state == confirmation.CANCELLED and cancelled_by_family(booking):
        # Annulée par la famille elle-même avant confirmation : page « Votre réservation est annulée ».
        return redirect("personal:cancelled")
    context = {
        "summary": display.booking_summary(booking, now),
        "state": state,
        "deadline": booking.confirm_by,
        "can_cancel": family_can_cancel_pending(booking, now),
        "rebook_url": rebook_url(booking, now) if state == confirmation.EXPIRED else None,
        "availability_url": reverse("public:availability", kwargs={"teacher_id": booking.teacher_id})
        if booking.teacher.active
        else reverse("public:home"),
        # Saisie reprise par le formulaire de réservation (« Choisir un autre créneau », voir personal.js).
        "prefill": {
            "email": booking.email,
            "phone": booking.phone,
            "student_last_name": booking.student_last_name,
            "student_first_name": booking.student_first_name,
            "instrument": booking.instrument,
            "class_name": booking.class_name,
        },
    }
    return render(request, "personal/unconfirmed.html", context)


@private_page
@require_POST
@family_session_required
def confirm(request, link):
    """POST /rendez-vous/confirmer/ : la famille confirme sa réservation (protégé par le jeton CSRF)."""
    mismatch = other_booking(request, link)
    if mismatch is not None:
        return mismatch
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


@private_page
@require_POST
@family_session_required
def rebook(request, link):
    """POST /rendez-vous/reserver/ : même créneau, même élève, après le délai de confirmation dépassé.

    Audit ux-familles#7 : le bouton menait au formulaire vide (tout ressaisir, puis attendre un nouvel e-mail et
    confirmer encore). La nouvelle réservation passe par core.services.booking (créneau revérifié, liste de blocage,
    plafond par adresse) ; la session suit ensuite son lien, envoyé aussi par e-mail.
    """
    mismatch = other_booking(request, link)
    if mismatch is not None:
        return mismatch
    if not security.allow(f"personal-change:{link.pk}", CHANGE_LIMIT, CHANGE_WINDOW_SECONDS):
        return too_many_attempts(request)
    try:
        booking, created = rebook_after_expiry(booking_id=link.booking_id)
    except SlotUnavailable:
        messages.error(request, REBOOK_TAKEN_MESSAGE)
        return redirect("personal:home")
    except (LimitReached, AddressBlocked):
        messages.error(request, REBOOK_REFUSED_MESSAGE)
        return redirect("personal:home")
    except BookingError:
        # Réservation qui n'est plus « délai dépassé » (anonymisée…) : la page du rendez-vous l'explique.
        return redirect("personal:home")
    new_link = PersonalLink.objects.filter(booking=booking, revoked_at__isnull=True).order_by("-created_at").first()
    if new_link is not None:
        request.session[SESSION_KEY] = new_link.pk
    if created:
        security.log_event("personal_rebook", request, booking=booking.pk, previous=link.booking_id)
    messages.success(request, REBOOKED_MESSAGE)
    return redirect("personal:home")
