"""Affichage de l'agenda choisi par chaque agent pour lui-même (page « Personnaliser mon agenda »).

Demande du propriétaire : l'agenda doit être personnalisable (couleur des cases, contenu…), et chaque agent règle SON
affichage (aucun réglage commun). Les réglages sont rangés dans core.models.AgendaDisplay (une ligne par agent, aucune
ligne = affichage d'origine) ; ce module les rend utilisables par la vue de l'agenda (staff.views.agenda) et par son
gabarit (AgendaLook), et produit la feuille de style du compte (couleurs choisies).

Règles à garder :
- L'affichage d'origine reste celui de l'agenda sans réglage : sans ligne, AgendaLook donne exactement les valeurs
  d'avant (couleur de chaque professeur, tout écrit dans les cases, 8 h – 19 h, toute la semaine, vue Semaine,
  annulations masquées, hauteur normale), et la page ne charge aucune feuille de plus. Seule exception, voulue
  (relecture de la version 0.7.0-rc2, puis audit du 21 décembre 2026, constat DES-01) : avec la hauteur « Normale »,
  une semaine qui compte des rendez-vous ou des créneaux de moins de 25 minutes (créneaux de 15 minutes) est
  agrandie en « Très grande » SUR UN ÉCRAN TACTILE seulement (classe « agenda-scale-doigt », AgendaLook.touch_enlarged,
  règle @media (pointer:coarse) de la feuille produite), pour que chaque case ait 44 px au doigt. À la souris,
  la semaine reste à l'échelle normale (avant : « Très grande » partout, et un ordinateur ne montrait que 2 cases sur
  9 à l'arrivée) ; les cases courtes y sont en version compacte, leur détail dans la bulle au
  survol, au clic, et en entier au focus clavier.
  « Grande » ou « Très grande », choisies par l'agent, sont toujours gardées telles quelles.
  « Normale, sans agrandissement » (valeur « fixe », choix du propriétaire du 1er décembre 2026) garde l'échelle
  normale toutes les semaines : ce n'est pas une échelle de staff.agenda.SCALES, AgendaLook la dessine en
  « normal » (jamais SCALES["fixe"], jamais de classe « agenda-scale-fixe »).
- Ces réglages ne changent QUE la présentation : jamais ce que l'agent voit ni ce qu'il peut faire (les droits restent
  ceux de core.permissions). Une information masquée dans les cases reste dans l'info-bulle (la phrase complète,
  `summary` des lignes de staff/display.py), dans le nom lu par les lecteurs d'écran (le texte visible de la case puis
  des précisions, span sr-only : `case_details` et les informations masquées ; constat ACC-02 de l'audit du
  21 décembre 2026) et dans le détail.
- Couleurs : jamais d'attribut « style » (CSP). La feuille du compte (/gestion/agenda/mes-couleurs.css, vue
  staff.personnaliser.agenda_display_css) ne contient que des variables CSS calculées ici à partir de couleurs
  revérifiées (#rrggbb) : fond choisi, texte lisible dessus (4,5:1 au moins), bordure visible sur le blanc (3:1),
  seconde teinte des motifs (core.teacher_colors.case_colors). Les règles qui les utilisent sont dans
  staff/static/staff/staff.css (classe `has-own-color`) ; la forme des cases (tirets, pointillés, motif, texte barré,
  mots « Libre », « Fermé »…) ne change jamais : la couleur n'est jamais le seul repère.
- Statut masqué dans les cases : une icône par statut le remplace (BookingRow.status_icon), expliquée par la légende.
- Heures de la grille : les heures d'origine (8 h – 19 h) restent un minimum, comme avant. Des heures choisies par
  l'agent (AgendaLook.fixed_hours) sont tenues pour les créneaux libres et les heures fermées : ceux qui tombent en
  dehors ne sont pas dessinés, et la page les nomme (outside_hours_notes) avec un lien « Afficher toutes les heures »
  (paramètre « heures=toutes » de l'agenda). Un rendez-vous ou un créneau personnel agrandit toujours la grille. La vue
  Liste, qui n'a pas de grille (et que le téléphone montre toujours), garde toutes les heures.
"""

import datetime as dt
import hashlib
import re

from django.urls import reverse

