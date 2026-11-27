"""Confirmation par e-mail des réservations en ligne (limite n° 21 de docs/securite/mesures.md).

Pourquoi ?
----------
L'anti-robot ralentit les robots sans les arrêter : un robot peut remplir des créneaux avec des adresses
inventées. Quand l'administrateur l'exige (SiteSettings.require_email_confirmation, désactivé par défaut),
une réservation en ligne reste « en attente de confirmation » tant que la famille n'a pas cliqué sur le lien
reçu par e-mail. Sans confirmation dans le délai (SiteSettings.confirmation_minutes), elle est annulée et le
créneau est de nouveau proposé.

Règles
------
- Le créneau est bloqué DÈS la réservation (exigence inchangée) : le statut « pending » n'est pas « cancelled »,
  donc la contrainte d'exclusion booking_no_overlap et le calcul des disponibilités le comptent comme pris.
- Tant qu'elle n'est pas confirmée : aucune notification au professeur, aucun rappel, rien dans le récapitulatif
  quotidien ; l'agenda des agents l'affiche « En attente de confirmation ».
- Les rendez-vous saisis par un agent ne sont jamais soumis à la confirmation.
- Un seul lien pour tout : l'e-mail de demande contient le LIEN PERSONNEL habituel (core/services/tokens.py). Il
  ouvre une page qui propose « Confirmer ma réservation » (un formulaire POST : un antivirus de messagerie qui
  ouvre le lien ne confirme rien). Une fois la réservation confirmée, le même lien sert à consulter, déplacer ou
  annuler. On réutilise ainsi toutes les protections du lien personnel (jeton de 256 bits dérivé par HMAC,
  seule l'empreinte en base, jeton retiré de l'adresse et masqué dans les journaux, limitation de débit,
  révocation par un agent) au lieu d'en construire une seconde, et la famille n'a qu'un e-mail à garder.
  La confirmation elle-même est à usage unique (elle ne change l'état qu'une fois) et limitée dans le temps
  (`confirm_by`).
- L'e-mail de demande ne reprend AUCUN texte saisi dans le formulaire (nom, prénom, instrument, classe) : avec une
  adresse inventée ou celle d'un tiers, le service ne doit pas servir à envoyer un texte choisi par un robot.
- Ordre des verrous : on ne verrouille ici que la ligne du rendez-vous et l'on ne prend AUCUN verrou de professeur
  ensuite ; l'ordre « professeur(s) puis rendez-vous » des autres opérations (déplacement, annulation en masse,
  fermeture) est donc respecté et aucun interblocage n'est possible. Confirmation et expiration s'excluent par le
  verrou de la ligne et revérifient le statut et l'échéance une fois le verrou obtenu.
"""

import datetime as dt
import logging

from django.db import models, transaction
from django.db.models.functions import Least

from core import security, timeutils
from core.models import Booking, BookingEvent, OutboundEmail
from core.services import availability, mail, priority, tokens
from core.services.booking_common import Actor, lock_booking, queue_family_email, record_event

logger = logging.getLogger("resco.notifications")

REQUEST_KIND = "family_confirm_request"
EXPIRED_REASON = "Réservation non confirmée dans le délai"
# Nombre maximal de nouveaux envois de la demande de confirmation par réservation (en plus du premier).
MAX_RESENDS = 3
# Réservations traitées par transaction lors de l'expiration (les verrous ne sont jamais gardés longtemps).
EXPIRE_BATCH_SIZE = 100
# Délai donné aux réservations en attente après une restauration de sauvegarde (voir extend_after_restore).
RESTORE_GRACE_HOURS = 24

# Résultat d'une tentative de confirmation (voir confirm).
CONFIRMED = "confirmed"  # confirmée à l'instant
ALREADY_CONFIRMED = "already"  # déjà confirmée et toujours active (double clic, deuxième onglet)
EXPIRED = "expired"  # délai dépassé : le créneau est libéré
CANCELLED = "cancelled"  # annulée (par le conservatoire ou par la famille), avant OU après sa confirmation
NOT_APPLICABLE = "not_applicable"  # réservation qui n'a jamais demandé de confirmation


def required_for(actor, settings):
    """Vrai si une NOUVELLE réservation de cet auteur doit être confirmée par e-mail."""
    return actor.type == BookingEvent.ActorType.FAMILY and settings.require_email_confirmation


