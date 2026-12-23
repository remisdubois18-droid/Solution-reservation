"""Renvoi des liens personnels à la demande de la famille (« Recevoir de nouveau mes liens »).

Une famille qui a perdu l'e-mail de confirmation saisit son adresse sur /rendez-vous/mes-liens/. Règles :
- le site répond TOUJOURS la même chose, que l'adresse soit connue ou non (personal/views_links.py). La page ne fait
  qu'enregistrer une demande (`request_links` : une ligne LinkResendRequest, la même pour toute adresse) ; la
  recherche des rendez-vous et la mise en file des e-mails sont faites par la tâche planifiée (`process_requests`,
  run_scheduled, chaque minute). Ni le contenu, ni le temps de réponse, ni l'occupation des processus du serveur
  web ne dépendent donc de l'adresse ;
- l'adresse est comparée sous sa forme enregistrée (blocklist.normalize_email : Unicode normalisé, minuscules,
  domaine en ASCII). Un e-mail part seulement à l'adresse enregistrée sur le rendez-vous, et seulement si sa forme
  normalisée est celle de l'adresse saisie : jamais à une variante « +… », jamais à une autre adresse ;
- seuls les rendez-vous à venir, non anonymisés, sont concernés : confirmés (e-mail `family_link_resent`), ou en
  attente de confirmation (nouvel envoi de la demande de confirmation, avec la limite et la trace de
  confirmation.resend_request) ;
- le lien est celui que donne core.services.tokens.email_token : le lien actif est repris, aucun nouveau type de
  jeton n'est créé et les liens déjà envoyés restent valables (une personne qui connaît l'adresse ne peut pas
  couper le lien de la famille). Si un agent a révoqué tous les liens d'un rendez-vous, rien ne part pour lui ;
- limites : par adresse IP et par adresse e-mail (IP_LIMIT, ADDRESS_LIMIT), en plus de l'anti-robot et du champ
  piège ; et au plus un renvoi par rendez-vous et par RESEND_COOLDOWN (une liste d'adresses ne permet pas
  d'inonder les boîtes des familles). Les compteurs et la file ne gardent qu'une empreinte HMAC de l'adresse
  (address_key), jamais l'adresse ; une demande est supprimée dès qu'elle est traitée.
"""

import datetime as dt
import hashlib
import hmac
import logging

from django.conf import settings
from django.db import transaction

from core import security, timeutils
from core.models import Booking, BookingEvent, LinkResendRequest, OutboundEmail
from core.services import blocklist, confirmation, tokens
from core.services.booking_common import Actor, BookingError, lock_booking, queue_family_email, record_event

logger = logging.getLogger("resco.personal")

RESEND_KIND = "family_link_resent"
# Statuts concernés : un rendez-vous confirmé, ou une réservation qui attend encore la confirmation de la famille.
RESEND_STATUSES = (Booking.Status.CONFIRMED, *Booking.AWAITING_STATUSES)
# Au plus ce nombre de rendez-vous par adresse et par demande (le plafond de rendez-vous à venir par adresse, quand
# l'administrateur en fixe un, est bien plus bas).
MAX_BOOKINGS = 20
# Demandes traitées par passage de la tâche planifiée (les suivantes attendent la minute d'après).
BATCH_SIZE = 500
# Une demande plus ancienne (tâche planifiée arrêtée un moment) est supprimée sans être traitée : la famille ne
# reçoit pas, des heures plus tard, un e-mail qu'elle n'attend plus, et la file ne garde rien au-delà.
REQUEST_MAX_AGE = dt.timedelta(hours=1)

# Demandes acceptées par adresse e-mail (comptées que l'adresse soit connue ou non) : de quoi se reprendre après une
# faute de frappe, pas de quoi remplir la boîte d'une famille.
ADDRESS_LIMIT = 3
ADDRESS_WINDOW = 24 * 60 * 60
# Demandes par adresse IP : une école ou un opérateur mobile met plusieurs familles derrière une même adresse.
IP_LIMIT = 10
IP_WINDOW = 60 * 60
# Au plus un renvoi du lien par rendez-vous sur cette durée, quelle que soit l'adresse IP de la demande.
RESEND_COOLDOWN = dt.timedelta(hours=24)

ACTOR_LABEL = "Famille (demande en ligne « Recevoir de nouveau mes liens »)"


def normalized(email):
    """Forme enregistrée de l'adresse (celle des rendez-vous), voir blocklist.normalize_email."""
    return blocklist.normalize_email(email or "")


def address_key(email):
    """Empreinte de l'adresse (forme enregistrée), pour les compteurs et la file : l'adresse n'est jamais écrite."""
    secret = hashlib.sha256(("resco-renvoi-liens:" + settings.SECRET_KEY).encode("utf-8")).digest()
    return hmac.new(secret, normalized(email).encode("utf-8"), hashlib.sha256).hexdigest()


