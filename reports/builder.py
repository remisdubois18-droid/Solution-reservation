"""Générateur de rapports : validation STRICTE de la configuration, puis exécution.

Une configuration est un dictionnaire JSON (c'est aussi ce qu'on enregistre dans SavedReport.config) :

    {
      "version": 1,
      "dimensions": ["month", "teacher"],              # 1 ou 2 regroupements (liste blanche)
      "measure": "count",                              # count | hours | presence_rate | cancel_rate
      "period": {"preset": "last_30_days"},            # ou "custom", avec "from" et "to" (AAAA-MM-JJ)
      "filters": {"teachers": [1, 2], "instruments": ["Violon"], "statuses": []},
      "sort": "dimension",                             # dimension | value
      "direction": "asc"                               # asc | desc
    }

SÉCURITÉ
- `validate_config` accepte uniquement les clés et valeurs ci-dessus : une configuration altérée
  (clé inconnue, type inattendu, valeur hors liste blanche) est REFUSÉE, jamais interprétée.
- Les regroupements sont des clés du dictionnaire reports.dimensions.DIMENSIONS : l'expression de base de
  données est celle du code, jamais une chaîne venue de la configuration.
- À l'exécution, le périmètre est celui de l'agent QUI OUVRE le rapport (core.permissions) : une
  configuration partagée ne donne jamais accès à plus que ce que l'ouvrant peut voir.

CLASSE : elle n'est plus demandée lors de la réservation. Un rapport enregistré avant pouvait regrouper par classe
(« class ») ou filtrer sur les classes (« classes ») : il s'ouvre encore. `retire_class` enlève ces choix (la
validation l'applique d'abord) et donne les phrases qui le disent à l'agent ; la configuration enregistrée n'est pas
modifiée tant que son auteur ne la met pas à jour.
"""

import dataclasses
import datetime as dt
import re

from core import permissions, timeutils
from reports import dimensions, periods, queries
from reports.dimensions import DIMENSIONS, STATUS_LABELS, STATUS_ORDER
from reports.tables import DAY, HOURS, INT, PERCENT, TEXT, Column, Table, format_int, percent

VERSION = 1
MAX_DAYS = 3660  # dix ans
MAX_LIST_ITEMS = 100
MAX_TEXT_LENGTH = 80

MEASURES = {
    "count": "Nombre de rendez-vous",
    "hours": "Durée totale (heures)",
    "presence_rate": "Taux de présence",
    "cancel_rate": "Taux d'annulation",
}
SORTS = {"dimension": "Ordre naturel (dates, alphabétique)", "value": "Valeur de la mesure"}
DIRECTIONS = {"asc": "Croissant", "desc": "Décroissant"}
STATUS_CHOICES = [(key, STATUS_LABELS[key]) for key in STATUS_ORDER]
PERIOD_CHOICES = [*periods.PRESETS, ("custom", "Dates précises")]

DEFAULT_CONFIG = {
    "version": VERSION,
    "dimensions": ["month"],
    "measure": "count",
    "period": {"preset": "last_30_days"},
    "filters": {"teachers": [], "instruments": [], "statuses": []},
    "sort": "dimension",
    "direction": "asc",
}

_TOP_KEYS = {"version", "dimensions", "measure", "period", "filters", "sort", "direction"}
_FILTER_KEYS = {"teachers", "instruments", "statuses"}
_DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")


class ConfigError(ValueError):
    """Configuration refusée. `message` est affichable tel quel ; `field` désigne la rubrique en cause."""

    def __init__(self, message, field=None):
        super().__init__(message)
        self.message = message
        self.field = field


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_date(value, field_name):
    if not isinstance(value, str) or not _DATE_PATTERN.fullmatch(value):
        raise ConfigError("Les dates doivent être au format AAAA-MM-JJ.", field_name)
    try:
        day = dt.date.fromisoformat(value)
    except ValueError:
        raise ConfigError("Cette date n'existe pas.", field_name) from None
    if not 2000 <= day.year <= 2100:
        raise ConfigError("Cette date est hors de la plage acceptée (2000 à 2100).", field_name)
    return day


def _string_list(value, label):
    if not isinstance(value, list) or len(value) > MAX_LIST_ITEMS:
        raise ConfigError(f"Filtre «\u00a0{label}\u00a0» invalide.")
    result = []
    for item in value:
        if not isinstance(item, str) or not item or len(item) > MAX_TEXT_LENGTH or any(ord(c) < 32 for c in item):
            raise ConfigError(f"Filtre «\u00a0{label}\u00a0» invalide.")
        if item not in result:
            result.append(item)
    return result


