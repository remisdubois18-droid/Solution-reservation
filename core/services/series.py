"""Répétition chaque semaine et décalage « à l'heure de l'horloge » des éléments de l'agenda (version 0.6.0).

Demande du propriétaire : un créneau personnel ou une ouverture peut être répété chaque semaine jusqu'à une date ;
on modifie ou on supprime ensuite une seule occurrence, ou toute la série. Chaque occurrence est une ligne ordinaire
(core.models.PersonalSlot, AvailabilityException) qui porte le même identifiant de série (`series`). Une occurrence
modifiée seule reste dans la série ; « toute la série » vise les occurrences pas encore terminées (les dates passées
restent telles quelles dans l'agenda : c'est son historique).

Les heures sont des heures de Paris (heure de l'horloge) : un créneau du jeudi 10:00 reste à 10:00 après le passage à
l'heure d'été ou d'hiver. Une occurrence dont l'heure n'existe pas ou existe deux fois ce jour-là (nuit du changement
d'heure, toujours un dimanche) n'est pas créée : elle est rendue dans `skipped`, pour que l'agent le sache.

Ce module ne lit ni n'écrit la base : il calcule des instants. Les écritures sont dans personal.py et openings.py.
"""

import datetime as dt
import uuid

from core import timeutils

# Une série couvre au plus un an : au-delà, l'agent la prolonge plus tard (les horaires changent d'une année à l'autre).
MAX_WEEKS = 52


def new_id():
    return uuid.uuid4()


def wall_shift(moment, *, days=0, minutes=0):
    """`moment` décalé de `days` jours et `minutes` minutes à l'heure de l'horloge de Paris (pas en durée réelle).

    Déplacer un créneau de 10:00 d'une semaine donne 10:00, même si un changement d'heure a eu lieu entre-temps.
    """
    local = timeutils.to_local(moment).replace(tzinfo=None) + dt.timedelta(days=days, minutes=minutes)
    return timeutils.aware(local.date(), local.time())


def wall_delta(before, after):
    """(jours, minutes) entre deux instants, lus à l'heure de l'horloge de Paris (inverse de wall_shift)."""
    old = timeutils.to_local(before).replace(tzinfo=None)
    new = timeutils.to_local(after).replace(tzinfo=None)
    days = (new.date() - old.date()).days
    minutes = (new.hour * 60 + new.minute) - (old.hour * 60 + old.minute)
    return days, minutes


def in_clock_change(moment_day, moment_time):
    """Vrai si cette heure de Paris n'existe pas ou existe deux fois ce jour-là (nuit du changement d'heure)."""
    return bool(timeutils.clock_change(moment_day, moment_time))


def latest_until(first_day):
    """Dernier jour accepté pour « jusqu'au » : un an après la première occurrence."""
    return first_day + dt.timedelta(weeks=MAX_WEEKS)


def weekly_ranges(starts_at, ends_at, until):
    """Occurrences d'un élément répété chaque semaine, la première comprise, jusqu'au jour `until` inclus.

    Renvoie (plages, jours sautés) : plages = [(début, fin)] aux mêmes heures de Paris chaque semaine ; jours sautés =
    dates où l'heure de début ou de fin tombe dans le changement d'heure (l'occurrence n'est pas créée).
    """
    start, end = timeutils.to_local(starts_at), timeutils.to_local(ends_at)
    span_days = (end.date() - start.date()).days
    ranges, skipped = [(starts_at, ends_at)], []
    for week in range(1, MAX_WEEKS + 1):
        day = start.date() + dt.timedelta(weeks=week)
        if day > until:
            break
        end_day = day + dt.timedelta(days=span_days)
        if in_clock_change(day, start.time()) or in_clock_change(end_day, end.time()):
            skipped.append(day)
            continue
        ranges.append((timeutils.aware(day, start.time()), timeutils.aware(end_day, end.time())))
    return ranges, skipped


def series_moment(occurrence_start, occurrence_end, *, days, start_time, end_time, span_days=0):
    """Nouvelles heures d'UNE occurrence quand on modifie toute la série : son jour décalé de `days` jours, aux heures
    de Paris `start_time` et `end_time` (fin `span_days` jours après le début). None si l'une de ces heures tombe dans
    le changement d'heure ce jour-là (l'occurrence garde alors ses heures, et l'agent en est prévenu)."""
    day = timeutils.to_local(occurrence_start).date() + dt.timedelta(days=days)
    end_day = day + dt.timedelta(days=span_days)
    if in_clock_change(day, start_time) or in_clock_change(end_day, end_time):
        return None
    return timeutils.aware(day, start_time), timeutils.aware(end_day, end_time)


def utc(moment):
    """Instant en UTC, pour comparer : deux datetimes du même fuseau se comparent à l'heure murale en Python."""
    return moment.astimezone(dt.timezone.utc)
