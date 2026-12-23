"""Plafonds horaires des annulations de plusieurs rendez-vous, communs à « Annulation en masse » (staff/bulk.py)
et à la fermeture de l'établissement qui annule les rendez-vous (administration/views_school_closure.py).

Chaque opération laisse une ligne BulkCancellation : c'est elle qui est comptée. Les plafonds s'ajoutent à la limite du
nombre d'opérations de chaque page.
"""

import datetime as dt

from core.models import BulkCancellation

# Par agent et par heure glissante : un compte détourné ne peut ni vider tous les agendas, ni faire envoyer des milliers
# d'e-mails aux familles.
HOURLY_CANCELLATIONS = 1000
HOURLY_FAMILY_EMAILS = 300


def hourly_usage(user, now):
    """(rendez-vous annulés, e-mails aux familles) par les annulations en masse de l'agent depuis une heure."""
    cancelled = notified = 0
    since = now - dt.timedelta(hours=1)
    for ids, notify in BulkCancellation.objects.filter(created_by=user, created_at__gte=since).values_list(
        "cancelled_ids", "notify_family"
    ):
        count = len(ids) if isinstance(ids, list) else 0
        cancelled += count
        notified += count if notify else 0
    return cancelled, notified


def refusal(user, count, notify, now):
    """Explication à afficher si annuler `count` rendez-vous de plus dépasse les plafonds de l'agent ; sinon None."""
    cancelled, notified = hourly_usage(user, now)
    if notify and notified + count > HOURLY_FAMILY_EMAILS:
        return (
            f"Par sécurité, les annulations en masse ne peuvent prévenir que {HOURLY_FAMILY_EMAILS} familles par "
            f"heure (déjà {notified} cette heure-ci). Annulez sans prévenir, réduisez la sélection ou réessayez "
            "plus tard."
        )
    if cancelled + count > HOURLY_CANCELLATIONS:
        return (
            f"Par sécurité, au plus {HOURLY_CANCELLATIONS} rendez-vous peuvent être annulés en masse par heure "
            f"(déjà {cancelled} cette heure-ci). Réduisez la sélection ou réessayez plus tard."
        )
    return None
