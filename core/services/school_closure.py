"""Fermeture de l'établissement (audit du 21/12/2026, MET-02) : une période fermée pour TOUS les professeurs.

Jours fériés, vacances, fermeture exceptionnelle : avant, il fallait saisir la fermeture professeur par professeur, et
les horaires habituels restaient proposés chez ceux qu'on avait oubliés.

Choix retenu : une fermeture de l'établissement est une fermeture ordinaire (AvailabilityException de sorte CLOSED)
pour chaque professeur, toutes reliées par le même identifiant `school_closure`. Le calcul des créneaux, la réservation,
l'agenda et la réouverture d'un créneau n'ont donc rien de nouveau à connaître.

- Un professeur déjà fermé sur toute la période garde sa fermeture : on n'en ajoute pas une seconde (une fermeture de
  l'établissement peut donc être enregistrée de nouveau, sans doublon).
- Un professeur ajouté ensuite reçoit, à sa création, les fermetures de l'établissement en cours ou à venir
  (apply_to_new_teacher).
- Même période qu'une fermeture de l'établissement déjà enregistrée : même identifiant (une ligne dans la liste).
- Les rendez-vous concernés sont montrés avant de valider ; l'agent choisit de les garder ou de les annuler (les
  familles sont alors prévenues), comme pour la fermeture d'un professeur.
- Tous les professeurs sont verrouillés (dans l'ordre de leur identifiant, pour éviter un interblocage) pendant
  l'enregistrement : aucune réservation ne peut se glisser dans la période entre l'aperçu et la confirmation.
"""

import uuid
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Count, Max, Min

from core import timeutils
from core.models import AvailabilityException, Booking, Teacher
from core.services.booking import cancel_in_period, create_closure

Kind = AvailabilityException.Kind

DEFAULT_REASON = "Fermeture de l'établissement"
# Annulations faites ici au plus, en une fois. Au-delà, l'opération (une transaction, un e-mail par rendez-vous)
# risquerait de dépasser le délai d'une page (30 s) en bloquant les réservations de tous les professeurs : l'agent ferme
# sans annuler, puis passe par « Annulation en masse » (lots, plafonds horaires, un récapitulatif par professeur).
MAX_CANCELLATIONS = 100


@dataclass(frozen=True)
class Period:
    starts_at: object
    ends_at: object
    reason: str = ""


@dataclass
class Result:
    # Les rendez-vous concernés ou les professeurs ne sont plus ceux que l'agent a vus : rien d'enregistré.
    changed: bool = False
    affected: list = field(default_factory=list)
    created: int = 0  # fermetures ajoutées
    already_closed: int = 0  # professeurs déjà fermés sur la période (rien d'ajouté)
    cancelled: list = field(default_factory=list)


def affected_bookings(periods, now=None):
    """Rendez-vous à venir (confirmés ou en attente de confirmation) de tous les professeurs pendant les périodes."""
    now = now or timeutils.now()
    found = {}
    for period in periods:
        rows = (
            Booking.objects.select_related("teacher")
            .filter(
                status__in=Booking.UPCOMING_STATUSES,
                starts_at__lt=period.ends_at,
                ends_at__gt=period.starts_at,
                starts_at__gt=now,
            )
        )
        found.update({booking.pk: booking for booking in rows})
    return sorted(found.values(), key=lambda booking: (booking.starts_at, booking.teacher.display_name, booking.pk))


def _covering(teacher_id, period):
    return AvailabilityException.objects.filter(
        teacher_id=teacher_id, kind=Kind.CLOSED, starts_at__lte=period.starts_at, ends_at__gte=period.ends_at
    ).exists()


def _group_of(period):
    """Identifiant d'une fermeture de l'établissement de même période, sinon un nouveau."""
    existing = (
        AvailabilityException.objects.filter(
            kind=Kind.CLOSED, school_closure__isnull=False, starts_at=period.starts_at, ends_at=period.ends_at
        )
        .values_list("school_closure", flat=True)
        .first()
    )
    return existing or uuid.uuid4()


