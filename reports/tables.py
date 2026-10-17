"""Tableaux de résultats : une seule structure pour la page, les barres et l'export CSV.

Chaque rapport (standard ou composé dans le générateur) produit un `Table`. Le même objet sert
- à l'affichage : `display_rows()` donne des textes déjà mis en forme à la française, avec la
  largeur des barres (la valeur est TOUJOURS écrite aussi en texte, la barre ne sert qu'à comparer) ;
- à l'export tableur : `csv_header()` et `csv_rows()` donnent des valeurs « machine » (virgule
  décimale, dates JJ/MM/AAAA), voir reports/csvutil.py.

Ainsi les chiffres de la page et ceux du fichier ne peuvent pas diverger.
"""

import datetime as dt
from dataclasses import dataclass, field

from core import timeutils

NBSP = "\u00a0"

# Types de colonnes
TEXT = "text"  # texte libre (en général l'intitulé de la ligne)
INT = "int"  # entier (nombre de rendez-vous…)
HOURS = "hours"  # durée en heures, deux décimales
PERCENT = "percent"  # pourcentage de 0 à 100, une décimale
DAY = "day"  # date (jour)

NUMERIC_KINDS = {INT, HOURS, PERCENT}


def format_int(value):
    """12345 -> « 12 345 » (espace insécable : le nombre ne se coupe pas en fin de ligne)."""
    return f"{value:,}".replace(",", NBSP)


def format_decimal(value, digits):
    """Nombre décimal à la française : virgule décimale, espace entre les milliers."""
    return f"{value:,.{digits}f}".replace(",", NBSP).replace(".", ",")


def percent(part, whole):
    """Pourcentage `part / whole` (0 à 100), ou None quand le total est nul (division impossible)."""
    if not whole:
        return None
    return 100.0 * part / whole


@dataclass
class Column:
    key: str
    label: str
    kind: str = INT
    # True : la colonne porte les barres (une seule colonne par tableau).
    bar: bool = False

    @property
    def numeric(self):
        return self.kind in NUMERIC_KINDS


@dataclass
class Cell:
    """Une case prête à afficher."""

    text: str
    numeric: bool = False
    # Valeur non calculable (ex. taux sans aucun rendez-vous) : affichée « — » avec un texte pour les lecteurs d'écran.
    empty: bool = False
    # Largeur de la barre en pourcentage (texte avec un point décimal) ou None.
    bar_width: str | None = None

    @property
    def bar_class(self):
        """Classe de largeur de la barre, arrondie au pour cent (« bar-w42 », feuille reports.css) : la politique de
        sécurité du contenu refuse les attributs « style » (core.middleware)."""
        if self.bar_width is None:
            return ""
        return f"bar-w{min(100, max(0, round(float(self.bar_width))))}"


@dataclass
class Table:
    """Un tableau : légende, colonnes, lignes (déjà triées par le rapport) et ligne de total facultative."""

    caption: str
    columns: list
    rows: list  # liste de dictionnaires {clé de colonne: valeur brute}
    total: dict | None = None
    # Échelle des barres : None = la plus grande valeur de la colonne ; 100 pour un pourcentage.
    bar_max: float | None = None

    @property
    def is_blank(self):
        """Vrai quand il n'y a rien à montrer : aucune ligne, ou un total dont tous les nombres sont nuls."""
        if not self.rows:
            return True
        if self.total is None:
            return False
        numbers = [v for v in self.total.values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
        return not any(numbers)

    # --- Affichage -------------------------------------------------------------

    def _bar_column(self):
        for column in self.columns:
            if column.bar:
                return column
        return None

    def _scale(self, column):
        if column is None:
            return 0
        if self.bar_max is not None:
            return self.bar_max
        values = [row.get(column.key) for row in self.rows if row.get(column.key) is not None]
        return max(values) if values else 0

    def _format(self, column, value):
        if value is None:
            return Cell("—", numeric=column.numeric, empty=True)
        if column.kind == INT:
            return Cell(format_int(value), numeric=True)
        if column.kind == HOURS:
            return Cell(format_decimal(value, 2), numeric=True)
        if column.kind == PERCENT:
            return Cell(f"{format_decimal(value, 1)}{NBSP}%", numeric=True)
        if column.kind == DAY and isinstance(value, dt.date):
            return Cell(timeutils.format_day(value))
        return Cell(str(value))

    def display_rows(self):
        """Lignes de données : liste de listes de `Cell`, avec les largeurs de barres."""
        bar_column = self._bar_column()
        scale = self._scale(bar_column)
        result = []
        for row in self.rows:
            cells = []
            for column in self.columns:
                cell = self._format(column, row.get(column.key))
                if column is bar_column and row.get(column.key) is not None:
                    width = 0.0 if scale <= 0 else min(100.0, 100.0 * row[column.key] / scale)
                    cell.bar_width = f"{width:.1f}"
                cells.append(cell)
            result.append(cells)
        return result

    def display_total(self):
        if self.total is None:
            return None
        return [self._format(column, self.total.get(column.key)) for column in self.columns]

    # --- Export tableur -----------------------------------------------------------

    def csv_header(self):
        """En-têtes en français ; l'unité est rappelée pour les pourcentages."""
        header = []
        for column in self.columns:
            label = column.label
            if column.kind == PERCENT and not label.endswith(")"):
                label += " (%)"
            header.append(label)
        return header

    def _csv_value(self, column, value):
        if value is None:
            return ""
        if column.kind == DAY:
            return value.strftime("%d/%m/%Y") if isinstance(value, dt.date) else str(value)
        # Même précision que la page ; la virgule décimale est posée par csvutil.
        if column.kind == PERCENT:
            return round(value, 1)
        if column.kind == HOURS:
            return round(value, 2)
        return value

    def csv_rows(self):
        """Lignes de données puis, s'il y en a une, ligne « Total »."""
        rows = [[self._csv_value(column, row.get(column.key)) for column in self.columns] for row in self.rows]
        if self.total is not None:
            rows.append([self._csv_value(column, self.total.get(column.key)) for column in self.columns])
        return rows


@dataclass
class Kpi:
    """Un chiffre clé affiché en carte au-dessus des tableaux."""

    label: str
    value: str
    context: str = ""
    tone: str = ""  # "" | "green-text" | "red-text"
    featured: bool = False


@dataclass
class ReportResult:
    """Ce que produit un rapport : des chiffres clés, un ou plusieurs tableaux, des remarques."""

    kpis: list = field(default_factory=list)
    tables: list = field(default_factory=list)
    # Indice du tableau exporté en CSV (le plus détaillé).
    export_index: int = 0
    notes: list = field(default_factory=list)
    # Message d'erreur affiché à la place des tableaux (ex. trop de lignes).
    error: str = ""

    @property
    def export_table(self):
        return self.tables[self.export_index]

    @property
    def is_empty(self):
        """Vrai quand aucun tableau n'a de chiffre à montrer (le gabarit affiche alors un message)."""
        return all(table.is_blank for table in self.tables)