from core import teacher_colors, timeutils
from core.models import AGENDA_OTHER_KINDS, AGENDA_STATUS_KINDS, AgendaDisplay
from core.services import categories
from staff.agenda import DEFAULT_END_MINUTE, DEFAULT_START_MINUTE, SCALES, TOUCH_SCALE_CLASS, has_short_cases
from staff.display import STATUS_ICONS, list_entries

NBSP = "\u00a0"

COLOR = re.compile(r"^#[0-9a-f]{6}$")

# Sortes de cases dont la couleur se choisit, avec leur nom à l'écran.
STATUS_LABELS = {
    "confirmed": "À venir",
    "pending": "En attente de confirmation",
    "unrecorded": "À renseigner",
    "attended": "Honoré",
    "absent": "Absent",
    "cancelled": "Annulé",
}
OTHER_LABELS = {
    "free": "Créneau libre",
    "priority": "Créneau prioritaire libre",
    "personal": "Créneau personnel",
    "closure": "Heures fermées",
}
# Couleurs proposées pour chaque statut quand l'agent choisit « Une couleur par statut » sans en changer : teintes
# claires (texte sombre du site dessus, 10:1 et plus), de familles différentes. Le statut reste écrit dans la case.
STATUS_DEFAULTS = {
    "confirmed": "#cfe0f7",
    "pending": "#f9e4b7",
    "unrecorded": "#ecd5ea",
    "attended": "#cfe8d5",
    "absent": "#f6d0d4",
    "cancelled": "#e4e2e6",
}
# Couleur proposée dans le sélecteur d'une autre sorte de case, tant que l'agent garde l'apparence d'origine : la
# seconde teinte du motif d'origine de cette case.
OTHER_SWATCHES = {
    "free": "#d4ecd9",
    "priority": "#f6e6c8",
    "personal": "#dfe7ee",
    "closure": "#e7e5e9",
}
# Apparence d'origine de chaque autre sorte de case, dite dans l'aide de la page.
ORIGIN_LOOKS = {
    "free": "bordure verte en tirets, fond vert très clair, mot «\u00a0Libre\u00a0»",
    "priority": "bordure ambre en tirets, fond rayé, étoile et mention «\u00a0Prioritaire · libre\u00a0»",
    "personal": "bordure bleu ardoise, fond hachuré s'il bloque les réservations, mot «\u00a0Bloqué\u00a0» ou "
    "«\u00a0Note\u00a0»",
    "closure": "bordure grise, fond hachuré gris, mot «\u00a0Fermé\u00a0»",
}
# Sortes de cases dessinées avec un motif rayé : la couleur choisie garde ce motif (seconde teinte calculée).
PATTERNED_KINDS = ("priority", "personal", "closure")

DEFAULT_START_HOUR = DEFAULT_START_MINUTE // 60
DEFAULT_END_HOUR = DEFAULT_END_MINUTE // 60


def valid_color(value):
    """La couleur si elle est au format #rrggbb (minuscules), sinon "" : une valeur corrompue en base n'arrive jamais
    dans la feuille de style."""
    return value if isinstance(value, str) and COLOR.match(value) else ""


def drawn_scale(scale):
    """Échelle dessinée (nom de staff.agenda.SCALES) pour une hauteur choisie : la même pour « normal », « large »
    et « xlarge » ; « normal » pour « fixe » (« Normale, sans agrandissement ») et pour une valeur inconnue. Seul
    chemin d'une hauteur choisie vers SCALES : SCALES["fixe"] n'existe pas."""
    return scale if scale in SCALES else AgendaDisplay.Scale.NORMAL