def close_school(periods, *, actor, cancel_bookings, shown_ids=None, shown_teacher_ids=None, now=None):
    """Ferme toutes les périodes pour tous les professeurs. Avec `cancel_bookings`, `shown_ids` est l'ensemble des
    rendez-vous montrés à l'agent : s'il a changé, ou s'il dépasse MAX_CANCELLATIONS, rien n'est enregistré
    (Result.changed). `shown_teacher_ids` : professeurs existants à l'aperçu ; un professeur ajouté depuis n'est jamais
    fermé d'office, l'agent revoit l'aperçu."""
    now = now or timeutils.now()
    result = Result()
    with transaction.atomic():
        teacher_ids = list(Teacher.objects.select_for_update().order_by("pk").values_list("pk", flat=True))
        result.affected = affected_bookings(periods, now)
        other_teachers = shown_teacher_ids is not None and set(teacher_ids) != set(shown_teacher_ids)
        other_bookings = cancel_bookings and {booking.pk for booking in result.affected} != set(shown_ids or ())
        too_many = cancel_bookings and len(result.affected) > MAX_CANCELLATIONS
        if other_teachers or other_bookings or too_many:
            result.changed = True
            return result
        for period in periods:
            reason = period.reason or DEFAULT_REASON
            group = _group_of(period)
            for teacher_id in teacher_ids:
                if _covering(teacher_id, period):
                    result.already_closed += 1
                    if cancel_bookings:
                        result.cancelled += cancel_in_period(
                            teacher_id, period.starts_at, period.ends_at, reason=reason, actor=actor, now=now
                        )
                    continue
                _closure, cancelled = create_closure(
                    teacher_id=teacher_id,
                    starts_at=period.starts_at,
                    ends_at=period.ends_at,
                    reason=reason,
                    actor=actor,
                    cancel_bookings=cancel_bookings,
                    now=now,
                    school_closure=group,
                )
                result.created += 1
                result.cancelled += cancelled
    return result


@dataclass
class Group:
    key: uuid.UUID
    starts_at: object
    ends_at: object
    reason: str
    teachers: int  # professeurs fermés par cette fermeture de l'établissement


def upcoming_groups(now=None):
    """Fermetures de l'établissement en cours ou à venir, dans l'ordre chronologique."""
    now = now or timeutils.now()
    rows = (
        AvailabilityException.objects.filter(kind=Kind.CLOSED, school_closure__isnull=False)
        .values("school_closure")
        .annotate(first=Min("starts_at"), last=Max("ends_at"), teachers=Count("teacher", distinct=True),
                  reason=Max("reason"))
        .filter(last__gt=now)
        .order_by("first")
    )
    return [Group(row["school_closure"], row["first"], row["last"], row["reason"], row["teachers"]) for row in rows]


def apply_to_new_teacher(teacher, *, actor, now=None):
    """Professeur qui vient d'être créé : il est fermé, comme les autres, pendant les fermetures de l'établissement en
    cours ou à venir. Renvoie les fermetures ajoutées (Group). À appeler dans la transaction de la création."""
    groups = upcoming_groups(now)
    for group in groups:
        create_closure(
            teacher_id=teacher.pk,
            starts_at=group.starts_at,
            ends_at=group.ends_at,
            reason=group.reason,
            actor=actor,
            cancel_bookings=False,  # aucun rendez-vous : la fiche vient d'être créée
            now=now,
            school_closure=group.key,
        )
    return groups


def closures_of(key):
    return AvailabilityException.objects.filter(kind=Kind.CLOSED, school_closure=key)


def closed_days(days):
    """Jours (parmi `days`) déjà fermés en entier pour TOUS les professeurs : {date}. Une lecture des fermetures."""
    teacher_ids = set(Teacher.objects.values_list("pk", flat=True))
    if not teacher_ids or not days:
        return set()
    bounds = {day: timeutils.day_bounds(day) for day in days}
    closures = list(
        AvailabilityException.objects.filter(
            kind=Kind.CLOSED,
            starts_at__lte=max(end for _start, end in bounds.values()),
            ends_at__gte=min(start for start, _end in bounds.values()),
        ).values_list("teacher_id", "starts_at", "ends_at")
    )
    closed = set()
    for day, (start, end) in bounds.items():
        covered = {teacher for teacher, first, last in closures if first <= start and last >= end}
        if teacher_ids <= covered:
            closed.add(day)
    return closed