def deadline_for(now, starts_at, settings):
    """Échéance de confirmation : maintenant + le délai réglé, sans jamais dépasser le début du rendez-vous."""
    return min(now + dt.timedelta(minutes=settings.confirmation_minutes), starts_at)


# Délai minimal laissé à la nouvelle adresse quand la famille corrige la sienne (voir deadline_after_correction).
CORRECTION_GRACE_MINUTES = 30


def deadline_after_correction(booking, now, settings):
    """Échéance d'une réservation en attente dont la FAMILLE vient de corriger l'adresse (page « merci »).

    L'échéance d'origine est gardée : redonner le délai entier à chaque correction laissait un créneau bloqué sans
    confirmation jusqu'à trois fois le délai réglé (relecture du correctif ux-familles#2). Si elle est trop proche
    pour que le nouvel e-mail arrive et soit lu, la nouvelle adresse a droit à un délai court (CORRECTION_GRACE_MINUTES,
    ou le délai réglé s'il est plus court), jamais au-delà du début du rendez-vous. Une correction faite par un agent
    garde la règle habituelle (deadline_for : délai entier).
    """
    if booking.confirm_by is None:
        return deadline_for(now, booking.starts_at, settings)
    grace = min(settings.confirmation_minutes, CORRECTION_GRACE_MINUTES)
    floor = min(now + dt.timedelta(minutes=grace), booking.starts_at)
    return max(booking.confirm_by, floor)


def queue_request(booking, key_suffix):
    """Met en file l'e-mail de demande de confirmation (lien personnel, échéance, rien de ce qu'a saisi la famille).

    Rien n'est mis en file (None) si un agent a révoqué tous les liens de la réservation sans en envoyer de nouveau :
    la demande ne servirait à rien sans lien, et la révocation reste durable (tokens.email_token). L'agent peut
    envoyer un nouveau lien depuis la fiche du rendez-vous.
    """
    token = tokens.email_token(booking)
    if token is None:
        return None
    deadline = booking.confirm_by
    claim = {}
    if booking.status == Booking.Status.CLAIM:
        # Demande prioritaire : ce que donnerait sa confirmation au moment où l'e-mail est préparé (nouvel envoi,
        # adresse corrigée), comme sur les pages de la famille (availability.claim_prospect).
        prospect = availability.claim_prospect(booking, timeutils.now())
        label = priority.deadline_text(prospect.until) if prospect.until is not None else ""
        claim = {
            "claim_lost": prospect.lost,
            "claim_until": "" if prospect.lost else label,
            "claim_closed": label if prospect.lost else "",
        }
    context = mail.booking_context(
        booking,
        link=tokens.link_url(token),
        deadline_day=timeutils.format_day(timeutils.to_local(deadline).date()),
        deadline_time=timeutils.format_time(deadline),
        # Après une échéance qui tombe au début du rendez-vous (deadline_for), le créneau n'est plus proposé à personne.
        deadline_before_start=deadline < booking.starts_at,
        **claim,
    )
    key = f"{REQUEST_KIND}:{booking.pk}:{key_suffix}"
    email = mail.enqueue(REQUEST_KIND, booking.email, context, key, booking=booking)
    mail.supersede(email)  # une demande plus ancienne (en échec, par exemple) donnerait un horaire ou un lien périmé
    return email


def cancel_queued_requests(booking):
    """Retire les demandes de confirmation de ce rendez-vous qui ne sont pas encore parties (texte effacé)."""
    return mail.cancel(
        OutboundEmail.objects.filter(booking=booking, kind=REQUEST_KIND, status=OutboundEmail.Status.PENDING),
        "Demande de confirmation devenue inutile",
    )


def is_overdue(booking, now):
    """Vrai si l'échéance de confirmation est atteinte (à cet instant, la confirmation n'est plus acceptée)."""
    return booking.confirm_by is not None and now >= booking.confirm_by


