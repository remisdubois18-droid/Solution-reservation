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
        # En UTC : deux heures locales du MÊME fuseau se soustraient « à l'heure murale » en Python, ce qui
        # fausse la durée les jours de changement d'heure.
        utc = dt.timezone.utc
        return int((self.ends_at.astimezone(utc) - self.starts_at.astimezone(utc)).total_seconds() // 60)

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


def _by_day(intervals, first_day, last_day):
    """Range chaque intervalle [début, fin) sous chaque jour de Paris qu'il touche : {date: [(début, fin), …]}.

    Pourquoi : un créneau d'une journée ne peut chevaucher qu'un intervalle qui touche cette journée. Comparer chaque
    créneau à TOUS les rendez-vous de la période rendait le calcul quadratique (rapport « Remplissage » sur un an :
    plusieurs secondes de calcul par professeur). Un intervalle de plusieurs jours (fermeture d'une semaine,
    rendez-vous qui passe minuit) est rangé sous chacun de ses jours, bornés à la période demandée.
    Un jour de trop (intervalle qui finit pile à minuit) est sans effet : le chevauchement est toujours vérifié.
    """
    days = {}
    one_day = dt.timedelta(days=1)
    for start, end in intervals:
        day = max(timeutils.to_local(start).date(), first_day)
        last = min(timeutils.to_local(end).date(), last_day)
        while day <= last:
            days.setdefault(day, []).append((start, end))
            day += one_day
    return days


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

    Toutes les données nécessaires sont chargées en trois requêtes. Chaque créneau n'est comparé qu'aux fermetures
    et aux rendez-vous de SA journée (_by_day) : le temps de calcul suit le nombre de jours, pas son carré.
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
    closures = _by_day(
        [(e.starts_at, e.ends_at) for e in exceptions if e.kind == AvailabilityException.Kind.CLOSED],
        first_day,
        last_day,
    )
    openings = _by_day(
        [(e.starts_at, e.ends_at) for e in exceptions if e.kind == AvailabilityException.Kind.OPEN],
        first_day,
        last_day,
    )
    busy = _by_day(busy, first_day, last_day)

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
        for start, end in openings.get(day, ()):
            if _overlaps(start, end, day_start, day_end):
                ranges.append((max(start, day_start), min(end, day_end)))

        day_closures = closures.get(day, ())
        day_busy = busy.get(day, ())
        seen = set()
        slots = []
        if not (enforce_horizon and day > horizon_day):
            for start, end in sorted(ranges):
                # On avance en TEMPS RÉEL (UTC) et non en heure murale : « 02:30 + 30 min » le dernier dimanche
                # de mars n'existe pas, et celui d'octobre existe deux fois. En UTC, chaque créneau dure
                # exactement la durée demandée ; l'heure manquante de mars est sautée, l'heure doublée
                # d'octobre donne deux créneaux distincts (décalages +02:00 puis +01:00).
                cursor = start.astimezone(dt.timezone.utc)
                end = end.astimezone(dt.timezone.utc)
                while cursor + step <= end:
                    candidate_end = cursor + step
                    if (
                        cursor not in seen
                        and cursor > now
                        and not any(_overlaps(cursor, candidate_end, s, e) for s, e in day_closures)
                        and not any(_overlaps(cursor, candidate_end, s, e) for s, e in day_busy)
                    ):
                        seen.add(cursor)
                        # Même instant, exprimé en heure de Paris (affichage, adresses des créneaux).
                        slots.append(Slot(timeutils.to_local(cursor), timeutils.to_local(candidate_end)))
                    cursor = candidate_end
        # Tri sur l'INSTANT (UTC) : entre deux heures du même fuseau, Python compare l'heure murale, et l'heure répétée
        # d'octobre mettait « 02:00 (+01:00) » avant « 02:30 (+02:00) ».
        result[day] = sorted(slots, key=lambda slot: slot.starts_at.astimezone(dt.timezone.utc))
        day += dt.timedelta(days=1)
    return result


def free_slots(teacher, day, **kwargs):
    return free_slots_by_day(teacher, day, day, **kwargs)[day]


def find_slot(teacher, starts_at, *, duration=None, **kwargs):
    """Renvoie le créneau libre commençant exactement à starts_at, ou None."""
    day = timeutils.to_local(starts_at).date()
    wanted = starts_at.astimezone(dt.timezone.utc)
    for slot in free_slots(teacher, day, duration=duration, **kwargs):
        # Comparaison d'INSTANTS (UTC) : « == » entre datetimes de fuseaux différents est toujours faux dans
        # l'heure répétée d'octobre (PEP 495), ce qui rendrait ces créneaux impossibles à réserver.
        if slot.starts_at.astimezone(dt.timezone.utc) == wanted:
            return slot
    return None
