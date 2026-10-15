"""Calculs de l'agenda hebdomadaire : répartition en couloirs et grille de la semaine.

Ce fichier ne dépend ni de la base de données ni des vues : on peut donc le
tester seul (voir staff/tests/test_lanes.py). Il décide OÙ dessiner chaque
rendez-vous ; la vue (views.py) décide QUELS rendez-vous afficher.

Règle importante : les rendez-vous qui se chevauchent (plusieurs professeurs
en même temps) ne doivent JAMAIS se masquer. Chacun reçoit donc un « couloir »
(une colonne étroite à l'intérieur de la colonne du jour).
"""

import datetime as dt
import re
from dataclasses import dataclass, field

from core import timeutils

# Échelle verticale : 2,4 px par minute, soit 144 px par heure. Elle correspond au
# quadrillage dessiné par core/static/resco/css/app.css (.agenda-day-column).
PIXELS_PER_MINUTE = 2.4
MINUTES_PER_DAY = 24 * 60
# Plage affichée par défaut ; élargie si un rendez-vous sort de ces limites.
DEFAULT_START_MINUTE = 8 * 60
DEFAULT_END_MINUTE = 19 * 60
# En dessous de cette hauteur (en pixels), le rendez-vous est dessiné en version compacte.
COMPACT_HEIGHT = 60
# Largeur de la colonne de gauche (heures) et largeurs minimales des colonnes des jours.
HOURS_COLUMN_WIDTH = 54
EMPTY_DAY_WIDTH = 100
MIN_DAY_WIDTH = 140
LANE_WIDTH = 124

MONTH_ABBREVIATIONS = [
    "janv.",
    "févr.",
    "mars",
    "avr.",
    "mai",
    "juin",
    "juil.",
    "août",
    "sept.",
    "oct.",
    "nov.",
    "déc.",
]

DEFAULT_COLOR = "#76546e"
_COLOR_PATTERN = re.compile(r"^#[0-9a-fA-F]{6}$")


def safe_color(value):
    """Couleur de professeur utilisable dans un attribut style.

    La couleur est écrite dans un attribut « style » : on n'accepte donc que le
    format #RRGGBB, jamais un texte libre qui pourrait glisser d'autres règles CSS.
    """
    return value if value and _COLOR_PATTERN.match(value) else DEFAULT_COLOR


# ---------------------------------------------------------------------------
# Répartition en couloirs (fonction pure)
# ---------------------------------------------------------------------------


def assign_lanes(intervals):
    """Répartit des intervalles semi-ouverts [début, fin) en couloirs.

    `intervals` est une liste de couples (début, fin) de nombres (ici des minutes).
    Le résultat est une liste de couples (couloir, nombre_de_couloirs), dans le
    MÊME ordre que l'entrée :

    - deux intervalles qui se chevauchent n'ont jamais le même couloir ;
    - deux intervalles consécutifs (la fin de l'un = le début de l'autre) ne se
      chevauchent pas : ils peuvent partager un couloir ;
    - « nombre_de_couloirs » est le nombre de couloirs du groupe de
      rendez-vous liés entre eux par des chevauchements (même en chaîne :
      A chevauche B, B chevauche C). Tous les rendez-vous d'un groupe ont donc
      la même largeur, ce qui reste lisible ; un rendez-vous isolé occupe
      toute la largeur.

    Principe : on traite les rendez-vous par heure de début ; chacun prend le
    premier couloir libre, ou ouvre un nouveau couloir.
    """
    for start, end in intervals:
        if not start < end:
            raise ValueError("Un rendez-vous doit se terminer après son début.")

    # Ordre de traitement : début croissant, puis le plus long d'abord, puis l'ordre d'origine.
    order = sorted(range(len(intervals)), key=lambda i: (intervals[i][0], -intervals[i][1], i))
    lane_of = [0] * len(intervals)
    lanes_of = [1] * len(intervals)

    group = []  # indices du groupe de chevauchements en cours
    lane_ends = []  # fin du dernier rendez-vous de chaque couloir du groupe
    group_end = None

    def close_group():
        for index in group:
            lanes_of[index] = len(lane_ends)

    for index in order:
        start, end = intervals[index]
        if group and start >= group_end:
            # Aucun chevauchement avec le groupe précédent : on le referme.
            close_group()
            group, lane_ends, group_end = [], [], None
        lane = next((number for number, lane_end in enumerate(lane_ends) if lane_end <= start), None)
        if lane is None:
            lane = len(lane_ends)
            lane_ends.append(end)
        else:
            lane_ends[lane] = end
        lane_of[index] = lane
        group.append(index)
        group_end = end if group_end is None else max(group_end, end)
    close_group()

    return list(zip(lane_of, lanes_of))


# ---------------------------------------------------------------------------
# Grille de la semaine
# ---------------------------------------------------------------------------


@dataclass
class PlacedEvent:
    """Un rendez-vous positionné dans la colonne de son jour."""

    row: object  # staff.display.BookingRow (ou tout objet avec starts_at / ends_at)
    start_minute: int
    end_minute: int
    lane: int
    lanes: int
    style: str
    compact: bool


@dataclass
class DayColumn:
    date: dt.date
    name: str  # « Lundi »
    short_label: str  # « 12 oct. »
    long_label: str  # « lundi 12 octobre 2026 »
    is_today: bool
    events: list = field(default_factory=list)

    @property
    def count(self):
        return len(self.events)


