"""Durées de conservation fixées hors de l'application (sauvegardes, journal du serveur), en texte pour les familles.

La page « Confidentialité » et l'extrait remis à une famille annoncent ces durées : elles doivent suivre les réglages
de l'installation (fichier /etc/resco/resco.env, lu aussi par les scripts d'exploitation), pas un nombre écrit en dur.
Valeur absente ou illisible : la durée par défaut de l'installation (35 jours pour les sauvegardes, 6 mois pour le
journal du serveur).
"""

import re

from django.conf import settings

DEFAULT_BACKUP_DAYS = 35
DEFAULT_SERVER_LOG = "6month"
# Unités de durée de systemd (MaxRetentionSec) que l'installation accepte, et leur nom en français (singulier, pluriel).
_UNITS = {
    "d": ("jour", "jours"),
    "day": ("jour", "jours"),
    "days": ("jour", "jours"),
    "w": ("semaine", "semaines"),
    "week": ("semaine", "semaines"),
    "weeks": ("semaine", "semaines"),
    "month": ("mois", "mois"),
    "months": ("mois", "mois"),
    "y": ("an", "ans"),
    "year": ("an", "ans"),
    "years": ("an", "ans"),
}


def _days(value):
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def backup_days():
    """Âge maximal (jours) d'une sauvegarde gardée sur le serveur : la plus longue des deux bornes de backup.sh."""
    daily = _days(settings.RESCO_BACKUP_MAX_AGE_DAYS) or _days(settings.RESCO_BACKUP_KEEP_DAILY) or DEFAULT_BACKUP_DAYS
    other = _days(settings.RESCO_BACKUP_MAX_AGE_OTHER_DAYS) or DEFAULT_BACKUP_DAYS
    return max(daily, other)


def server_log_retention():
    """Durée du journal du serveur en français (« 6 mois », « 180 jours »), ou "" si le réglage est illisible."""
    text = (settings.RESCO_JOURNALD_MAX_RETENTION or DEFAULT_SERVER_LOG).strip().lower()
    match = re.fullmatch(r"(\d+)\s*([a-z]+)", text)
    if not match or match.group(2) not in _UNITS or int(match.group(1)) <= 0:
        return ""
    number = int(match.group(1))
    singular, plural = _UNITS[match.group(2)]
    return f"{number} {singular if number == 1 else plural}"
