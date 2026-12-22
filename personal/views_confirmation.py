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
from core.services import availability, confirmation, priority
from core.services.booking import (
    CLAIM_FAILED,
    AddressBlocked,
    BookingError,
    LimitReached,
    SlotUnavailable,
    confirm_reservation,
    rebook_after_expiry,
    rebookings_of,
)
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
    "Votre réservation est confirmée. Un e-mail de confirmation va vous être envoyé ; "
    "gardez-le : son lien permet de consulter, déplacer ou annuler ce rendez-vous."
)
REBOOKED_MESSAGE = (
    "Votre rendez-vous est réservé et confirmé. Un e-mail de confirmation va vous être envoyé avec un nouveau lien "
    "personnel ; gardez-le : il permet de consulter, déplacer ou annuler ce rendez-vous."
)
# Réservation déjà refaite depuis ce lien et toujours active (double clic, ancien e-mail rouvert) : on la montre.
ALREADY_REBOOKED_MESSAGE = (
    "Vous avez déjà réservé de nouveau (référence {reference}). Voici ce rendez-vous ; gardez l'e-mail de "
    "confirmation reçu pour lui : son lien permet de le consulter, le déplacer ou l'annuler."
)
# … mais elle n'est plus accessible depuis ce lien (adresse changée par le conservatoire, lien remplacé).
REBOOKED_ELSEWHERE_MESSAGE = (
    "Vous avez déjà réservé de nouveau (référence {reference}). Pour consulter ce rendez-vous, utilisez le lien reçu "
    "dans son e-mail de confirmation, ou contactez le conservatoire."
)
REBOOK_TAKEN_MESSAGE = "Ce créneau n'est plus disponible. Choisissez un autre créneau."
# Demande prioritaire confirmée trop tard (date limite de remplacement passée, autre élève prioritaire arrivé avant).
CLAIM_FAILED_MESSAGE = (
    "Ce créneau n'est plus disponible\u00a0: il ne peut plus être remplacé. Votre demande est annulée\u00a0; "
    "choisissez un autre créneau ci-dessous, sans rien ressaisir."
)
# Plafond par adresse ou liste de blocage : même message neutre que la réservation en ligne.
REBOOK_REFUSED_MESSAGE = "Réservation impossible en ligne pour le moment. Contactez le conservatoire."


def rebook_slot(booking, now):
    """Le même créneau s'il peut encore être réservé, sinon None.

    Réponse « Oui » (demande prioritaire expirée, par exemple) : le créneau peut aussi être « Déjà réservé » par un
    rendez-vous « Non » encore remplaçable (slot.is_replaceable) ; le réserver de nouveau prend alors sa place.
    """
    teacher = booking.teacher
    if not teacher.active or booking.starts_at <= now:
        return None
    return availability.find_slot(
        teacher, booking.starts_at, now=now, include_replaceable=booking.priority_answer == "yes", family=True
    )


def slot_form_url(teacher_id, slot):
    """Adresse du formulaire de réservation pour ce créneau du professeur."""
    url = reverse("public:booking_form", kwargs={"teacher_id": teacher_id})
    return f"{url}?{urlencode({'debut': slot.iso})}"


def rebook_url(booking, now):
    """Adresse du formulaire de réservation pour le même créneau s'il peut encore être réservé, sinon None."""
    slot = rebook_slot(booking, now)
    return slot_form_url(booking.teacher_id, slot) if slot is not None else None


def rebooked_link(old, rebooked):
    """Lien actif de la réservation refaite, si celui de l'ancienne peut y mener (même adresse), sinon None.

    Le lien de l'ancienne réservation prouve l'adresse qui l'a reçu : il ne donne accès à la nouvelle que si elle
    porte toujours cette adresse (le conservatoire a pu la changer, ce qui retire l'accès à l'ancienne adresse).
    """
    if rebooked.email != old.email or rebooked.anonymized_at is not None:
        return None
    return PersonalLink.objects.filter(booking=rebooked, revoked_at__isnull=True).order_by("-created_at").first()


