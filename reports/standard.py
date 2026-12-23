"""Rapports standard : un tableau lisible par rapport, construit à partir de reports/queries.py.

Chaque fonction `report_…` reçoit un `ReportContext` (période, périmètre de l'agent, regroupement) et
renvoie un `ReportResult` (chiffres clés + tableaux). Le registre `STANDARD_REPORTS` en bas de fichier
décrit la liste affichée sur la page « Rapports » : ajouter un rapport = écrire une fonction et une ligne.
"""

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass

from core.models import Teacher
from reports import confirmations, dimensions, queries
from reports.tables import (
    DAY,
    HOURS,
    INT,
    PERCENT,
    TEXT,
    Column,
    Kpi,
    ReportResult,
    Table,
    format_decimal,
    format_int,
    percent,
)

NBSP = "\u00a0"

GROUPINGS = [("day", "Par jour"), ("week", "Par semaine"), ("month", "Par mois")]
GROUPING_NAMES = {"day": "jour", "week": "semaine", "month": "mois"}

COMMON_DEFINITION = (
    "Un rendez-vous est rattaché au jour de son début (heure de Paris). Les rendez-vous annulés ne sont pas "
    "comptés\u00a0: ils figurent dans le rapport «\u00a0Annulations\u00a0». "
    "Un rendez-vous déplacé n'est compté qu'une fois, à sa date actuelle."
)
STATUS_DEFINITION = (
    "«\u00a0À venir\u00a0»\u00a0: rendez-vous futur confirmé. "
    "«\u00a0À renseigner\u00a0»\u00a0: rendez-vous commencé dont la présence n'a pas encore été saisie. "
    "Le taux de présence est le nombre de rendez-vous où l'élève est venu, divisé par la somme des venus et des "
    "absents\u00a0; les rendez-vous à venir ou à renseigner n'y entrent pas."
)


@dataclass
class ReportContext:
    """Ce dont un rapport a besoin : période et périmètre (filters), instant présent, regroupement choisi."""

    filters: queries.Filters
    now: dt.datetime
    grouping: str = "day"


@dataclass(frozen=True)
class StandardReport:
    slug: str
    title: str
    summary: str  # une phrase, affichée sur la page d'accueil des rapports
    definition: tuple  # paragraphes affichés en tête du rapport
    build: Callable  # fonction (ReportContext) -> ReportResult
    # Durée maximale de la période en jours (None = dix ans) : le rapport « Remplissage » est plus coûteux.
    max_days: int | None = None
    uses_grouping: bool = False


# ---------------------------------------------------------------------------
# Éléments communs
# ---------------------------------------------------------------------------


def _count_columns(first_label, first_kind=TEXT):
    return [
        Column("label", first_label, first_kind),
        Column("total", "Rendez-vous", INT, bar=True),
        Column("upcoming", "À venir"),
        Column("unrecorded", "À renseigner"),
        Column("attended", "Venus"),
        Column("absent", "Absents"),
        Column("hours", "Durée totale (h)", HOURS),
        Column("rate", "Taux de présence", PERCENT),
    ]


def _data_row(label, counts):
    row = {name: counts[name] for name in ("total", "upcoming", "unrecorded", "attended", "absent", "hours")}
    row["label"] = label
    row["rate"] = percent(counts["attended"], counts["attended"] + counts["absent"])
    return row


def _zero_counts():
    return {"total": 0, "upcoming": 0, "unrecorded": 0, "attended": 0, "absent": 0, "cancelled": 0, "hours": 0.0}


def _count_table(caption, first_label, rows, first_kind=TEXT):
    """Tableau « rendez-vous / statuts / durée / présence » avec sa ligne de total.

    `rows` : dictionnaires contenant « label » et les compteurs de queries.aggregate.
    """
    total = _data_row("Total", queries.sum_rows(rows) if rows else _zero_counts())
    return Table(caption, _count_columns(first_label, first_kind), [_data_row(r["label"], r) for r in rows], total)


def _percent_text(rate):
    """« 66,7 % » (espace insécable avant le signe), ou « — » quand le taux n'est pas calculable."""
    return "—" if rate is None else f"{format_decimal(rate, 1)}{NBSP}%"


def _rate_text(counts):
    return _percent_text(percent(counts["attended"], counts["attended"] + counts["absent"]))


def _scope_note(ctx, *, by_day_or_week=False, all_statuses=False):
    filters = ctx.filters
    if not filters.teacher_ids:
        return ["Aucun professeur ne fait partie de vos agendas\u00a0: aucun chiffre n'est disponible."]
    return queries.anonymized_notes(
        filters, ctx.now, by_day_or_week=by_day_or_week, all_statuses=all_statuses
    )