@dataclass
class WeekGrid:
    monday: dt.date
    sunday: dt.date
    days: list
    start_minute: int
    end_minute: int
    hours: list  # [(« 08:00 », style CSS), …]
    scroll_style: str  # colonnes de la grille (variables CSS)
    body_style: str  # hauteur du corps de la grille

    @property
    def events(self):
        return [event for day in self.days for event in day.events]

    @property
    def event_count(self):
        return sum(day.count for day in self.days)


def format_minute(minute):
    """480 → « 08:00 »."""
    return f"{minute // 60:02d}:{minute % 60:02d}"


def week_label(monday):
    """« Du 12 octobre au 18 octobre 2026 » (l'année est répétée si elle change)."""
    sunday = monday + dt.timedelta(days=6)
    first = f"{monday.day} {timeutils.MONTH_NAMES[monday.month - 1]}"
    if monday.year != sunday.year:
        first += f" {monday.year}"
    last = f"{sunday.day} {timeutils.MONTH_NAMES[sunday.month - 1]} {sunday.year}"
    return f"Du {first} au {last}"


def _local_minutes(row):
    """Minutes de début et de fin dans la journée de début, à l'heure de Paris.

    On compte en « heure affichée sur l'horloge » : c'est ce que montrent les
    étiquettes de la grille, y compris les jours de changement d'heure.
    Un rendez-vous qui finit le lendemain (ou à minuit) s'arrête à 24 h dans sa colonne.
    """
    start = timeutils.to_local(row.starts_at)
    end = timeutils.to_local(row.ends_at)
    start_minute = start.hour * 60 + start.minute
    end_minute = MINUTES_PER_DAY if end.date() > start.date() else end.hour * 60 + end.minute
    # Garde-fou : un rendez-vous d'une durée nulle (secondes seulement) garde une minute de hauteur.
    return start_minute, max(end_minute, start_minute + 1)


def _event_style(color, top, height, lane, lanes):
    """Position du rendez-vous. Les nombres sont écrits ici, jamais par le gabarit
    (qui les formaterait avec une virgule décimale, invalide en CSS)."""
    left = f"{lane * 100 / lanes:.4f}"
    width = f"{100 / lanes:.4f}"
    return f"--event-color:{color};top:{top}px;height:{height}px;left:calc({left}% + 2px);width:calc({width}% - 4px)"


def build_week(rows, monday, today):
    """Construit la grille de la semaine qui commence le lundi `monday`.

    `rows` : les rendez-vous de la semaine (objets avec starts_at, ends_at,
    teacher_color). Ceux qui tombent hors de la semaine sont ignorés.
    """
    days = []
    for offset in range(7):
        day = monday + dt.timedelta(days=offset)
        days.append(
            DayColumn(
                date=day,
                name=timeutils.WEEKDAY_NAMES[day.weekday()],
                short_label=f"{day.day} {MONTH_ABBREVIATIONS[day.month - 1]}",
                long_label=timeutils.format_day(day),
                is_today=day == today,
            )
        )

    # 1. Rendez-vous de chaque jour, avec leurs minutes de début et de fin.
    per_day = {day.date: [] for day in days}
    for row in rows:
        day = timeutils.to_local(row.starts_at).date()
        if day in per_day:
            per_day[day].append((row, *_local_minutes(row)))

    # 2. Plage horaire : 8 h – 19 h, élargie à l'heure pleine qui englobe les rendez-vous.
    all_items = [item for items in per_day.values() for item in items]
    start_minute = min([DEFAULT_START_MINUTE] + [item[1] // 60 * 60 for item in all_items])
    end_minute = max([DEFAULT_END_MINUTE] + [-(-item[2] // 60) * 60 for item in all_items])

    # 3. Couloirs et position de chaque rendez-vous.
    for day in days:
        items = sorted(per_day[day.date], key=lambda item: (item[1], item[2]))
        placement = assign_lanes([(start, end) for _row, start, end in items])
        for (row, start, end), (lane, lanes) in zip(items, placement):
            top = round((start - start_minute) * PIXELS_PER_MINUTE)
            height = round((end - start) * PIXELS_PER_MINUTE)
            day.events.append(
                PlacedEvent(
                    row=row,
                    start_minute=start,
                    end_minute=end,
                    lane=lane,
                    lanes=lanes,
                    style=_event_style(safe_color(row.teacher_color), top, height, lane, lanes),
                    compact=height < COMPACT_HEIGHT,
                )
            )

    # 4. Largeur des colonnes : plus large quand plusieurs rendez-vous se côtoient.
    widths = [
        max(MIN_DAY_WIDTH, max(event.lanes for event in day.events) * LANE_WIDTH) if day.events else EMPTY_DAY_WIDTH
        for day in days
    ]
    columns = " ".join(f"minmax({width}px,1fr)" for width in widths)
    min_width = HOURS_COLUMN_WIDTH + sum(widths)
    scroll_style = f"--agenda-columns:{HOURS_COLUMN_WIDTH}px {columns};--agenda-min-width:{min_width}px"
    hours = [
        (format_minute(minute), f"top:{round((minute - start_minute) * PIXELS_PER_MINUTE)}px")
        for minute in range(start_minute, end_minute, 60)
    ]
    body_style = f"height:{round((end_minute - start_minute) * PIXELS_PER_MINUTE)}px"

    return WeekGrid(
        monday=monday,
        sunday=monday + dt.timedelta(days=6),
        days=days,
        start_minute=start_minute,
        end_minute=end_minute,
        hours=hours,
        scroll_style=scroll_style,
        body_style=body_style,
    )
