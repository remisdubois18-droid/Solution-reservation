"""Outils de dates : tout l'affichage et le calcul des créneaux se fait en heure de Paris."""

import datetime as dt
from zoneinfo import ZoneInfo

from django.utils import timezone

PARIS = ZoneInfo("Europe/Paris")

WEEKDAY_NAMES = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]
MONTH_NAMES = [
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
]


def now():
    return timezone.now()


def to_local(value):
    return value.astimezone(PARIS)


def local_today(at=None):
    return to_local(at or now()).date()


def aware(day, time):
    """Date + heure locales (Paris) → datetime avec fuseau."""
    return dt.datetime.combine(day, time, tzinfo=PARIS)


def day_bounds(day):
    """Début et fin (exclue) d'une journée locale, en datetimes avec fuseau."""
    start = aware(day, dt.time(0, 0))
    end = aware(day + dt.timedelta(days=1), dt.time(0, 0))
    return start, end


def monday_of(day):
    return day - dt.timedelta(days=day.weekday())


def parse_iso_date(value, default=None):
    """Lit une date AAAA-MM-JJ venant d'une URL ; renvoie default si invalide."""
    if not value:
        return default
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return default


def parse_iso_datetime(value):
    """Lit un horodatage ISO 8601 avec fuseau ; renvoie None si invalide ou sans fuseau."""
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def format_day(day, with_year=True):
    """« jeudi 15 octobre 2026 »."""
    text = f"{WEEKDAY_NAMES[day.weekday()].lower()} {day.day} {MONTH_NAMES[day.month - 1]}"
    return f"{text} {day.year}" if with_year else text


def format_time(value):
    return to_local(value).strftime("%H:%M")


def minutes_of_day(value):
    local = to_local(value)
    return local.hour * 60 + local.minute