def _aggregate(ctx, dimension_keys):
    queryset = queries.filtered_bookings(ctx.filters, ctx.now)
    return queries.aggregate(queryset, dimension_keys, ctx.now)


# ---------------------------------------------------------------------------
# Rapports
# ---------------------------------------------------------------------------


def report_period(ctx):
    """Rendez-vous par jour, semaine ou mois, périodes vides comprises."""
    grouping = ctx.grouping
    by_start = {row["keys"][0]: row for row in _aggregate(ctx, [grouping])}
    rows = []
    for start in queries.period_starts(grouping, ctx.filters.first_day, ctx.filters.last_day):
        counts = by_start.get(start, _zero_counts())
        if grouping == "day":
            label = start
        elif grouping == "week":
            label = dimensions.week_label(start)
        else:
            label = dimensions.month_label(start)
        rows.append({**counts, "label": label})
    name = GROUPING_NAMES[grouping]
    table = _count_table(f"Rendez-vous par {name}", name.capitalize(), rows, DAY if grouping == "day" else TEXT)
    notes = _scope_note(ctx, by_day_or_week=grouping in ("day", "week"))
    first = ctx.filters.first_day
    if (grouping == "week" and first.weekday() != 0) or (grouping == "month" and first.day != 1):
        notes.append("La première période est partielle\u00a0: seuls les jours de la période choisie sont comptés.")
    return ReportResult(tables=[table], notes=notes)


def report_teachers(ctx):
    """Un tableau par professeur du périmètre (les professeurs inactifs sans rendez-vous sont omis)."""
    by_teacher = {row["keys"][0]: row for row in _aggregate(ctx, ["teacher"])}
    rows = []
    for teacher in Teacher.objects.filter(id__in=ctx.filters.teacher_ids):
        counts = by_teacher.get(teacher.id)
        if counts is None and not teacher.active:
            continue
        rows.append({**(counts or _zero_counts()), "label": teacher.display_name})
    table = _count_table("Rendez-vous par professeur", "Professeur", rows)
    return ReportResult(tables=[table], notes=_scope_note(ctx))


def _report_by_text(ctx, key, first_label, caption):
    rows = []
    for row in _aggregate(ctx, [key]):
        label = dimensions.label_of(key, row["keys"][0], {})
        rows.append({**row, "label": label})
    # Les plus fréquents d'abord ; à égalité, ordre alphabétique.
    rows.sort(key=lambda row: (-row["total"], dimensions.collation_key(row["label"])))
    return ReportResult(tables=[_count_table(caption, first_label, rows)], notes=_scope_note(ctx))


def report_instruments(ctx):
    return _report_by_text(ctx, "instrument", "Instrument", "Rendez-vous par instrument")


def report_attendance(ctx):
    """Venus, absents, à renseigner, par professeur."""
    rows_by_teacher = {row["keys"][0]: row for row in _aggregate(ctx, ["teacher"])}
    total = queries.sum_rows(rows_by_teacher.values())

    rows = []
    for teacher in Teacher.objects.filter(id__in=ctx.filters.teacher_ids):
        counts = rows_by_teacher.get(teacher.id)
        if counts is None or not (counts["attended"] + counts["absent"] + counts["unrecorded"]):
            continue
        rows.append(
            {
                "label": teacher.display_name,
                "unrecorded": counts["unrecorded"],
                "attended": counts["attended"],
                "absent": counts["absent"],
                "rate": percent(counts["attended"], counts["attended"] + counts["absent"]),
            }
        )
    columns = [
        Column("label", "Professeur", TEXT),
        Column("unrecorded", "À renseigner"),
        Column("attended", "Venus"),
        Column("absent", "Absents"),
        Column("rate", "Taux de présence", PERCENT, bar=True),
    ]
    total_row = {
        "label": "Total",
        "unrecorded": total["unrecorded"],
        "attended": total["attended"],
        "absent": total["absent"],
        "rate": percent(total["attended"], total["attended"] + total["absent"]),
    }
    table = Table("Présence par professeur", columns, rows, total_row, bar_max=100)
    kpis = [
        Kpi("Taux de présence", _rate_text(total), "Venus ÷ (venus + absents)", featured=True),
        Kpi("Venus", format_int(total["attended"]), "Présence constatée", "green-text"),
        Kpi("Absents", format_int(total["absent"]), "Absence constatée", "red-text"),
        Kpi("À renseigner", format_int(total["unrecorded"]), "Passés sans présence saisie"),
    ]
    return ReportResult(kpis=kpis, tables=[table], notes=_scope_note(ctx))


