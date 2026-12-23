"""Sélection des rendez-vous visés par un effacement ou un extrait des données d'une famille (EF-25, EF-26).

Déplacée de notifications.services dans core (audit du 21/12/2026, COD-03) : core.services.family_requests en avait
besoin, et core ne dépend d'aucun autre module. `notifications.services.erasure_queryset` reste le même objet (les
appels existants ne changent pas).
"""

from core.models import Booking
from core.services import blocklist


def erasure_queryset(*, reference=None, email=None):
    """Rendez-vous visés par un effacement : par référence (un seul) ou par adresse e-mail (toute la famille).

    Seule définition de la sélection : la commande, la page d'aperçu de l'administration et l'exécution
    l'utilisent toutes (aucune duplication). Les rendez-vous déjà anonymisés ne sont jamais sélectionnés.
    """
    queryset = Booking.objects.filter(anonymized_at__isnull=True)
    if reference:
        return queryset.filter(reference=reference.strip().upper())
    # Forme ENREGISTRÉE de l'adresse (minuscules, Unicode normalisé, domaine accentué en ASCII), comme à la réservation
    # et à la correction par un agent ; la simple mise en minuscules reste acceptée pour une adresse enregistrée
    # autrement par une ancienne version (audit rgpd-donnees#7 : « jean@café.fr » n'était pas trouvé).
    lowered = (email or "").strip().lower()
    return queryset.filter(email__in={blocklist.normalize_email(email), lowered})
