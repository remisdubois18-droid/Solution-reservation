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
# Hauteur des heures choisie par un agent (« Personnaliser mon agenda », staff/affichage.py) : pixels par minute.
# « normal » est l'échelle d'origine ; les autres posent la classe « agenda-scale-<nom> » sur le cadre de la grille,
# qui change la variable --ag-ppm et le quadrillage (feuille produite agenda-grille.css). Ce sont les échelles
# DESSINÉES : le choix « Normale, sans agrandissement » (valeur « fixe ») n'en est pas une, il se dessine en « normal »
# (staff.affichage.drawn_scale) ; ne pas l'ajouter ici (il produirait une classe inutile dans la feuille).
SCALES = {"normal": PIXELS_PER_MINUTE, "large": 3.2, "xlarge": 4.0}
# Semaine de rendez-vous courts en hauteur « Normale » (staff.affichage.AgendaLook.touch_enlarged, audit du
# 21 décembre 2026, constat DES-01) : la grille passe à l'échelle « xlarge » sur un écran tactile SEULEMENT (règle
# @media (pointer:coarse) de la feuille produite) ; à la souris, elle reste à l'échelle normale.
TOUCH_SCALE_CLASS = "agenda-scale-doigt"
TOUCH_SCALE = "xlarge"
MINUTES_PER_DAY = 24 * 60
# Plage affichée par défaut ; élargie si un rendez-vous sort de ces limites.
DEFAULT_START_MINUTE = 8 * 60
DEFAULT_END_MINUTE = 19 * 60
# En dessous de cette hauteur (en pixels), le rendez-vous est dessiné en version compacte.
COMPACT_HEIGHT = 60
# Case « courte » : moins de 25 minutes, soit moins de COMPACT_HEIGHT à l'échelle d'origine (2,4 px par minute). Un
# rendez-vous de 15 minutes y fait 36 px : version compacte (heure, statut et nom sur deux lignes, détail au survol, au
# focus et au clic), assez pour la souris. Au doigt, les semaines qui en comptent passent à l'échelle « xlarge » (60 px
# pour 15 minutes) quand l'agent a gardé la hauteur « Normale » (TOUCH_SCALE_CLASS, staff.affichage.AgendaLook.
# touch_enlarged) ; jamais avec « Normale, sans agrandissement ».
SHORT_MINUTES = round(COMPACT_HEIGHT / PIXELS_PER_MINUTE)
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
    style: str  # position en déclarations CSS : référence des calculs (tests), jamais écrite dans la page
    compact: bool
    css_class: str = ""  # la même position en classes de la feuille agenda-grille.css (voir grid_classes)


@dataclass
class DayColumn:
    date: dt.date
    name: str  # « Lundi »
    short_label: str  # « 12 oct. »
    long_label: str  # « lundi 12 octobre 2026 »
    is_today: bool
    events: list = field(default_factory=list)
    # Créneaux libres et heures fermées de ce jour non dessinés dans la grille, parce qu'ils tombent en dehors des
    # heures choisies par l'agent (build_week, `fixed_hours`) : lignes d'origine. La vue Liste, elle, les montre (elle
    # n'a pas de grille), et les nombres ci-dessous les comptent.
    outside_hours: list = field(default_factory=list)
    # Posés par la vue : actions de ce jour (« Ajouter », agent qui peut modifier l'agenda affiché) et lignes de la
    # vue Liste (créneaux libres consécutifs regroupés, staff.display.list_entries).
    add_url: str = ""
    entries: list = field(default_factory=list)

    @property
    def rows(self):
        """Toutes les lignes du jour : celles dessinées dans la grille, puis celles en dehors des heures choisies."""
        return [event.row for event in self.events] + self.outside_hours

    @property
    def count(self):
        """Nombre de RENDEZ-VOUS du jour (ni les créneaux libres, FreeSlotRow, ni les créneaux personnels,
        PersonalSlotRow, ni les fermetures, ClosureRow, ne comptent)."""
        return sum(1 for event in self.events if _is_booking(event.row))

    @property
    def free_count(self):
        """Créneaux libres ORDINAIRES du jour (les prioritaires sont comptés à part), y compris ceux en dehors des
        heures choisies : la vue Liste les montre, et la phrase sous le titre de l'agenda dit lesquels la grille ne
        dessine pas."""
        return sum(1 for row in self.rows if _is_free(row) and not _is_priority_free(row))

    @property
    def priority_free_count(self):
        """Créneaux prioritaires libres du jour (y compris en dehors des heures choisies)."""
        return sum(1 for row in self.rows if _is_priority_free(row))

    @property
    def personal_count(self):
        """Créneaux personnels du jour (toujours dessinés)."""
        return sum(1 for event in self.events if _is_personal(event.row))

    @property
    def closure_count(self):
        """Heures fermées du jour (y compris en dehors des heures choisies)."""
        return sum(1 for row in self.rows if _is_closure(row))