def report_cancellations(ctx):
    """Annulations : nombre, taux, et qui a annulé (famille, agent, système)."""
    rows_raw = queries.cancellations_by_teacher(ctx.filters, ctx.now)
    names = queries.teacher_names(ctx.filters.teacher_ids)
    ordered = sorted(rows_raw, key=lambda row: dimensions.collation_key(names.get(row["teacher_id"], "")))

    def prepared(row, label):
        known = row["by_family"] + row["by_staff"] + row["by_system"]
        return {
            "label": label,
            "total": row["total"],
            "cancelled": row["cancelled"],
            "by_family": row["by_family"],
            "by_staff": row["by_staff"],
            "by_system": row["by_system"],
            "unknown": row["cancelled"] - known,
            "rate": percent(row["cancelled"], row["total"]),
        }

    rows = [prepared(row, names.get(row["teacher_id"], "Professeur inconnu")) for row in ordered]
    names_to_sum = ("total", "cancelled", "by_family", "by_staff", "by_system")
    summed = {name: sum(row[name] for row in rows_raw) for name in names_to_sum}
    total_row = prepared(summed, "Total")

    columns = [
        Column("label", "Professeur", TEXT),
        Column("total", "Rendez-vous pris (tous statuts)"),
        Column("cancelled", "Annulés"),
        Column("by_family", "Annulés par la famille"),
        Column("by_staff", "Annulés par un agent"),
        Column("by_system", "Annulés automatiquement"),
    ]
    if total_row["unknown"]:
        columns.append(Column("unknown", "Auteur inconnu"))
    columns.append(Column("rate", "Taux d'annulation", PERCENT, bar=True))
    table = Table("Annulations par professeur", columns, rows, total_row, bar_max=100)
    kpis = [
        Kpi("Annulés", format_int(total_row["cancelled"]), "Sur la période choisie", featured=True),
        Kpi("Rendez-vous pris", format_int(total_row["total"]), "Annulés compris"),
        Kpi("Taux d'annulation", _percent_text(total_row["rate"]), "Annulés ÷ rendez-vous pris"),
        Kpi("Annulés par la famille", format_int(total_row["by_family"]), "Depuis le lien personnel"),
        Kpi("Annulés par un agent", format_int(total_row["by_staff"]), "Depuis l'espace agents"),
    ]
    return ReportResult(kpis=kpis, tables=[table], notes=_scope_note(ctx, all_statuses=True))


def report_occupancy(ctx):
    """Remplissage : rendez-vous pris / créneaux proposés, par professeur puis par semaine."""
    detail = queries.occupancy_rows(ctx.filters, ctx.now)

    summary = {}
    for row in detail:
        entry = summary.setdefault(row["teacher_id"], {"label": row["teacher"], "offered": 0, "booked": 0})
        entry["offered"] += row["offered"]
        entry["booked"] += row["booked"]
    summary_rows = []
    for entry in sorted(summary.values(), key=lambda e: dimensions.collation_key(e["label"])):
        entry["rate"] = percent(entry["booked"], entry["offered"])
        summary_rows.append(entry)
    offered = sum(row["offered"] for row in summary_rows)
    booked = sum(row["booked"] for row in summary_rows)
    summary_total = {"label": "Total", "offered": offered, "booked": booked, "rate": percent(booked, offered)}

    def columns(first_label):
        return [
            Column("label", first_label, TEXT),
            Column("offered", "Créneaux proposés"),
            Column("booked", "Rendez-vous pris"),
            Column("rate", "Taux de remplissage", PERCENT, bar=True),
        ]

    summary_table = Table("Remplissage par professeur", columns("Professeur"), summary_rows, summary_total, bar_max=100)

    detail_columns = [
        Column("week", "Semaine", TEXT),
        Column("label", "Professeur", TEXT),
        Column("offered", "Créneaux proposés"),
        Column("booked", "Rendez-vous pris"),
        Column("rate", "Taux de remplissage", PERCENT, bar=True),
    ]
    detail_rows = [
        {
            "week": dimensions.week_label(row["week"]),
            "label": row["teacher"],
            "offered": row["offered"],
            "booked": row["booked"],
            "rate": percent(row["booked"], row["offered"]),
        }
        for row in detail
    ]
    detail_total = {**summary_total, "week": "Total", "label": ""}
    detail_table = Table(
        "Remplissage par professeur et par semaine", detail_columns, detail_rows, detail_total, bar_max=100
    )
    kpis = [
        Kpi(
            "Taux de remplissage",
            _percent_text(summary_total["rate"]),
            "Rendez-vous pris ÷ créneaux proposés",
            featured=True,
        ),
        Kpi("Rendez-vous pris", format_int(booked), "Hors annulés"),
        Kpi("Créneaux proposés", format_int(offered), "Libres + pris, selon les horaires"),
    ]
    return ReportResult(kpis=kpis, tables=[summary_table, detail_table], export_index=1, notes=_scope_note(ctx))


