"""Rapport « Confirmation par e-mail » : réservations en ligne soumises à la confirmation, et ce qu'elles sont devenues.

Une réservation en ligne faite quand la confirmation par e-mail est exigée (core/services/confirmation.py) a une
échéance (`Booking.confirm_by`). Tant qu'elle n'est pas confirmée, ce n'est pas un rendez-vous : les autres
rapports ne la comptent pas (reports/queries.filtered_bookings). Elle est comptée ICI, à part :
- confirmées : la famille a cliqué à temps (elles comptent ensuite comme tout rendez-vous dans les autres rapports) ;
- délai dépassé : annulées automatiquement faute de confirmation ;
- annulées avant confirmation : par un agent, une fermeture ou une annulation en masse ;
- en attente : pas encore confirmées, échéance à venir.
Taux de confirmation = confirmées ÷ (confirmées + délai dépassé + annulées avant confirmation) ; les réservations
encore en attente n'y entrent pas.
"""

from django.db.models import Count, Exists, OuterRef, Q

from core import timeutils
from core.models import Booking, BookingEvent
from reports import dimensions, queries
from reports.tables import PERCENT, TEXT, Column, Kpi, ReportResult, Table, format_decimal, format_int, percent

NBSP = "\u00a0"

DEFINITION = (
    "Ce rapport ne compte que les réservations faites en ligne alors que la confirmation par e-mail était exigée "
    "(paramètres de l'administration), rattachées au jour de leur début (heure de Paris). Une réservation non "
    "confirmée n'est pas un rendez-vous\u00a0: elle n'apparaît dans aucun autre rapport.",
    "Taux de confirmation = confirmées ÷ (confirmées + délai dépassé + annulées avant confirmation)\u00a0; les "
    "réservations encore en attente n'y entrent pas.",
)

COUNTERS = ("total", "confirmed", "expired", "cancelled", "pending")


def confirmation_rows(filters):
    """Pour chaque professeur : réservations soumises à la confirmation et ce qu'elles sont devenues (une requête)."""
    start, _ = timeutils.day_bounds(filters.first_day)
    _, end = timeutils.day_bounds(filters.last_day)
    expired_event = BookingEvent.objects.filter(booking=OuterRef("pk"), action=BookingEvent.Action.EXPIRED)
    never_confirmed = Q(confirmed_at__isnull=True, status=Booking.Status.CANCELLED)
    rows = (
        Booking.objects.filter(
            teacher_id__in=filters.teacher_ids, starts_at__gte=start, starts_at__lt=end, confirm_by__isnull=False
        )
        .annotate(was_expired=Exists(expired_event))
        .order_by()
        .values("teacher_id")
        .annotate(
            total=Count("id"),
            confirmed=Count("id", filter=Q(confirmed_at__isnull=False)),
            expired=Count("id", filter=never_confirmed & Q(was_expired=True)),
            cancelled=Count("id", filter=never_confirmed & Q(was_expired=False)),
            # « En attente » : réservations et demandes prioritaires qui attendent encore la confirmation.
            pending=Count("id", filter=Q(status__in=Booking.AWAITING_STATUSES)),
        )
    )
    return list(rows)


def _rate(row):
    return percent(row["confirmed"], row["confirmed"] + row["expired"] + row["cancelled"])


def report_confirmations(ctx):
    raw = confirmation_rows(ctx.filters)
    names = queries.teacher_names(ctx.filters.teacher_ids)
    ordered = sorted(raw, key=lambda row: dimensions.collation_key(names.get(row["teacher_id"], "")))
    rows = [
        {**{name: row[name] for name in COUNTERS}, "label": names.get(row["teacher_id"], ""), "rate": _rate(row)}
        for row in ordered
    ]
    summed = {name: sum(row[name] for row in raw) for name in COUNTERS}
    total_row = {**summed, "label": "Total", "rate": _rate(summed)}
    columns = [
        Column("label", "Professeur", TEXT),
        Column("total", "Réservations soumises à confirmation"),
        Column("confirmed", "Confirmées"),
        Column("expired", "Délai dépassé"),
        Column("cancelled", "Annulées avant confirmation"),
        Column("pending", "En attente"),
        Column("rate", "Taux de confirmation", PERCENT, bar=True),
    ]
    table = Table("Confirmation par e-mail, par professeur", columns, rows, total_row, bar_max=100)
    rate = total_row["rate"]
    kpis = [
        Kpi(
            "Taux de confirmation",
            "—" if rate is None else f"{format_decimal(rate, 1)}{NBSP}%",
            "Hors réservations encore en attente",
            featured=True,
        ),
        Kpi("Confirmées", format_int(summed["confirmed"]), "La famille a cliqué à temps", "green-text"),
        Kpi("Délai dépassé", format_int(summed["expired"]), "Créneau libéré automatiquement", "red-text"),
        Kpi("En attente", format_int(summed["pending"]), "Échéance pas encore atteinte"),
    ]
    notes = []
    if not ctx.filters.teacher_ids:
        notes.append("Aucun professeur ne fait partie de votre périmètre\u00a0: aucun chiffre n'est disponible.")
    elif not summed["total"]:
        notes.append(
            "Aucune réservation soumise à la confirmation par e-mail sur cette période (la confirmation est peut-être "
            "désactivée dans les paramètres)."
        )
    return ReportResult(kpis=kpis, tables=[table], notes=notes)