def _is_free(row):
    return getattr(row, "is_free_slot", False)


def _is_priority_free(row):
    return _is_free(row) and getattr(row, "is_priority", False)


def _is_personal(row):
    return getattr(row, "is_personal", False)


def _is_closure(row):
    return getattr(row, "is_closure", False)


def _is_booking(row):
    return not (_is_free(row) or _is_personal(row) or _is_closure(row))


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
    # Les mêmes informations en classes de la feuille agenda-grille.css : ce sont elles que la page utilise,
    # la politique de sécurité du contenu refusant tout attribut « style » (core.middleware).
    hour_marks: list = field(default_factory=list)  # [(« 08:00 », classes), …]
    scroll_classes: str = ""
    body_classes: str = ""
    # Jours que l'agent a choisi de ne pas afficher (« Personnaliser mon agenda ») : affichés quand même parce qu'ils
    # comptent un rendez-vous ou un créneau personnel (forced_days), ou non affichés (hidden_days). DayColumn.
    forced_days: list = field(default_factory=list)
    hidden_days: list = field(default_factory=list)
    # Créneaux libres et heures fermées des jours affichés, non dessinés parce qu'ils tombent en dehors des heures
    # choisies par l'agent (build_week, `fixed_hours`) : la page les nomme sous le titre. Lignes d'origine (aussi
    # rangées par jour : DayColumn.outside_hours, que la vue Liste montre).
    outside_hours: list = field(default_factory=list)

    @property
    def events(self):
        return [event for day in self.days for event in day.events]

    @property
    def event_count(self):
        return sum(day.count for day in self.days)

    @property
    def free_count(self):
        return sum(day.free_count for day in self.days)

    @property
    def priority_free_count(self):
        return sum(day.priority_free_count for day in self.days)

    @property
    def personal_count(self):
        return sum(day.personal_count for day in self.days)

    @property
    def closure_count(self):
        return sum(day.closure_count for day in self.days)

    @property
    def is_empty(self):
        """Rien à montrer : ni rendez-vous, ni créneau libre, ni créneau personnel, ni fermeture (même en dehors des
        heures choisies : la vue Liste les montre)."""
        return not any(day.rows for day in self.days)

    @property
    def booking_rows(self):
        """Lignes des rendez-vous affichés (légende des statuts)."""
        return [event.row for day in self.days for event in day.events if _is_booking(event.row)]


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


# ---------------------------------------------------------------------------
# Position en classes CSS (sans attribut « style »)
# ---------------------------------------------------------------------------
# Chaque classe de staff/static/staff/agenda-grille.css ne fait que donner une valeur à une variable CSS
# (« .ag-h6{--ag-h:6} ») ; les règles en tête de cette feuille calculent la position à partir des variables :
# - début : heures (ag-h) et minutes (ag-m) depuis le haut de la grille ;
# - durée : heures (ag-dh) et minutes (ag-dm) ;
# - couloir : numéro (ag-lane) et nombre de couloirs du groupe (ag-lanes) ;
# - largeur minimale de chaque jour (ag-d1-w3 : 1er jour, 3 couloirs ; w0 : jour sans rendez-vous).
# La feuille est produite par grid_stylesheet() ; core/tests/test_csp_sans_style.py vérifie que le fichier livré
# est à jour. Au-delà de LANES_MAX rendez-vous simultanés (le nombre de professeurs, en pratique), les derniers
# couloirs se superposent : limite très au-delà des besoins du conservatoire.
LANES_MAX = 50
GRID_STYLESHEET = "staff/agenda-grille.css"


def day_width(lanes):
    """Largeur minimale (pixels) de la colonne d'un jour selon son nombre de couloirs (0 : aucun rendez-vous)."""
    return max(MIN_DAY_WIDTH, lanes * LANE_WIDTH) if lanes else EMPTY_DAY_WIDTH


def _offset_classes(minutes, hours_var, minutes_var):
    return f"ag-{hours_var}{minutes // 60} ag-{minutes_var}{minutes % 60}"