# ---------------------------------------------------------------------------
# Registre
# ---------------------------------------------------------------------------

STANDARD_REPORTS = [
    StandardReport(
        "periode",
        "Rendez-vous par période",
        "Le nombre de rendez-vous par jour, par semaine ou par mois.",
        (COMMON_DEFINITION, STATUS_DEFINITION),
        report_period,
        max_days=3660,
        uses_grouping=True,
    ),
    StandardReport(
        "professeurs",
        "Par professeur",
        "Les rendez-vous, la durée et la présence de chaque professeur.",
        (COMMON_DEFINITION, STATUS_DEFINITION),
        report_teachers,
    ),
    StandardReport(
        "instruments",
        "Par instrument",
        "Les instruments les plus demandés.",
        (COMMON_DEFINITION, STATUS_DEFINITION),
        report_instruments,
    ),
    StandardReport(
        "presence",
        "Présence",
        "Élèves venus, absences et présences restant à renseigner.",
        (COMMON_DEFINITION, STATUS_DEFINITION),
        report_attendance,
    ),
    StandardReport(
        "annulations",
        "Annulations",
        "Nombre et taux d'annulation, et qui a annulé.",
        (
            "Ce rapport compte tous les rendez-vous pris sur la période, annulés compris, "
            "rattachés au jour de leur début (heure de Paris). Taux d'annulation = annulés ÷ rendez-vous pris.",
            "L'auteur d'une annulation est la famille (par son lien personnel), un agent, ou le système "
            "(annulation automatique).",
        ),
        report_cancellations,
    ),
    StandardReport(
        "remplissage",
        "Remplissage",
        "Les créneaux proposés selon les horaires, et la part déjà réservée.",
        (
            COMMON_DEFINITION,
            "Créneaux proposés = créneaux encore libres selon les horaires de chaque professeur (créneaux "
            "ponctuels, créneaux prioritaires et fermetures compris) + rendez-vous déjà pris. Il s'agit d'une "
            "approximation\u00a0: les "
            "horaires utilisés sont ceux d'aujourd'hui, appliqués aussi aux semaines passées, et un rendez-vous "
            "saisi hors des horaires habituels compte comme un créneau proposé. "
            "Les semaines sont du lundi au dimanche.",
        ),
        report_occupancy,
        max_days=366,
    ),
    StandardReport(
        "confirmations",
        "Confirmation par e-mail",
        "Les réservations en ligne confirmées, non confirmées à temps ou en attente, et le taux de confirmation.",
        confirmations.DEFINITION,
        confirmations.report_confirmations,
    ),
]

BY_SLUG = {report.slug: report for report in STANDARD_REPORTS}

# Rapports standard qui n'existent plus : leur adresse (favori) ramène à l'accueil des rapports avec ce message.
RETIRED_REPORTS = {
    "classes": (
        "Le rapport «\u00a0Par classe\u00a0» n'existe plus\u00a0: la classe n'est plus demandée lors de la "
        "réservation. Les classes saisies pour les anciens rendez-vous restent dans l'export complet des données."
    ),
}


def overview(filters, now):
    """Chiffres clés de la page d'accueil : une requête pour les compteurs, une pour les annulés."""
    counts = queries.aggregate(queries.filtered_bookings(filters, now), [], now)[0]
    cancelled = queries.filtered_bookings(filters, now, all_statuses=True).filter(status="cancelled").count()
    return [
        Kpi("Rendez-vous", format_int(counts["total"]), "Hors annulés", featured=True),
        Kpi("Venus", format_int(counts["attended"]), "Présence constatée", "green-text"),
        Kpi("Absents", format_int(counts["absent"]), "Absence constatée", "red-text"),
        Kpi("Annulés", format_int(cancelled), "Rendez-vous annulés"),
        Kpi("À renseigner", format_int(counts["unrecorded"]), "Passés sans présence saisie"),
        Kpi("Taux de présence", _rate_text(counts), "Venus ÷ (venus + absents)"),
    ]
