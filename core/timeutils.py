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


def clock_change(day, time):
    """Heure de Paris prise dans un changement d'heure, ce jour-là.

    - « missing » : elle n'existe pas (passage à l'heure d'été : les horloges sautent de 02:00 à 03:00) ; aware()
      la place une heure plus tard, à l'insu de l'utilisateur ;
    - « repeated » : elle existe deux fois (passage à l'heure d'hiver : de 02:00 à 02:59, deux fois) ; aware() prend
      la première, sans que l'utilisateur sache laquelle il voulait ;
    - "" : heure ordinaire.
    """
    moment = aware(day, time)
    back = to_local(moment.astimezone(dt.timezone.utc))
    if back.replace(tzinfo=None) != dt.datetime.combine(day, time):
        return "missing"
    if moment.replace(fold=1).utcoffset() != moment.utcoffset():
        return "repeated"
    return ""


def clock_change_hours(day, kind):
    """Plage des heures de Paris « missing » ou « repeated » de ce jour (voir clock_change) : (première heure touchée,
    première heure qui ne l'est plus), par exemple (02:00, 03:00) ; None si ce jour n'a pas de changement d'heure.

    Calculée minute par minute (seulement quand une saisie tombe dans un changement d'heure) : rien n'est supposé sur
    l'heure du changement.
    """
    minutes = [
        minute for minute in range(24 * 60) if clock_change(day, dt.time(minute // 60, minute % 60)) == kind
    ]
    if not minutes:
        return None
    first, after = minutes[0], minutes[-1] + 1
    return dt.time(first // 60, first % 60), dt.time(after // 60 % 24, after % 60)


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


# Dates acceptées dans un horodatage lu (adresse, formulaire) : bien au-delà de tout ce que l'application manipule, et
# loin des limites du calendrier de Python, où « jour + 1 » ou la conversion de fuseau lèveraient OverflowError.
EARLIEST_DATE = dt.date(1900, 1, 1)
LATEST_DATE = dt.date(2999, 12, 31)


def parse_iso_datetime(value):
    """Lit un horodatage ISO 8601 avec fuseau ; renvoie None si invalide, sans fuseau, ou hors des dates acceptées.

    Une adresse modifiée à la main peut porter « 9999-12-31T23:59:59-14:00 » : l'instant existe, mais sa conversion
    tombe en l'an 10000, et « 9999-12-31T22:00:00+00:00 » ferait déborder le calcul de sa journée (erreur 500 plus
    loin). Ils sont refusés ici, comme une valeur illisible.
    """
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    try:
        parsed.astimezone(dt.timezone.utc)
        local_day = to_local(parsed).date()
    except OverflowError:
        return None
    if not EARLIEST_DATE <= local_day <= LATEST_DATE:
        return None
    return parsed


def format_day(day, with_year=True):
    """« jeudi 15 octobre 2026 »."""
    text = f"{WEEKDAY_NAMES[day.weekday()].lower()} {day.day} {MONTH_NAMES[day.month - 1]}"
    return f"{text} {day.year}" if with_year else text


def format_time(value):
    return to_local(value).strftime("%H:%M")