# Anciens choix liés à la classe (voir l'en-tête).
RETIRED_DIMENSION = "class"
RETIRED_FILTER = "classes"
CLASS_NOT_ASKED = "La classe n'est plus demandée lors de la réservation"


def retired_grouping_note(kept):
    """Phrase affichée quand le regroupement par classe est retiré ; `kept` : regroupements qui restent."""
    labels = " et par ".join(DIMENSIONS[key].label.lower() for key in kept if key in DIMENSIONS)
    return f"{CLASS_NOT_ASKED}\u00a0: le regroupement par classe est retiré de ce rapport, regroupé par {labels}."


def retired_filter_note(names):
    """Phrase affichée quand le filtre sur les classes est retiré ; `names` : classes qui étaient choisies."""
    # Au plus dix noms, de 80 caractères au plus (même borne que les filtres) : une adresse altérée reste lisible.
    shown = ", ".join(str(name)[:MAX_TEXT_LENGTH] for name in names[:10]) + (", …" if len(names) > 10 else "")
    return (
        f"{CLASS_NOT_ASKED}\u00a0: le filtre sur les classes ({shown}) est retiré de ce rapport, qui compte "
        "les rendez-vous de toutes les classes."
    )


def retire_class(raw):
    """(configuration sans regroupement ni filtre de classe, phrases à afficher). Ne modifie pas `raw`.

    Sans regroupement restant, le rapport est regroupé par mois (comme un nouveau rapport). Une configuration
    illisible est rendue telle quelle : validate_config la refusera.
    """
    if not isinstance(raw, dict):
        return raw, []
    config = dict(raw)
    notes = []
    chosen = raw.get("dimensions")
    if isinstance(chosen, list) and RETIRED_DIMENSION in chosen:
        kept = [key for key in chosen if key != RETIRED_DIMENSION] or list(DEFAULT_CONFIG["dimensions"])
        config["dimensions"] = kept
        notes.append(retired_grouping_note(kept))
    filters = raw.get("filters")
    if isinstance(filters, dict) and RETIRED_FILTER in filters:
        filters = dict(filters)
        removed = filters.pop(RETIRED_FILTER)
        config["filters"] = filters
        if isinstance(removed, list) and removed:
            notes.append(retired_filter_note(removed))
    return config, notes