class AgendaLook:
    """Affichage de l'agenda d'un agent, prêt à l'emploi pour la vue et le gabarit de l'agenda.

    `settings` : la ligne AgendaDisplay de l'agent, ou une ligne non enregistrée (valeurs d'origine) ; `saved` : vrai
    si l'agent a enregistré des réglages. Les valeurs illisibles (base modifiée à la main) reprennent leur valeur
    d'origine plutôt que de casser la page.
    """

    def __init__(self, settings, saved=False, category_colors=None):
        self.settings = settings
        self.saved = saved
        # Couleurs des catégories choisies par l'agent pour lui seul ({id: "#rrggbb"}, version 0.6.0).
        self.category_colors = {
            pk: color for pk, color in (category_colors or {}).items() if valid_color(color)
        }
        self.by_status = settings.booking_colors == AgendaDisplay.BookingColors.STATUS
        # Couleur de chaque sorte de case qui en a une : statuts seulement en mode « une couleur par statut ».
        self.colors = {}
        if self.by_status:
            for kind in AGENDA_STATUS_KINDS:
                self.colors[kind] = valid_color(settings.color_of(kind)) or STATUS_DEFAULTS[kind]
        for kind in AGENDA_OTHER_KINDS:
            color = valid_color(settings.color_of(kind))
            if color:
                self.colors[kind] = color
        self.show_time = settings.show_time
        self.show_student = settings.show_student
        self.show_instrument = settings.show_instrument
        self.show_status = settings.show_status
        self.show_priority = settings.show_priority
        self.show_teacher = settings.show_teacher
        self.show_personal_title = settings.show_personal_title
        start, end = settings.start_hour, settings.end_hour
        if not (isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= 24):
            start, end = DEFAULT_START_HOUR, DEFAULT_END_HOUR
        self.start_minute = start * 60
        self.end_minute = end * 60
        self.weekdays = settings.weekday_set
        # Hauteur choisie (une valeur de AgendaDisplay.Scale, « fixe » comprise) ; pixels de l'échelle dessinée.
        self.scale = settings.scale if settings.scale in AgendaDisplay.Scale.values else AgendaDisplay.Scale.NORMAL
        self.pixels_per_minute = SCALES[drawn_scale(self.scale)]
        self.default_view = "liste" if settings.default_view == AgendaDisplay.View.LIST else "semaine"
        self.show_cancelled = bool(settings.show_cancelled)

    # --- Heures de la grille ------------------------------------------------------------------

    @property
    def fixed_hours(self):
        """Vrai si l'agent a choisi d'autres heures que celles d'origine (08:00 – 19:00) : les créneaux libres et les
        heures fermées en dehors de ces heures ne sont alors pas dessinés (staff.agenda.build_week). Avec les heures
        d'origine, la grille s'agrandit pour eux, comme avant."""
        return (self.start_minute, self.end_minute) != (DEFAULT_START_MINUTE, DEFAULT_END_MINUTE)

    @property
    def hours_label(self):
        """« 13:00 – 21:00 » (« minuit » pour la fin de la journée), comme dans les listes de la page de réglage."""
        return f"{hour_label(self.start_minute // 60)} – {hour_label(self.end_minute // 60)}"

    # --- Couleurs ------------------------------------------------------------------------------

    def case_classes(self, kind):
        """Classes d'une case dont l'agent a choisi la couleur (« has-own-color ag-own-free »), sinon ""."""
        return f"has-own-color ag-own-{kind}" if kind in self.colors else ""

    def tint(self, row):
        """Couleur d'une case donnée par sa catégorie ou par l'élément lui-même (« #rrggbb »), sinon "" (apparence de
        la sorte de case : origine, ou couleur choisie dans cette page). Ordre : couleur propre de l'élément, puis
        couleur de la catégorie choisie par l'agent, puis couleur commune de la catégorie."""
        own = valid_color(getattr(row, "own_color", ""))
        if own:
            return own
        category_id = getattr(row, "category_id", None)
        if not category_id:
            return ""
        return self.category_colors.get(category_id) or valid_color(getattr(row, "category_color", ""))

    def row_classes(self, row):
        """Classes de couleur d'une case : sa teinte (« has-own-color ag-tint-2c6e49 », feuille des teintes) si elle en
        a une, sinon celles de sa sorte de case (case_classes)."""
        color = self.tint(row)
        if color:
            return f"has-own-color ag-tint-{color[1:]}"
        return self.case_classes(getattr(row, "case_kind", ""))

    def category_legend(self, rows):
        """Catégories présentes parmi les cases, pour la légende : [(nom, classes de la pastille)], dans l'ordre des
        noms. La couleur d'un élément qui a sa couleur propre n'y figure pas (elle ne dit rien de plus que la case)."""
        found = {}
        for row in rows:
            category_id = getattr(row, "category_id", None)
            if category_id and category_id not in found:
                color = self.category_colors.get(category_id) or valid_color(getattr(row, "category_color", ""))
                classes = f"has-own-color ag-tint-{color[1:]}" if color else ""
                found[category_id] = (row.category_name, classes)
        return sorted(found.values(), key=lambda entry: entry[0].casefold())

    def tints(self, rows):
        """Couleurs des cases et des pastilles de la légende (pour l'adresse de la feuille des teintes)."""
        colors = {self.tint(row) for row in rows}
        for row in rows:
            category_id = getattr(row, "category_id", None)
            if category_id:
                colors.add(self.category_colors.get(category_id) or valid_color(getattr(row, "category_color", "")))
        return sorted(color for color in colors if color)

    @property
    def scale_class(self):
        """Classe de la grille pour une hauteur des heures autre que l'origine (feuille agenda-grille.css)."""
        return self.class_of_scale(self.scale)

    @staticmethod
    def class_of_scale(scale):
        """Classe de la grille pour une échelle (« agenda-scale-large »…) ; "" pour l'échelle normale, pour
        « Normale, sans agrandissement » et pour une valeur inconnue : la feuille n'a de classe que pour les échelles
        de staff.agenda.SCALES autres que « normal »."""
        scale = drawn_scale(scale)
        return "" if scale == AgendaDisplay.Scale.NORMAL else f"agenda-scale-{scale}"

    def week_scale(self, rows):
        """Hauteur des heures DESSINÉE pour une semaine (nom de staff.agenda.SCALES), d'après le choix de l'agent.

        « Grande » ou « Très grande », choisies par l'agent dans « Personnaliser mon agenda », sont gardées telles
        quelles ; « Normale » et « Normale, sans agrandissement » (« fixe ») donnent l'échelle normale. Depuis l'audit
        du 21 décembre 2026 (constat DES-01), une semaine de rendez-vous courts n'est plus dessinée en « Très grande »
        partout : seulement au doigt (touch_enlarged). `rows` est gardé pour les appels existants."""
        return drawn_scale(self.scale)

    def touch_enlarged(self, rows):
        """Vrai si la grille de cette semaine s'agrandit en « Très grande » sur un écran tactile seulement.

        Avec « Normale » (l'origine), une semaine qui compte un rendez-vous ou un créneau de moins de 25 minutes :
        à l'échelle normale, une case de 15 minutes fait 36 px, trop peu au doigt (44 px). La feuille produite
        (staff.agenda.grid_stylesheet, classe « agenda-scale-doigt ») ne l'applique que sous @media (pointer:coarse) :
        à la souris, l'échelle reste normale et la semaine tient à l'écran. Jamais avec « Normale, sans
        agrandissement » (« fixe »), « Grande » ou « Très grande »."""
        return self.scale == AgendaDisplay.Scale.NORMAL and has_short_cases(rows)

    def grid_scale_class(self, rows):
        """Classe de hauteur du cadre de la grille pour une semaine : celle de l'échelle choisie, ou
        « agenda-scale-doigt » pour une semaine de rendez-vous courts en hauteur « Normale » ; "" sinon."""
        scale_class = self.class_of_scale(self.week_scale(rows))
        if not scale_class and self.touch_enlarged(rows):
            return TOUCH_SCALE_CLASS
        return scale_class

    @property
    def status_legend(self):
        """La légende des statuts est utile si leur couleur ou leur icône remplace le mot écrit dans la case."""
        return self.by_status or not self.show_status

    def stylesheet(self):
        """Texte de la feuille de style du compte : une règle de variables par sorte de case colorée.

        Aucun commentaire (la feuille est servie au navigateur) ; ordre fixe, pour que l'empreinte (version) ne change
        que si une couleur change.
        """
        lines = []
        for kind in AGENDA_STATUS_KINDS + AGENDA_OTHER_KINDS:
            if kind not in self.colors:
                continue
            colors = teacher_colors.case_colors(self.colors[kind])
            lines.append(
                f".ag-own-{kind}{{--ag-fill:{colors['fill']};--ag-fill-alt:{colors['fill_alt']};"
                f"--ag-ink:{colors['ink']};--ag-edge:{colors['edge']}}}"
            )
        return "\n".join(lines) + "\n" if lines else ""

    def version(self, text=None):
        text = self.stylesheet() if text is None else text
        return hashlib.sha256(text.encode()).hexdigest()[:16]

    @property
    def stylesheet_url(self):
        """Adresse de la feuille du compte, avec sa version ; vide si aucune couleur n'est choisie (aucune requête de
        plus : l'affichage d'origine n'en a pas besoin)."""
        if not self.colors:
            return ""
        return f"{reverse('staff:agenda_display_css')}?v={self.version()}"

    def legend_statuses(self, rows):
        """Statuts présents parmi les rendez-vous affichés, dans l'ordre de la liste : [(clé, libellé, icône), …]."""
        present = {getattr(row, "status_key", "") for row in rows}
        return [(kind, STATUS_LABELS[kind], STATUS_ICONS[kind]) for kind in AGENDA_STATUS_KINDS if kind in present]