def event_classes(start, end, lane, lanes, grid_start):
    """Classes de position d'un rendez-vous (mêmes nombres que _event_style)."""
    if lanes > LANES_MAX:
        lanes, lane = LANES_MAX, min(lane, LANES_MAX - 1)
    return " ".join(
        (
            _offset_classes(start - grid_start, "h", "m"),
            _offset_classes(end - start, "dh", "dm"),
            f"ag-lane{lane} ag-lanes{lanes}",
        )
    )


def rem(pixels):
    """Longueur CSS en rem pour une longueur en pixels à la taille de texte d'origine (16 px) : « 2.4 » → « .15rem »."""
    return f"{pixels / 16:g}rem".replace("0.", ".", 1) if pixels < 16 else f"{pixels / 16:g}rem"


def hour_lines(per_minute):
    """Quadrillage d'une colonne de jour (trait léger à la demi-heure, trait plein à l'heure), en rem."""
    half, full = rem(30 * per_minute), rem(60 * per_minute)
    return (
        "background:repeating-linear-gradient(to bottom,transparent 0,"
        f"transparent calc({half} - 1px),#f0edf0 calc({half} - 1px),#f0edf0 {half},transparent {half},"
        f"transparent calc({full} - 1px),var(--line) calc({full} - 1px),var(--line) {full})"
    )


def grid_stylesheet():
    """Texte de staff/static/staff/agenda-grille.css, FICHIER PRODUIT : ne pas le modifier à la main.

    Pour le régénérer après un changement d'échelle ou de largeur :
        .venv/bin/python manage.py shell -c "from staff import agenda; agenda.write_grid_stylesheet()"
    core/tests/test_csp_sans_style.py vérifie qu'il est à jour. Le commentaire placé en tête du fichier ne cite ni
    cette commande ni un chemin du dépôt : le fichier est servi à tous les visiteurs (constat complement-securite#5).
    """
    # Hauteur d'une minute : variable --ag-ppm, posée par la classe de hauteur choisie par l'agent (agenda-scale-<nom>)
    # sur le cadre de la grille, et héritée par la grille et ses cases ; l'échelle d'origine sans classe. Hauteurs et
    # largeurs en rem (audit du 21 décembre 2026, constat ACC-03) : à la taille de texte d'origine (16 px), les mêmes
    # pixels qu'avant (2,4 px par minute, 36 px pour 15 minutes) ; avec un texte agrandi à 200 %, la grille grandit
    # avec lui au lieu de rogner le texte des cases (elle défile dans son cadre).
    pixels = f"var(--ag-ppm,{rem(PIXELS_PER_MINUTE)})"

    # Largeurs minimales des jours multipliées par --ag-zoom (1 par défaut) : staff.css la baisse sur une tablette en
    # portrait, pour que les sept jours d'une semaine ordinaire tiennent dans la largeur (audit du 27 novembre 2026).
    def columns_rule(selectors, count):
        columns = " ".join(f"minmax(calc(var(--ag-d{n}) * var(--ag-zoom,1)),1fr)" for n in range(1, count + 1))
        total = " + ".join(f"var(--ag-d{n})" for n in range(1, count + 1))
        return (
            f"{selectors}{{grid-template-columns:{rem(HOURS_COLUMN_WIDTH)} {columns};"
            f"min-width:calc({rem(HOURS_COLUMN_WIDTH)} + ({total}) * var(--ag-zoom,1))}}"
        )

    lines = [
        "/* Agenda hebdomadaire : position des rendez-vous, sans attribut style (CSP). Fichier produit. */",
        columns_rule(".agenda-grid-head,.agenda-grid-body", 7),
        f".agenda-grid-body{{height:calc(var(--ag-dh,0) * 60 * {pixels})}}",
        f".agenda-hours>span{{top:calc(var(--ag-h,0) * 60 * {pixels})}}",
        # Variables remises à zéro sur chaque rendez-vous avant ses classes (règles suivantes) : sans cela, il
        # hériterait de celles de la grille (--ag-dh du corps) si l'une de ses classes manquait un jour.
        f".agenda-event{{--ag-h:0;--ag-m:0;--ag-dh:0;--ag-dm:0;--ag-lane:0;--ag-lanes:1;"
        f"top:calc((var(--ag-h,0) * 60 + var(--ag-m,0)) * {pixels});"
        f"height:calc((var(--ag-dh,0) * 60 + var(--ag-dm,0)) * {pixels});"
        "left:calc(var(--ag-lane,0) * 100% / var(--ag-lanes,1) + 2px);"
        "width:calc(100% / var(--ag-lanes,1) - 4px)}",
    ]
    # Quadrillage de l'échelle d'origine (en rem, comme les cases).
    lines.append(f".agenda-day-column{{{hour_lines(PIXELS_PER_MINUTE)}}}")
    # Moins de sept jours affichés (jours choisis par l'agent) : autant de colonnes que de jours.
    lines += [
        columns_rule(f".ag-cols{count}>.agenda-grid-head,.ag-cols{count}>.agenda-grid-body", count)
        for count in range(1, 7)
    ]
    # Hauteur des heures choisie par l'agent : échelle et quadrillage (trait léger à la demi-heure, trait plein à
    # l'heure, comme la règle d'origine de .agenda-day-column).
    def scale_rules(selector, per_minute):
        return [
            f"{selector}{{--ag-ppm:{rem(per_minute)}}}",
            f"{selector} .agenda-day-column{{{hour_lines(per_minute)}}}",
        ]

    for name, per_minute in SCALES.items():
        if name == "normal":
            continue
        lines += scale_rules(f".agenda-scale-{name}", per_minute)
    # Semaine de rendez-vous courts agrandie au doigt seulement (TOUCH_SCALE_CLASS).
    lines.append(
        "@media (pointer:coarse){" + "".join(scale_rules(f".{TOUCH_SCALE_CLASS}", SCALES[TOUCH_SCALE])) + "}"
    )
    lines += [f".ag-h{n}{{--ag-h:{n}}}" for n in range(25)]
    lines += [f".ag-m{n}{{--ag-m:{n}}}" for n in range(60)]
    lines += [f".ag-dh{n}{{--ag-dh:{n}}}" for n in range(25)]
    lines += [f".ag-dm{n}{{--ag-dm:{n}}}" for n in range(60)]
    lines += [f".ag-lane{n}{{--ag-lane:{n}}}" for n in range(LANES_MAX)]
    lines += [f".ag-lanes{n}{{--ag-lanes:{n}}}" for n in range(1, LANES_MAX + 1)]
    for day in range(1, 8):
        lines += [f".ag-d{day}-w{n}{{--ag-d{day}:{rem(day_width(n))}}}" for n in range(LANES_MAX + 1)]
    return "\n".join(lines) + "\n"