def validate_config(raw):
    """Renvoie la configuration normalisée, ou lève ConfigError. Ne fait aucun accès à la base.

    Les anciens choix liés à la classe sont d'abord retirés (retire_class) : un rapport enregistré avant s'ouvre.
    """
    raw, _notes = retire_class(raw)
    if not isinstance(raw, dict):
        raise ConfigError("La configuration du rapport est illisible.")
    if set(raw) - _TOP_KEYS:
        raise ConfigError("La configuration du rapport contient des éléments inconnus.")
    if raw.get("version") != VERSION or not _is_int(raw.get("version")):
        raise ConfigError("Ce rapport a été enregistré dans un format qui n'est plus pris en charge.")

    # Regroupements : 1 ou 2, tous différents, au plus un regroupement par date.
    chosen = raw.get("dimensions")
    if not isinstance(chosen, list) or not 1 <= len(chosen) <= 2:
        raise ConfigError("Choisissez un ou deux regroupements.", "dimensions")
    if any(not isinstance(key, str) or key not in DIMENSIONS for key in chosen):
        raise ConfigError("Ce regroupement n'existe pas.", "dimensions")
    if len(set(chosen)) != len(chosen):
        raise ConfigError("Les deux regroupements doivent être différents.", "dimensions")
    if sum(DIMENSIONS[key].is_time for key in chosen) > 1:
        raise ConfigError("Choisissez au plus un regroupement par date (jour, semaine ou mois).", "dimensions")

    measure = raw.get("measure")
    if not isinstance(measure, str) or measure not in MEASURES:
        raise ConfigError("Cette mesure n'existe pas.", "measure")

    period = raw.get("period")
    if not isinstance(period, dict):
        raise ConfigError("La période est invalide.", "period")
    preset = period.get("preset")
    if preset == "custom":
        if set(period) != {"preset", "from", "to"}:
            raise ConfigError("La période est invalide.", "period")
        first = _parse_date(period["from"], "period")
        last = _parse_date(period["to"], "period")
        if first > last:
            raise ConfigError("La date de début doit précéder la date de fin.", "period")
        if (last - first).days + 1 > MAX_DAYS:
            raise ConfigError("La période ne peut pas dépasser dix ans.", "period")
        clean_period = {"preset": "custom", "from": first.isoformat(), "to": last.isoformat()}
    elif isinstance(preset, str) and preset in periods.PRESET_KEYS and set(period) == {"preset"}:
        clean_period = {"preset": preset}
    else:
        raise ConfigError("La période est invalide.", "period")

    filters = raw.get("filters", {})
    if not isinstance(filters, dict) or set(filters) - _FILTER_KEYS:
        raise ConfigError("Les filtres sont invalides.")
    teachers = filters.get("teachers", [])
    if (
        not isinstance(teachers, list)
        or len(teachers) > MAX_LIST_ITEMS
        or any(not _is_int(item) or not 0 < item < 2**31 for item in teachers)
    ):
        raise ConfigError("Filtre «\u00a0professeurs\u00a0» invalide.")
    statuses = filters.get("statuses", [])
    if not isinstance(statuses, list) or any(not isinstance(s, str) or s not in STATUS_ORDER for s in statuses):
        raise ConfigError("Filtre «\u00a0statuts\u00a0» invalide.", "statuses")
    if measure == "cancel_rate" and statuses:
        raise ConfigError(
            "Le taux d'annulation porte sur tous les statuts\u00a0: retirez le filtre sur les statuts.", "statuses"
        )

    sort = raw.get("sort", "dimension")
    direction = raw.get("direction", "asc")
    if not isinstance(sort, str) or sort not in SORTS or not isinstance(direction, str) or direction not in DIRECTIONS:
        raise ConfigError("Le tri est invalide.", "sort")

    return {
        "version": VERSION,
        "dimensions": list(chosen),
        "measure": measure,
        "period": clean_period,
        "filters": {
            "teachers": sorted(set(teachers)),
            "instruments": _string_list(filters.get("instruments", []), "instruments"),
            "statuses": [key for key in STATUS_ORDER if key in statuses],
        },
        "sort": sort,
        "direction": direction,
    }


def resolve_period(config, today):
    """(premier jour, dernier jour) d'une configuration VALIDÉE."""
    period = config["period"]
    if period["preset"] == "custom":
        return dt.date.fromisoformat(period["from"]), dt.date.fromisoformat(period["to"])
    return periods.preset_range(period["preset"], today)


# ---------------------------------------------------------------------------
# Exécution
# ---------------------------------------------------------------------------


@dataclasses.dataclass
class BuilderOutput:
    table: Table
    description: list
    notes: list = dataclasses.field(default_factory=list)
    filters: queries.Filters | None = None


def _value_of(measure, counts):
    if measure == "count":
        return counts["total"]
    if measure == "hours":
        return counts["hours"]
    if measure == "presence_rate":
        return percent(counts["attended"], counts["attended"] + counts["absent"])
    return percent(counts["cancelled"], counts["total"])


def _measure_columns(measure):
    """Colonnes de mesure : la valeur (avec barres) puis les nombres qui l'expliquent."""
    if measure == "count":
        return [Column("value", "Rendez-vous", INT, bar=True)], None
    if measure == "hours":
        return [Column("value", "Durée totale (h)", HOURS, bar=True), Column("total", "Rendez-vous")], None
    if measure == "presence_rate":
        return [
            Column("value", "Taux de présence", PERCENT, bar=True),
            Column("attended", "Venus"),
            Column("absent", "Absents"),
        ], 100
    return [
        Column("value", "Taux d'annulation", PERCENT, bar=True),
        Column("cancelled", "Annulés"),
        Column("total", "Rendez-vous pris"),
    ], 100


