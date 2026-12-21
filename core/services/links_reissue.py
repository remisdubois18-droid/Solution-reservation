"""Réémission de tous les liens personnels des familles, après une fuite des clés (audit AUT-04).

Pourquoi : le lien d'une famille est vérifié par l'empreinte SHA-256 de son jeton, gardée en base
(core/services/tokens.py, resolve). Changer RESCO_LINK_KEY ne change pas ces empreintes : les liens déjà calculés
(par quelqu'un qui a obtenu la base ET l'ancienne clé, ou lus dans les e-mails) restent valables tant qu'ils ne sont
pas révoqués. Seule la révocation les coupe. Cette réémission est donc l'étape qui suit le changement de clé.

Ce que fait reissue :
- rendez-vous à venir (confirmés, en attente de confirmation, demandes prioritaires à confirmer) qui ont un lien
  actif : le lien est révoqué et un nouveau est créé (tokens.issue_link), puis envoyé à la famille : e-mail « nouveau
  lien » pour un rendez-vous confirmé, nouvelle demande de confirmation pour une réservation en attente. C'est
  exactement le bouton « Révoquer le lien » de la fiche, case « envoyer un nouveau lien » cochée
  (core.services.booking.revoke_link), avec l'auteur « Système » dans l'historique ;
- rendez-vous dont un agent a révoqué tous les liens : rien (la révocation est un choix de l'agent, elle reste) ;
- autres rendez-vous (passés, annulés…) qui ont encore un lien actif : seulement si revoke_others est demandé, leurs
  liens sont révoqués SANS nouvel envoi (la famille qui rouvre un ancien e-mail lit « lien invalide »).
En mode essai (dry_run), rien n'est modifié ni envoyé : seuls les comptes sont faits.
"""

import logging
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone

from core import security
from core.models import Booking, BookingEvent, PersonalLink

from . import booking as booking_service
from .booking_common import Actor, record_event

logger = logging.getLogger(__name__)

ACTOR_LABEL = "Système (réémission des liens après une fuite des clés)"
# Statuts dont la famille a encore l'usage de son lien pour un rendez-vous à venir.
REISSUED_STATUSES = (Booking.Status.CONFIRMED, *Booking.AWAITING_STATUSES)


@dataclass
class ReissueReport:
    dry_run: bool = False
    new_link_emails: int = 0  # rendez-vous confirmés : e-mail « nouveau lien »
    confirmation_requests: int = 0  # réservations en attente : nouvelle demande de confirmation
    without_email: int = 0  # lien réémis, mais aucune adresse : rien n'est envoyé (à transmettre autrement)
    revoked_by_staff: int = 0  # rendez-vous à venir dont un agent a révoqué tous les liens : laissés tels quels
    other_links_revoked: int = 0  # rendez-vous passés ou annulés : liens révoqués sans nouvel envoi
    others_with_active_link: int = 0  # rendez-vous passés ou annulés qui ont encore un lien actif
    failed: list = field(default_factory=list)  # références des rendez-vous en échec

    @property
    def reissued(self):
        return self.new_link_emails + self.confirmation_requests + self.without_email

    def counters(self):
        """Comptes écrits dans le journal de sécurité (aucune donnée de famille)."""
        return {
            "new_link_emails": self.new_link_emails,
            "confirmation_requests": self.confirmation_requests,
            "without_email": self.without_email,
            "revoked_by_staff": self.revoked_by_staff,
            "other_links_revoked": self.other_links_revoked,
            "failed": len(self.failed),
        }


def _active_link():
    return Exists(PersonalLink.objects.filter(booking=OuterRef("pk"), revoked_at__isnull=True))


def _any_link():
    return Exists(PersonalLink.objects.filter(booking=OuterRef("pk")))


def upcoming_with_active_link(now):
    """Rendez-vous à venir qui ont au moins un lien actif, les plus proches d'abord."""
    return (
        Booking.objects.filter(status__in=REISSUED_STATUSES, starts_at__gt=now, anonymized_at__isnull=True)
        .filter(_active_link())
        .order_by("starts_at", "pk")
    )


def upcoming_revoked_by_staff(now):
    """Rendez-vous à venir qui ont eu des liens, tous révoqués (choix d'un agent : tokens.links_revoked)."""
    return (
        Booking.objects.filter(status__in=REISSUED_STATUSES, starts_at__gt=now, anonymized_at__isnull=True)
        .filter(_any_link())
        .exclude(_active_link())
    )


def others_with_active_link(now):
    """Rendez-vous qui ne sont pas « à venir » (passés, annulés, effacés…) et qui ont encore un lien actif."""
    upcoming = upcoming_with_active_link(now).values("pk")
    return Booking.objects.filter(_active_link()).exclude(pk__in=upcoming).order_by("pk")


def reissue(*, dry_run=False, revoke_others=False, now=None):
    """Révoque et réémet les liens des rendez-vous à venir ; voir l'en-tête du module. Renvoie un ReissueReport."""
    now = now or timezone.now()
    report = ReissueReport(dry_run=dry_run)
    actor = Actor.system(ACTOR_LABEL)
    report.revoked_by_staff = upcoming_revoked_by_staff(now).count()
    report.others_with_active_link = others_with_active_link(now).count()

    for booking in upcoming_with_active_link(now).iterator():
        if not dry_run:
            try:
                booking = booking_service.revoke_link(booking_id=booking.pk, actor=actor, send_new=True)
            except Exception:  # un rendez-vous en échec n'arrête pas les autres ; il est signalé à la fin
                logger.exception("reissue_links : échec pour le rendez-vous %s", booking.pk)
                report.failed.append(booking.reference)
                continue
        if not booking.email:
            report.without_email += 1
        elif booking.status in Booking.AWAITING_STATUSES:
            report.confirmation_requests += 1
        else:
            report.new_link_emails += 1

    if revoke_others:
        if dry_run:
            report.other_links_revoked = report.others_with_active_link
        else:
            for booking in others_with_active_link(now).iterator():
                with transaction.atomic():
                    revoked = PersonalLink.objects.filter(booking=booking, revoked_at__isnull=True).update(
                        revoked_at=timezone.now()
                    )
                    if revoked and booking.anonymized_at is None:
                        record_event(booking, actor, BookingEvent.Action.LINK_REVOKED)
                if revoked:
                    report.other_links_revoked += 1

    if not dry_run:
        security.log_event("personal_links_reissued", **report.counters())
    return report