def outcome_of(booking):
    """État, vu de la famille, d'une réservation soumise à la confirmation (sans rien modifier).

    L'annulation est testée AVANT la confirmation : une réservation confirmée puis annulée n'est pas « déjà
    confirmée » (la famille qui renvoie le formulaire resté ouvert dans un autre onglet lirait sinon « Votre
    réservation est déjà confirmée » au-dessus d'une page qui annonce l'annulation).
    """
    if booking.confirm_by is None:
        return NOT_APPLICABLE
    if booking.status == Booking.Status.CANCELLED:
        expired = BookingEvent.objects.filter(booking=booking, action=BookingEvent.Action.EXPIRED).exists()
        return EXPIRED if expired else CANCELLED
    if booking.confirmed_at is not None:
        return ALREADY_CONFIRMED
    return Booking.Status.PENDING


def _expire_locked(booking, now):
    """Annule une réservation en attente DÉJÀ verrouillée dont l'échéance est passée. Personne n'est prévenu.

    Demande prioritaire (CLAIM) : l'historique le garde (priority.CLAIM_KEY), pour que la page de la famille ne dise
    pas que « son créneau a été libéré » (il est resté réservé par l'autre élève).
    """
    changes = {"échéance": booking.confirm_by.isoformat()}
    if booking.status == Booking.Status.CLAIM:
        changes[priority.CLAIM_KEY] = True
    booking.status = Booking.Status.CANCELLED
    booking.cancelled_at = now
    booking.cancellation_reason = EXPIRED_REASON
    booking.version += 1
    booking.save(update_fields=["status", "cancelled_at", "cancellation_reason", "version", "updated_at"])
    record_event(booking, Actor.system("Confirmation non reçue"), BookingEvent.Action.EXPIRED, changes)
    cancel_queued_requests(booking)


# Nom public : core/services/booking.py s'en sert pour une demande prioritaire dont l'échéance est passée.
expire_locked = _expire_locked


def confirm(*, booking_id, now=None):
    """La famille confirme sa réservation (bouton de la page du lien personnel). Renvoie (booking, résultat).

    - Réservation en attente et dans les temps : elle devient confirmée ; la famille reçoit l'e-mail de confirmation
      habituel (avec le même lien personnel) et le professeur est prévenu comme pour une réservation ordinaire.
    - Échéance atteinte mais minuteur pas encore passé : on annule tout de suite (même résultat que l'expiration).
    - Déjà confirmée (double clic) : rien ne change, résultat ALREADY_CONFIRMED ; confirmée puis annulée : CANCELLED
      (aucun message de réussite, la page du rendez-vous explique l'annulation).
    Une demande prioritaire (statut CLAIM) n'est jamais confirmée ici : elle passe par booking.confirm_claim, qui
    prend d'abord le verrou du professeur (core.services.booking.confirm_reservation choisit).
    """
    now = now or timeutils.now()
    with transaction.atomic():
        booking = lock_booking(booking_id)
        if booking.status != Booking.Status.PENDING:
            return booking, outcome_of(booking)
        if booking.anonymized_at is not None:
            return booking, CANCELLED
        if is_overdue(booking, now):
            _expire_locked(booking, now)
            return booking, EXPIRED
        booking.status = Booking.Status.CONFIRMED
        booking.confirmed_at = now
        booking.version += 1
        booking.save(update_fields=["status", "confirmed_at", "version", "updated_at"])
        record_event(booking, Actor.family(), BookingEvent.Action.CONFIRMED)
        cancel_queued_requests(booking)
        queue_family_email("family_confirmation", booking, "confirmed")
        mail.notify_teacher(booking, "created")
        return booking, CONFIRMED


def expire_if_overdue(*, booking_id, now=None):
    """Annule tout de suite UNE réservation en attente dont l'échéance est passée (sans attendre le minuteur).

    Utilisée quand la famille ouvre son lien après l'échéance : le créneau est libéré avant qu'on lui propose de
    le réserver de nouveau. Ne fait rien si la réservation n'est plus en attente ou si l'échéance n'est pas passée.
    """
    now = now or timeutils.now()
    with transaction.atomic():
        booking = lock_booking(booking_id)
        if booking.status in Booking.AWAITING_STATUSES and is_overdue(booking, now):
            _expire_locked(booking, now)
        return booking


