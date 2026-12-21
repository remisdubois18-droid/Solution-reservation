"""Calculs de calendrier du parcours public : semaines, jours, créneaux proches.

Ce module ne contient aucune vue : il prépare des données simples (dates,
listes de créneaux) que les vues transmettent aux gabarits. Tout le calcul des
créneaux libres reste dans core.services.availability.
"""

import datetime as dt
import re

from core import timeutils
from core.services import availability

# Nombre maximal de créneaux proposés quand celui que la famille avait choisi vient d'être pris.
ALTERNATIVE_SLOTS = 8
# Nombre de jours examinés après le créneau perdu pour trouver ces solutions de repli.
ALTERNATIVE_SPAN_DAYS = 21
# La recherche de « la prochaine semaine avec des créneaux » se fait par blocs
# de 8 semaines, pour ne jamais calculer tout l'horizon d'un seul coup.
SEARCH_BLOCK_DAYS = 56


def parse_date(value):
    """Lit une date saisie par la famille : AAAA-MM-JJ (navigateur) ou JJ/MM/AAAA (saisie à la main).

    Renvoie None si le texte n'est pas une date valide.
    """
    text = (value or "").strip()
    if not text or len(text) > 10:
        return None
    try:
        if "/" in text:
            day, month, year = text.split("/")
            return dt.date(int(year), int(month), int(day))
        return dt.date.fromisoformat(text)
    except ValueError:
        return None


def parse_start(value, today, last_day):
    """Lit le paramètre « debut » (ISO 8601 avec fuseau) d'un lien de créneau.

    Renvoie None si la valeur est absente, mal formée ou absurde (année 0001
    ou 9999, par exemple, qui feraient échouer les calculs de dates).
    On accepte une marge d'un jour avant aujourd'hui pour pouvoir afficher
    « ce créneau n'est plus disponible » à qui ouvre un ancien lien.
    """
    if not value or len(value) > 40:
        return None
    # Un « + » non encodé dans une adresse devient une espace : « …T14:00:00 01:00 » redevient « …+01:00 ».
    value = re.sub(r" (\d\d:\d\d)$", r"+\1", value)
    parsed = timeutils.parse_iso_datetime(value)
    if parsed is None:
        return None
    try:
        day = timeutils.to_local(parsed).date()
    except (OverflowError, ValueError):
        return None
    if day < today - dt.timedelta(days=1) or day > last_day + dt.timedelta(days=1):
        return None
    return parsed


def requested_week(params, today, last_day):
    """Lundi de la semaine à afficher, d'après ?semaine= ou ?jour=, borné à la période réservable."""
    wanted = parse_date(params.get("semaine")) or parse_date(params.get("jour")) or today
    wanted = min(max(wanted, today), last_day)
    return timeutils.monday_of(wanted)


def date_notice(params, today, last_day):
    """Phrase d'explication quand la date saisie (?jour=) ne peut pas être affichée telle quelle, sinon "".

    Sans elle, une famille qui saisit une date passée ou trop lointaine verrait une autre semaine
    s'afficher sans comprendre pourquoi.
    """
    text = (params.get("jour") or "").strip()
    if not text:
        return ""
    day = parse_date(text)
    if day is None:
        return "Cette date n'est pas reconnue. Saisissez-la au format JJ/MM/AAAA, par exemple 27/10/2026."
    if day < today:
        return "Cette date est passée\u00a0: la semaine en cours est affichée."
    if day > last_day:
        return (
            f"Les réservations sont ouvertes jusqu'au {timeutils.format_day(last_day)}\u00a0: "
            "la dernière semaine réservable est affichée."
        )
    return ""


def requested_day(params, week_start):
    """Jour choisi (?jour=) s'il appartient bien à la semaine affichée, sinon None."""
    day = parse_date(params.get("jour"))
    if day is not None and week_start <= day <= week_start + dt.timedelta(days=6):
        return day
    return None


def _day_number(day):
    return "1er" if day.day == 1 else str(day.day)


def week_label(monday):
    """« 20 au 26 octobre 2026 », « 28 octobre au 3 novembre 2026 »…"""
    sunday = monday + dt.timedelta(days=6)
    month_start = timeutils.MONTH_NAMES[monday.month - 1]
    month_end = timeutils.MONTH_NAMES[sunday.month - 1]
    if monday.year != sunday.year:
        return f"{_day_number(monday)} {month_start} {monday.year} au {_day_number(sunday)} {month_end} {sunday.year}"
    if monday.month != sunday.month:
        return f"{_day_number(monday)} {month_start} au {_day_number(sunday)} {month_end} {sunday.year}"
    return f"{_day_number(monday)} au {_day_number(sunday)} {month_end} {sunday.year}"


def next_week_with_slots(teacher, after_monday, last_day, site_settings):
    """Lundi de la première semaine à partir de after_monday qui a un créneau libre, ou None.

    Les créneaux sont calculés par blocs de 8 semaines : au pire quelques
    blocs sont parcourus, jamais tout l'horizon (jusqu'à deux ans) d'un coup.
    """
    block_start = after_monday
    while block_start <= last_day:
        block_end = min(block_start + dt.timedelta(days=SEARCH_BLOCK_DAYS - 1), last_day)
        slots_by_day = availability.free_slots_by_day(
            teacher, block_start, block_end, settings=site_settings, for_family=True
        )
        found = next((day for day in sorted(slots_by_day) if slots_by_day[day]), None)
        if found is not None:
            return timeutils.monday_of(found)
        block_start = block_end + dt.timedelta(days=1)
    return None


def alternative_slots(teacher, around_day, today, last_day, site_settings, limit=ALTERNATIVE_SLOTS):
    """Autres créneaux libres proches d'un jour : d'abord ce jour-là, puis les jours suivants.

    Renvoie une liste de groupes [{"day": date, "slots": [Slot, …]}, …] qui
    contient au plus `limit` créneaux au total.
    """
    first = max(around_day, today)
    if first > last_day:
        return []
    last = min(first + dt.timedelta(days=ALTERNATIVE_SPAN_DAYS), last_day)
    slots_by_day = availability.free_slots_by_day(teacher, first, last, settings=site_settings, for_family=True)
    groups = []
    remaining = limit
    for day in sorted(slots_by_day):
        if remaining <= 0:
            break
        slots = slots_by_day[day][:remaining]
        if slots:
            groups.append({"day": day, "slots": slots})
            remaining -= len(slots)
    return groups
