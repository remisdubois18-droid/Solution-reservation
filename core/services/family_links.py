"""« Recevoir de nouveau mes liens » : une famille qui a perdu son e-mail redemande ses liens personnels (audit UTI-05).

La famille saisit son adresse sur le site public (public/views_links.py). Ce service met en file, pour chaque
rendez-vous À VENIR et non effacé enregistré à cette adresse exacte (forme enregistrée, blocklist.normalize_email),
un e-mail « family_links » qui redonne le lien personnel de ce rendez-vous. Règles :

- l'e-mail part à l'adresse du rendez-vous, qui est l'adresse saisie (comparaison exacte sur la forme enregistrée) :
  jamais vers une autre adresse ;
- seuls les rendez-vous confirmés et à venir comptent (`Booking.Status.CONFIRMED`, début dans le futur,
  `anonymized_at` vide). Une réservation en attente de confirmation a sa propre page « Renvoyer l'e-mail » ;
- le lien vient de `tokens.email_token` : le lien actif est REPRIS (aucun nouveau type de jeton, aucun lien en cours
  n'est coupé) ; un rendez-vous sans lien en reçoit un ; si un agent a désactivé tous les liens du rendez-vous,
  aucun n'est recréé et l'e-mail renvoie vers le conservatoire (même règle que les rappels) ;
- au plus MAX_BOOKINGS rendez-vous par demande (les plus proches), pour borner le nombre d'e-mails.

La vue ne dit JAMAIS si l'adresse est connue : elle répond pareil, dans le même temps, que ce service ait mis des
e-mails en file ou non. Les limites de fréquence (adresse IP, adresse e-mail) sont dans la vue.
"""

from django.db import transaction

from core import timeutils
from core.models import Booking, BookingEvent
from core.services import blocklist
from core.services.booking_common import Actor, queue_family_email, record_event

FAMILY_LINKS_KIND = "family_links"
# Nombre maximal de rendez-vous (donc d'e-mails) pour une seule demande.
MAX_BOOKINGS = 10
# Auteur noté dans l'historique du rendez-vous : on ne sait pas qui a fait la demande, seulement d'où elle vient.
ACTOR_LABEL = "Site public (« Recevoir de nouveau mes liens »)"


def upcoming_bookings(address, now=None):
    """Rendez-vous confirmés, à venir et non effacés enregistrés à cette adresse (forme enregistrée), les plus proches
    d'abord, MAX_BOOKINGS au plus."""
    normalized = blocklist.normalize_email(address)
    if "@" not in normalized:
        return []
    now = now or timeutils.now()
    return list(
        Booking.objects.filter(
            email=normalized,
            status=Booking.Status.CONFIRMED,
            starts_at__gt=now,
            anonymized_at__isnull=True,
        )
        .order_by("starts_at", "pk")
        .values_list("pk", flat=True)[:MAX_BOOKINGS]
    )


def send_links(address, now=None):
    """Met en file un e-mail de lien personnel par rendez-vous à venir de cette adresse ; renvoie le nombre d'e-mails.

    Chaque rendez-vous est verrouillé et revérifié (il a pu être annulé ou déplacé entre-temps) ; s'il est déjà
    verrouillé par une autre opération, il est sauté (la famille peut redemander). L'historique du rendez-vous garde
    la trace de l'envoi (« Envoi d'un nouveau lien personnel », auteur « Site public »).
    """
    now = now or timeutils.now()
    sent = 0
    for booking_id in upcoming_bookings(address, now):
        with transaction.atomic():
            # Verrou sans attente (skip_locked) : un rendez-vous qu'un agent modifie à cet instant est sauté. Attendre
            # le verrou allongerait la réponse pour une adresse connue seulement, au-delà de la durée minimale.
            booking = (
                Booking.objects.select_for_update(of=("self",), skip_locked=True)
                .select_related("teacher")
                .filter(pk=booking_id)
                .first()
            )
            if booking is None or booking.status != Booking.Status.CONFIRMED or booking.starts_at <= now:
                continue
            if booking.anonymized_at:
                continue
            event = record_event(booking, Actor.system(ACTOR_LABEL), BookingEvent.Action.LINK_SENT)
            if queue_family_email(FAMILY_LINKS_KIND, booking, f"e{event.pk}") is not None:
                sent += 1
    return sent