def resend_request(*, booking_id, now=None):
    """Nouvel envoi de la demande de confirmation (page « Vérifiez votre boîte e-mail »).

    Renvoie True si un e-mail a été mis en file. Refusé (False) si la réservation n'est plus en attente, si
    l'échéance est passée ou après MAX_RESENDS nouveaux envois (compte durable, dans l'historique). Les limites
    de débit par adresse IP sont appliquées par la vue.
    """
    now = now or timeutils.now()
    with transaction.atomic():
        booking = lock_booking(booking_id)
        if booking.status not in Booking.AWAITING_STATUSES or is_overdue(booking, now) or booking.anonymized_at:
            return False
        if tokens.links_revoked(booking):
            # Lien révoqué par un agent : la page ne le recrée pas (seul un agent envoie un nouveau lien).
            return False
        sent = BookingEvent.objects.filter(booking=booking, action=BookingEvent.Action.CONFIRMATION_SENT).count()
        if sent >= MAX_RESENDS:
            return False
        record_event(booking, Actor.system("Demande de la famille (page de réservation)"),
                     BookingEvent.Action.CONFIRMATION_SENT)
        # Le message précédent n'est peut-être pas encore parti (panne de messagerie) : un seul exemplaire suffit.
        cancel_queued_requests(booking)
        queue_request(booking, f"resend{sent + 1}")
        return True


def resends_left(booking):
    """Nouveaux envois encore possibles pour cette réservation."""
    sent = BookingEvent.objects.filter(booking=booking, action=BookingEvent.Action.CONFIRMATION_SENT).count()
    return max(0, MAX_RESENDS - sent)


def expire_overdue(*, now=None, dry_run=False):
    """Tâche planifiée (run_scheduled, chaque minute) : annule les réservations en attente dont l'échéance est passée.

    Par lots, chacun dans sa transaction. SKIP LOCKED : une réservation verrouillée à cet instant (confirmation en
    cours, déplacement par un agent…) est laissée pour le passage suivant au lieu de bloquer la tâche ; une fois le
    verrou obtenu, PostgreSQL revérifie le statut et l'échéance (une réservation confirmée entre-temps n'est pas
    touchée). Renvoie le nombre de réservations annulées. En mode essai (`dry_run`), compte sans rien modifier.
    """
    now = now or timeutils.now()
    # Demandes prioritaires à confirmer comprises : sans confirmation à temps, elles expirent de la même façon.
    overdue = Booking.objects.filter(status__in=Booking.AWAITING_STATUSES, confirm_by__lte=now)
    if dry_run:
        return overdue.count()
    expired = 0
    while True:
        with transaction.atomic():
            batch = list(
                overdue.select_for_update(skip_locked=True, of=("self",)).order_by("confirm_by", "pk")[
                    :EXPIRE_BATCH_SIZE
                ]
            )
            for booking in batch:
                _expire_locked(booking, now)
        expired += len(batch)
        if len(batch) < EXPIRE_BATCH_SIZE:
            break
    if expired:
        # Une seule ligne par passage : le journal de sécurité ne se remplit pas si un robot multiplie les réservations.
        logger.info("expire_unconfirmed : %s réservation(s) non confirmée(s) annulée(s)", expired)
        security.log_event("booking_confirmation_expired", count=expired)
    return expired


def extend_after_restore(*, now=None):
    """Après une restauration de sauvegarde : nouvelle échéance pour TOUTES les réservations en attente.

    Lancée par scripts/restore.sh (commande extend_unconfirmed) AVANT le redémarrage des minuteurs. Une réservation
    confirmée par la famille APRÈS la sauvegarde est de nouveau « en attente » dans la base restaurée, avec une
    échéance souvent passée : le premier passage de run_scheduled l'annulerait sans prévenir personne, alors que la
    famille et le professeur ont reçu la confirmation, et le créneau pourrait être repris par une autre famille.
    Chacune reçoit donc RESTORE_GRACE_HOURS heures, jamais au-delà du début du rendez-vous (comme deadline_for) ;
    les agents la vérifient ensuite avec la famille (filtre « En attente de confirmation »). Renvoie leur nombre.
    """
    now = now or timeutils.now()
    deadline = models.Value(now + dt.timedelta(hours=RESTORE_GRACE_HOURS), output_field=models.DateTimeField())
    count = Booking.objects.filter(status__in=Booking.AWAITING_STATUSES).update(
        confirm_by=Least(deadline, "starts_at")
    )
    if count:
        logger.info("extend_unconfirmed : %s réservation(s) en attente avec une nouvelle échéance", count)
        security.log_event("booking_confirmation_extended", count=count)
    return count