def write_grid_stylesheet():
    """Réécrit staff/static/staff/agenda-grille.css (après un changement d'échelle ou de largeur)."""
    from pathlib import Path

    path = Path(__file__).resolve().parent / "static" / GRID_STYLESHEET
    path.write_text(grid_stylesheet(), encoding="utf-8")
    return path


def has_short_cases(rows):
    """Vrai si l'une des cases (rendez-vous, créneau libre ou personnel) dure moins de SHORT_MINUTES. Les heures
    fermées ne comptent pas : on n'y lit aucun nom."""
    for row in rows:
        if getattr(row, "is_closure", False):
            continue
        start, end = _local_minutes(row)
        if end - start < SHORT_MINUTES:
            return True
    return False


def _must_show(row):
    """Une case qui fait afficher son jour même si l'agent l'a masqué, et qui agrandit la grille en dehors des heures
    qu'il a choisies : un rendez-vous ou un créneau personnel (un créneau libre ou une fermeture, non)."""
    return not (getattr(row, "is_free_slot", False) or getattr(row, "is_closure", False))


def build_week(
    rows,
    monday,
    today,
    *,
    start_minute=DEFAULT_START_MINUTE,
    end_minute=DEFAULT_END_MINUTE,
    weekdays=None,
    pixels_per_minute=PIXELS_PER_MINUTE,
    fixed_hours=False,
):
    """Construit la grille de la semaine qui commence le lundi `monday`.

    `rows` : les rendez-vous de la semaine (objets avec starts_at, ends_at,
    teacher_color). Ceux qui tombent hors de la semaine sont ignorés.

    Réglages de l'agent (« Personnaliser mon agenda », staff/affichage.py), aux valeurs d'origine par défaut :
    - `start_minute`, `end_minute` : plage affichée (heure de Paris). Elle s'élargit toujours à l'heure pleine qui
      englobe les rendez-vous et les créneaux personnels des jours affichés : un réglage d'affichage ne cache jamais
      un rendez-vous ;
    - `fixed_hours` : faux (origine, et heures d'origine 8 h – 19 h) : la plage s'élargit aussi aux créneaux libres
      et aux heures fermées. Vrai (l'agent a choisi d'autres heures) : un créneau libre ou des heures fermées
      entièrement en dehors de la plage ne sont pas dessinés (`WeekGrid.outside_hours`, que la page nomme, et
      `DayColumn.outside_hours`, que la vue Liste montre : elle n'a pas de grille) ; à cheval sur une limite, ils
      sont dessinés dans la plage (le texte de la case garde leurs vraies heures). Sinon, choisir « à partir de
      13:00 » n'aurait aucun effet pour un professeur qui reçoit aussi le matin ;
    - `weekdays` : jours affichés (0 = lundi) ; None = toute la semaine. Un jour masqué qui compte un rendez-vous ou
      un créneau personnel est affiché quand même (`WeekGrid.forced_days`) : un réglage d'affichage ne cache jamais
      un rendez-vous ;
    - `pixels_per_minute` : hauteur des heures (staff.agenda.SCALES).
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

    # Jours affichés : ceux choisis par l'agent, plus ceux qui comptent un rendez-vous ou un créneau personnel.
    forced_days = []
    hidden_days = []
    if weekdays is not None:
        shown = []
        for day in days:
            if day.date.weekday() in weekdays:
                shown.append(day)
            elif any(_must_show(row) for row, _start, _end in per_day[day.date]):
                shown.append(day)
                forced_days.append(day)
            else:
                hidden_days.append(day)
        days = shown

    # 2. Plage horaire : 8 h – 19 h (ou celle choisie par l'agent), élargie à l'heure pleine qui englobe les cases des
    # jours affichés (seulement les rendez-vous et les créneaux personnels si l'agent a choisi ses heures).
    all_items = [item for day in days for item in per_day[day.date]]
    stretching = [item for item in all_items if _must_show(item[0])] if fixed_hours else all_items
    start_minute = min([start_minute] + [item[1] // 60 * 60 for item in stretching])
    end_minute = max([end_minute] + [-(-item[2] // 60) * 60 for item in stretching])
    outside_hours = []
    if fixed_hours:
        for day in days:
            kept = []
            for row, start, end in per_day[day.date]:
                if _must_show(row):
                    kept.append((row, start, end))
                elif end <= start_minute or start >= end_minute:
                    day.outside_hours.append(row)
                    outside_hours.append(row)
                else:
                    kept.append((row, max(start, start_minute), min(end, end_minute)))
            per_day[day.date] = kept

    # 3. Couloirs et position de chaque rendez-vous.
    for day in days:
        items = sorted(per_day[day.date], key=lambda item: (item[1], item[2]))
        placement = assign_lanes([(start, end) for _row, start, end in items])
        for (row, start, end), (lane, lanes) in zip(items, placement):
            top = round((start - start_minute) * pixels_per_minute)
            height = round((end - start) * pixels_per_minute)
            day.events.append(
                PlacedEvent(
                    row=row,
                    start_minute=start,
                    end_minute=end,
                    lane=lane,
                    lanes=lanes,
                    style=_event_style(safe_color(row.teacher_color), top, height, lane, lanes),
                    compact=height < COMPACT_HEIGHT,
                    css_class=event_classes(start, end, lane, lanes, start_minute),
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
        (format_minute(minute), f"top:{round((minute - start_minute) * pixels_per_minute)}px")
        for minute in range(start_minute, end_minute, 60)
    ]
    body_style = f"height:{round((end_minute - start_minute) * pixels_per_minute)}px"
    # Mêmes informations en classes (agenda-grille.css).
    day_lanes = [min(max(event.lanes for event in day.events), LANES_MAX) if day.events else 0 for day in days]
    scroll_classes = " ".join(f"ag-d{number}-w{lanes}" for number, lanes in enumerate(day_lanes, start=1))
    if len(days) < 7:
        scroll_classes += f" ag-cols{len(days)}"
    hour_marks = [
        (format_minute(minute), f"ag-h{(minute - start_minute) // 60}")
        for minute in range(start_minute, end_minute, 60)
    ]
    body_classes = f"ag-dh{(end_minute - start_minute) // 60}"

    return WeekGrid(
        monday=monday,
        sunday=monday + dt.timedelta(days=6),
        days=days,
        start_minute=start_minute,
        end_minute=end_minute,
        hours=hours,
        scroll_style=scroll_style,
        body_style=body_style,
        hour_marks=hour_marks,
        scroll_classes=scroll_classes,
        body_classes=body_classes,
        forced_days=forced_days,
        hidden_days=hidden_days,
        outside_hours=outside_hours,
    )