def unconfirmed_home(request, link):
    """Page « Mon rendez-vous » d'une réservation jamais confirmée (appelée par personal.views.home).

    Délai dépassé et réservation déjà refaite depuis ce lien (relecture du correctif ux-familles#7) : la page
    l'annonce (référence, date, horaire) au lieu de proposer de nouveau le créneau ou un autre créneau ; si cette
    nouvelle réservation a été annulée depuis, la page le dit et propose de réserver de nouveau comme d'habitude.
    """
    booking = link.booking
    now = timeutils.now()
    if booking.status in Booking.AWAITING_STATUSES and confirmation.is_overdue(booking, now):
        # Échéance passée, minuteur pas encore passé : on libère le créneau tout de suite.
        booking = confirmation.expire_if_overdue(booking_id=booking.pk, now=now)
    state = confirmation.outcome_of(booking)
    if state == confirmation.CANCELLED and cancelled_by_family(booking):
        # Annulée par la famille elle-même avant confirmation : page « Votre réservation est annulée ».
        return redirect("personal:cancelled")
    rebooked = rebookings_of(booking).first() if state == confirmation.EXPIRED else None
    rebooked_active = rebooked is not None and rebooked.status != Booking.Status.CANCELLED
    slot = rebook_slot(booking, now) if state == confirmation.EXPIRED and not rebooked_active else None
    # Demande prioritaire à confirmer : ce que donnerait la confirmation maintenant (booking.confirm_claim), comme sur
    # la page « Votre demande reste à confirmer » et dans l'e-mail. Plus possible : le bouton du formulaire de
    # confirmation devient « Choisir un autre créneau » (la confirmation annule alors la demande, puis la page propose
    # un autre créneau sans rien ressaisir).
    prospect = (
        availability.claim_prospect(booking, now)
        if booking.status == Booking.Status.CLAIM and state == Booking.Status.PENDING
        else availability.ClaimProspect(True)
    )
    context = {
        "summary": display.booking_summary(booking, now),
        "state": state,
        # Demande prioritaire à confirmer : le créneau n'est pas encore à elle (core/services/priority.py).
        "is_claim": booking.status == Booking.Status.CLAIM,
        # … ou demande prioritaire expirée : elle n'a jamais occupé le créneau, qui n'a donc pas été « libéré ».
        "was_claim": priority.was_claim(booking),
        "claim_until": prospect.until if prospect.possible else None,
        "claim_lost": prospect.lost,
        "claim_closed_at": prospect.until if prospect.lost else None,
        "deadline": booking.confirm_by,
        # Après une échéance qui tombe au début du rendez-vous (deadline_for), le créneau n'est plus proposé à personne.
        "deadline_before_start": booking.confirm_by is not None and booking.confirm_by < booking.starts_at,
        "can_cancel": family_can_cancel_pending(booking, now),
        "rebooked": rebooked,
        "rebooked_active": rebooked_active,
        "rebooked_reachable": rebooked_active and rebooked_link(booking, rebooked) is not None,
        "rebook_url": slot_form_url(booking.teacher_id, slot) if slot is not None else None,
        # Créneau « Déjà réservé » par un élève « Non » : le réserver de nouveau prend sa place (la page le dit).
        "rebook_replaces": slot is not None and slot.is_replaceable,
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
    try:
        booking, outcome = confirm_reservation(booking_id=link.booking_id)
    except BookingError:
        messages.error(request, CLAIM_FAILED_MESSAGE)
        return redirect("personal:home")
    if outcome == confirmation.CONFIRMED:
        # Demande prioritaire confirmée : le rendez-vous « Non » qu'elle remplace (qui remplace qui).
        security.log_event("personal_confirm", request, booking=booking.pk, **priority.log_detail(booking))
        messages.success(request, CONFIRMED_MESSAGE)
    elif outcome == CLAIM_FAILED:
        # Demande prioritaire qui ne peut plus aboutir : la page propose d'autres créneaux (personal.views_priority).
        messages.error(request, CLAIM_FAILED_MESSAGE)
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
    plafond par adresse) ; la session suit ensuite son lien, envoyé aussi par e-mail. Réservation déjà refaite et
    toujours active : la session la rejoint (bouton « Voir ce rendez-vous » de l'ancienne page, double clic) avec un
    message exact ; si elle porte une autre adresse depuis, la session ne la rejoint pas.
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
    new_link = rebooked_link(link.booking, booking)
    if new_link is None:
        # Réservation déjà refaite, mais plus accessible depuis ce lien : on le dit, sans changer de rendez-vous.
        messages.info(request, REBOOKED_ELSEWHERE_MESSAGE.format(reference=booking.reference))
        return redirect("personal:home")
    request.session[SESSION_KEY] = new_link.pk
    if created and booking.status == Booking.Status.CONFIRMED:
        security.log_event("personal_rebook", request, booking=booking.pk, previous=link.booking_id)
        messages.success(request, REBOOKED_MESSAGE)
    else:
        # Déjà refaite (double clic, ancien e-mail rouvert) : la page montre ce rendez-vous tel qu'il est aujourd'hui
        # (déplacé, passé…), jamais « réservé et confirmé » à tort.
        messages.info(request, ALREADY_REBOOKED_MESSAGE.format(reference=booking.reference))
    return redirect("personal:home")
