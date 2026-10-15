"""Périodes prédéfinies (30 derniers jours, mois en cours, année civile, année scolaire).

Une période prédéfinie est enregistrée par son NOM dans un rapport enregistré (et non par des dates) :
rouvert le mois suivant, le rapport « Année scolaire en cours » porte alors sur la bonne année.
"""

import datetime as dt

DEFAULT_DAYS = 30

PRESETS = [
    ("last_30_days", "30 derniers jours"),
    ("current_month", "Mois en cours"),
    ("current_year", "Année civile en cours"),
    ("school_year", "Année scolaire en cours"),
]
PRESET_KEYS = [key for key, _ in PRESETS]


def last_day_of_month(day):
    return (day.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)


def default_range(today):
    """Les 30 derniers jours, aujourd'hui compris."""
    return today - dt.timedelta(days=DEFAULT_DAYS - 1), today


def preset_range(key, today):
    """(premier jour, dernier jour) de la période prédéfinie `key`, calculée à la date `today` (Paris)."""
    if key == "last_30_days":
        return default_range(today)
    if key == "current_month":
        return today.replace(day=1), last_day_of_month(today)
    if key == "current_year":
        return dt.date(today.year, 1, 1), dt.date(today.year, 12, 31)
    if key == "school_year":
        # Année scolaire : du 1er septembre au 31 août.
        start_year = today.year if today.month >= 9 else today.year - 1
        return dt.date(start_year, 9, 1), dt.date(start_year + 1, 8, 31)
    raise KeyError(key)