def hour_label(hour):
    """13 → « 13:00 » ; 24 → « minuit »."""
    return "minuit" if hour == 24 else f"{hour:02d}:00"


def _period(row, extras=()):
    """« lundi 09:00 – 10:30 », avec des précisions entre parenthèses (« prioritaire », nom du professeur)."""
    start = timeutils.to_local(row.starts_at)
    text = (
        f"{timeutils.WEEKDAY_NAMES[start.weekday()].lower()} {timeutils.format_time(row.starts_at)} – "
        f"{timeutils.format_time(row.ends_at)}"
    )
    extras = [extra for extra in extras if extra]
    return f"{text} ({', '.join(extras)})" if extras else text


def outside_hours_notes(rows, look):
    """Phrases qui nomment les créneaux libres et les heures fermées non dessinés parce qu'ils tombent en dehors des
    heures choisies par l'agent (staff.agenda.WeekGrid.outside_hours) ; [] s'il n'y en a pas.

    Les créneaux libres consécutifs d'un même jour sont regroupés (« lundi 09:00 – 10:30 »), comme dans la vue Liste.
    """

    def instant(row):
        return row.starts_at.astimezone(dt.timezone.utc)

    free = sorted((row for row in rows if getattr(row, "is_free_slot", False)), key=instant)
    closures = sorted((row for row in rows if getattr(row, "is_closure", False)), key=instant)
    notes = []
    if free:
        by_day = {}
        for row in free:
            by_day.setdefault(timeutils.to_local(row.starts_at).date(), []).append(row)
        periods = []
        for day_rows in by_day.values():
            for entry in list_entries(day_rows):
                teacher = entry.teacher_name if getattr(entry, "show_teacher", False) else ""
                periods.append(_period(entry, ("prioritaire" if entry.is_priority else "", teacher)))
        count = len(free)
        if count == 1:
            start = f"1{NBSP}créneau libre en dehors de vos heures ({look.hours_label}), non affiché"
        else:
            start = f"{count}{NBSP}créneaux libres en dehors de vos heures ({look.hours_label}), non affichés"
        notes.append(f"{start}{NBSP}: {', '.join(periods)}.")
    if closures:
        periods = [
            _period(row, (row.teacher_name if getattr(row, "show_teacher", False) else "",)) for row in closures
        ]
        hours = "" if notes else f" ({look.hours_label})"
        notes.append(f"Heures fermées en dehors de vos heures{hours}, non affichées{NBSP}: {', '.join(periods)}.")
    return notes


def settings_of(user):
    """Ligne AgendaDisplay de l'agent, ou None (affichage d'origine)."""
    if user is None or not getattr(user, "pk", None):
        return None
    return AgendaDisplay.objects.filter(user_id=user.pk).first()


def look_for(user, settings=None):
    """AgendaLook de l'agent : ses réglages s'il en a enregistré, sinon l'affichage d'origine ; avec les couleurs des
    catégories qu'il a choisies pour lui seul (une requête de plus)."""
    if settings is None:
        settings = settings_of(user)
    category_colors = categories.agent_colors(user)
    if settings is None:
        return AgendaLook(AgendaDisplay(), saved=False, category_colors=category_colors)
    return AgendaLook(settings, saved=True, category_colors=category_colors)
