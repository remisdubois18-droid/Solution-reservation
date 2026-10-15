"""Calcul des créneaux libres d'un professeur.

Règles :
- les plages viennent des horaires hebdomadaires et des ouvertures ponctuelles ;
- chaque plage est découpée en créneaux consécutifs de la durée demandée
  (par défaut, la durée du professeur), à partir du début de la plage ;
- un créneau est retiré s'il chevauche une fermeture ou un rendez-vous actif,
  s'il commence dans le passé ou au-delà de l'horizon de réservation.
"""

import datetime as dt
from dataclasses import dataclass

from core import timeutils
from core.models import AvailabilityException, Booking, SiteSettings, WeeklyAvailability


@dataclass(frozen=True)
class Slot:
    starts_at: dt.datetime
    ends_at: dt.datetime

    @property
    def duration(self):
        return int((self.ends_at - self.starts_at).total_seconds() // 60)

    @property
    def start_label(self):
        return timeutils.format_time(self.starts_at)

    @property
    def end_label(self):
        return timeutils.format_time(self.ends_at)

    @property
    def iso(self):
        return self.starts_at.isoformat()


def _overlaps(start, end, other_start, other_end):
    return start < other_end and other_start < end


def free_slots_by_day(
    teacher,
    first_day,
    last_day,
    *,
    duration=None,
    now=None,
    exclude_booking_id=None,
    enforce_horizon=True,
    settings=None,
):
    """Créneaux libres de first_day à last_day inclus : {date: [Slot, …]}.

    Toutes les données nécessaires sont chargées en trois requêtes.
    """
    now = now or timeutils.now()
    duration = duration or teacher.default_duration
    settings = settings or SiteSettings.load()
    step = dt.timedelta(minutes=duration)

    range_start, _ = timeutils.day_bounds(first_day)
    _, range_end = timeutils.day_bounds(last_day)

    rules = list(
        WeeklyAvailability.objects.filter(teacher=teacher).order_by("weekday", "start_time")
    )
    exceptions = list(
        AvailabilityException.objects.filter(
            teacher=teacher, starts_at__lt=range_end, ends_at__gt=range_start
        )
    )
    busy = list(
        Booking.objects.filter(teacher=teacher, starts_at__lt=range_end, ends_at__gt=range_start)
        .exclude(status=Booking.Status.CANCELLED)
        .exclude(pk=exclude_booking_id)
        .values_list("starts_at", "ends_at")
    )
    closures = [(e.starts_at, e.ends_at) for e in exceptions if e.kind == AvailabilityException.Kind.CLOSED]
    openings = [(e.starts_at, e.ends_at) for e in exceptions if e.kind == AvailabilityException.Kind.OPEN]

    horizon_day = timeutils.local_today(now) + dt.timedelta(days=settings.booking_horizon_days)

    result = {}
    day = first_day
    while day <= last_day:
        day_start, day_end = timeutils.day_bounds(day)
        ranges = []
        for rule in rules:
            if rule.weekday != day.weekday():
                continue
            if rule.valid_from and day < rule.valid_from:
                continue
            if rule.valid_until and day > rule.valid_until:
                continue
            ranges.append((timeutils.aware(day, rule.start_time), timeutils.aware(day, rule.end_time)))
        for start, end in openings:
            if _overlaps(start, end, day_start, day_end):
                ranges.append((max(start, day_start), min(end, day_end)))

        seen = set()
        slots = []
        if not (enforce_horizon and day > horizon_day):
            for start, end in sorted(ranges):
                cursor = start
                while cursor + step <= end:
                    candidate_end = cursor + step
                    if (
                        cursor not in seen
                        and cursor > now
                        and not any(_overlaps(cursor, candidate_end, s, e) for s, e in closures)
                        and not any(_overlaps(cursor, candidate_end, s, e) for s, e in busy)
                    ):
                        seen.add(cursor)
                        slots.append(Slot(cursor, candidate_end))
                    cursor = candidate_end
        result[day] = sorted(slots, key=lambda slot: slot.starts_at)
        day += dt.timedelta(days=1)
    return result


def free_slots(teacher, day, **kwargs):
    return free_slots_by_day(teacher, day, day, **kwargs)[day]


def find_slot(teacher, starts_at, *, duration=None, **kwargs):
    """Renvoie le créneau libre commençant exactement à starts_at, ou None."""
    day = timeutils.to_local(starts_at).date()
    for slot in free_slots(teacher, day, duration=duration, **kwargs):
        if slot.starts_at == starts_at:
            return slot
    return None