def describe(config, filters, teacher_names):
    """Phrases qui rappellent ce que le rapport calcule (affichées au-dessus du tableau)."""
    lines = [
        f"Période\u00a0: du {filters.first_day:%d/%m/%Y} au {filters.last_day:%d/%m/%Y}.",
        f"Mesure\u00a0: {MEASURES[config['measure']]}.",
        "Regroupement\u00a0: " + ", ".join(DIMENSIONS[key].label for key in config["dimensions"]) + ".",
    ]
    if config["filters"]["teachers"]:
        names = sorted(teacher_names.get(i, "") for i in filters.teacher_ids if i in teacher_names)
        lines.append("Professeurs\u00a0: " + (", ".join(n for n in names if n) or "aucun") + ".")
    if filters.instruments:
        lines.append("Instruments\u00a0: " + ", ".join(filters.instruments) + ".")
    if config["measure"] == "cancel_rate":
        lines.append("Statuts\u00a0: tous, annulés compris.")
    elif filters.statuses:
        lines.append("Statuts\u00a0: " + ", ".join(STATUS_LABELS[key] for key in filters.statuses) + ".")
    else:
        lines.append("Statuts\u00a0: tous sauf les rendez-vous annulés.")
    return lines


def run_config(config, user, now=None):
    """Exécute une configuration VALIDÉE avec les droits de `user`. Lève ConfigError si le résultat est trop gros."""
    now = now or timeutils.now()
    visible = permissions.visible_teacher_ids(user)
    wanted = set(config["filters"]["teachers"])
    notes = []
    if wanted:
        allowed = visible & wanted
        if allowed != wanted:
            notes.append(
                "Certains professeurs de ce rapport ne font pas partie de vos agendas\u00a0: "
                "leurs chiffres ne sont pas affichés."
            )
    else:
        allowed = visible
    if not visible:
        notes.append("Aucun professeur ne fait partie de vos agendas\u00a0: aucun chiffre n'est disponible.")

    first, last = resolve_period(config, timeutils.local_today(now))
    filters = queries.Filters(
        first_day=first,
        last_day=last,
        teacher_ids=frozenset(allowed),
        instruments=tuple(config["filters"]["instruments"]),
        statuses=tuple(config["filters"]["statuses"]),
    )
    measure = config["measure"]
    dimension_keys = config["dimensions"]
    queryset = queries.filtered_bookings(filters, now, all_statuses=(measure == "cancel_rate"))
    try:
        groups = queries.aggregate(queryset, dimension_keys, now)
    except queries.TooManyRows:
        raise ConfigError(
            f"Ce rapport comporte plus de {format_int(queries.MAX_GROUPS)} lignes\u00a0: "
            "réduisez la période ou choisissez un regroupement moins fin."
        ) from None

    notes += queries.anonymized_notes(
        filters,
        now,
        by_day_or_week=bool({"day", "week"} & set(dimension_keys)),
        all_statuses=(measure == "cancel_rate"),
    )

    needs_names = "teacher" in dimension_keys or bool(wanted)
    names = queries.teacher_names(filters.teacher_ids) if needs_names else {}
    rows = []
    for group in groups:
        row = {}
        sort_keys = []
        for index, key in enumerate(dimension_keys):
            raw = group["keys"][index]
            label = dimensions.label_of(key, raw, names)
            row[f"d{index}"] = label
            sort_keys.append(dimensions.sort_key_of(key, raw, label))
        for name in ("total", "attended", "absent", "cancelled"):
            row[name] = group[name]
        row["value"] = _value_of(measure, group)
        rows.append((tuple(sort_keys), row))

    rows = _sorted(rows, config["sort"], config["direction"])

    total_counts = queries.sum_rows(groups)
    total = {"d0": "Total", "d1": "", "value": _value_of(measure, total_counts)}
    total.update({name: total_counts[name] for name in ("total", "attended", "absent", "cancelled")})

    measure_columns, bar_max = _measure_columns(measure)
    dimension_columns = [
        Column(f"d{index}", DIMENSIONS[key].label, DAY if key == "day" else TEXT)
        for index, key in enumerate(dimension_keys)
    ]
    table = Table(
        f"{MEASURES[measure]} par " + " et par ".join(DIMENSIONS[key].label.lower() for key in dimension_keys),
        dimension_columns + measure_columns,
        rows,
        total,
        bar_max=bar_max,
    )
    return BuilderOutput(table, describe(config, filters, names), notes, filters)


def _sorted(rows, sort, direction):
    """Trie les lignes ; les valeurs non calculables (« — ») restent toujours à la fin."""
    natural = sorted(rows, key=lambda item: item[0])
    if sort == "value":
        defined = [item for item in natural if item[1]["value"] is not None]
        undefined = [item for item in natural if item[1]["value"] is None]
        defined.sort(key=lambda item: item[1]["value"], reverse=(direction == "desc"))
        ordered = defined + undefined
    else:
        ordered = natural[::-1] if direction == "desc" else natural
    return [row for _, row in ordered]