def ip_allowed(request):
    """Vrai tant que cette adresse IP n'a pas dépassé IP_LIMIT demandes sur la fenêtre."""
    return security.allow(f"personal-links-ip:{request.client_ip}", IP_LIMIT, IP_WINDOW)


def request_links(email):
    """Page « Recevoir de nouveau mes liens » : compte la demande et l'enregistre si la limite par adresse le permet.

    Même travail pour une adresse connue ou inconnue (aucune lecture des rendez-vous ici). Renvoie False si la limite
    par adresse est atteinte (la vue répond pourtant la même chose).
    """
    key = address_key(email)
    if not security.allow(f"personal-links-addr:{key[:40]}", ADDRESS_LIMIT, ADDRESS_WINDOW):
        return False
    LinkResendRequest.objects.create(address_key=key)
    return True


def _eligible(booking, key, now):
    return (
        booking.anonymized_at is None
        and booking.status in RESEND_STATUSES
        and booking.starts_at > now
        and hmac.compare_digest(address_key(booking.email), key)
    )


def _recently_resent(booking, now):
    """Vrai si un renvoi du lien de ce rendez-vous, à son adresse actuelle, attend ou est parti depuis moins de
    RESEND_COOLDOWN. Un message annulé, en échec ou adressé à une ancienne adresse (corrigée depuis) ne compte pas."""
    return OutboundEmail.objects.filter(
        booking=booking,
        kind=RESEND_KIND,
        to_address__iexact=booking.email,
        status__in=(OutboundEmail.Status.PENDING, OutboundEmail.Status.SENT),
        created_at__gte=now - RESEND_COOLDOWN,
    ).exists()


def _resend_one(booking_id, key, now):
    """Renvoie le lien d'un rendez-vous, sous son verrou. Renvoie True si un e-mail a été mis en file."""
    with transaction.atomic():
        booking = lock_booking(booking_id)
        if not _eligible(booking, key, now) or tokens.links_revoked(booking):
            return False
        if booking.status in Booking.AWAITING_STATUSES:
            # Réservation pas encore confirmée : seulement la demande de confirmation (qui contient le lien), avec
            # la limite de nouveaux envois et la trace de la page « Vérifiez votre boîte e-mail ». Dans la même
            # transaction, sous le même verrou : l'adresse vérifiée ci-dessus ne peut pas changer entre-temps.
            return confirmation.resend_request(booking_id=booking_id, now=now)
        if _recently_resent(booking, now):
            return False
        # Clé propre à chaque renvoi (numéro du renvoi dans l'historique) : deux renvois dans la même seconde, par
        # exemple avant et après une correction d'adresse, ne se confondent pas.
        number = BookingEvent.objects.filter(booking=booking, action=BookingEvent.Action.LINK_RESENT).count() + 1
        queue_family_email(RESEND_KIND, booking, f"demande{number}")
        record_event(booking, Actor.system(ACTOR_LABEL), BookingEvent.Action.LINK_RESENT)
        return True


def process_requests(now=None):
    """Tâche planifiée : traite les demandes en attente. Renvoie le nombre d'e-mails mis en file.

    Les demandes lues sont supprimées AVANT d'être traitées : une panne au milieu ne fait pas renvoyer deux fois les
    mêmes liens (la famille peut redemander). Une erreur sur un rendez-vous n'arrête pas les autres. Les demandes de
    plus de REQUEST_MAX_AGE sont supprimées sans être traitées. Une seule requête quand la file est vide.
    """
    now = now or timeutils.now()
    with transaction.atomic():
        pending = list(LinkResendRequest.objects.select_for_update(skip_locked=True).order_by("pk")[:BATCH_SIZE])
        if not pending:
            return 0
        LinkResendRequest.objects.filter(pk__in=[item.pk for item in pending]).delete()
    wanted = {item.address_key for item in pending if item.created_at >= now - REQUEST_MAX_AGE}
    if not wanted:
        return 0
    matches = {}
    upcoming = (
        Booking.objects.filter(status__in=RESEND_STATUSES, starts_at__gt=now, anonymized_at__isnull=True)
        .order_by("starts_at")
        .values_list("pk", "email")
    )
    for booking_id, email in upcoming.iterator():
        key = address_key(email)
        if key in wanted and len(matches.setdefault(key, [])) < MAX_BOOKINGS:
            matches[key].append(booking_id)
    queued = 0
    for key, booking_ids in matches.items():
        for booking_id in booking_ids:
            try:
                queued += _resend_one(booking_id, key, now)
            except BookingError:
                continue  # rendez-vous supprimé entre-temps : on passe au suivant
            except Exception as exc:
                # Une erreur sur un rendez-vous (annulée par sa transaction) ne fait pas perdre les autres demandes.
                # Seuls le type d'erreur et le numéro du rendez-vous sont notés, jamais l'adresse.
                logger.error("Renvoi du lien du rendez-vous %s en échec : %s.", booking_id, type(exc).__name__)
    return queued
