"""Requêtes de statistiques : toutes les additions sont faites par la base de données.

Définitions communes à TOUS les rapports (elles sont rappelées en tête de chaque page) :
- un rendez-vous est rattaché au JOUR DE PARIS de son début ;
- un « rendez-vous compté » est un rendez-vous non annulé (les annulés ne sont comptés que dans le
  rapport « Annulations » et dans le générateur lorsqu'on choisit le statut « Annulé ») ;
- une réservation en ligne jamais confirmée par e-mail (en attente, délai dépassé ou annulée avant confirmation)
  n'est pas un rendez-vous : aucun rapport ne la compte, sauf « Confirmation par e-mail » (reports/confirmations.py) ;
- « À renseigner » : rendez-vous commencé dont la présence n'a pas été saisie ;
- taux de présence = venus / (venus + absents), les rendez-vous à venir et à renseigner n'y entrent pas ;
- un rendez-vous déplacé reste UN rendez-vous, à sa date actuelle.

Le périmètre (`teacher_ids`) est toujours fourni par l'appelant à partir de core.permissions : ce module
ne décide jamais de ce qu'un agent a le droit de voir, il applique seulement ce qu'on lui donne.
"""

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, replace

from django.db.models import Count, DurationField, ExpressionWrapper, F, OuterRef, Q, Subquery, Sum
from django.db.models.functions import TruncWeek

from core import timeutils
from core.models import Booking, BookingEvent, SiteSettings, Teacher
from core.services import availability
from reports.dimensions import DIMENSIONS, STATUS_ORDER, UNRECORDED, collation_key, normalize_date

# Nombre maximal de lignes (groupes) renvoyées par une requête : protège la page et la mémoire.
MAX_GROUPS = 5000

# Instant très ancien : permet à core.services.availability de compter aussi les créneaux déjà passés.
LONG_AGO = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)

Status = Booking.Status


class TooManyRows(Exception):
    """Le regroupement demandé produit trop de lignes."""


@dataclass(frozen=True)
class Filters:
    first_day: dt.date
    last_day: dt.date
    teacher_ids: frozenset
    instruments: tuple = ()
    # Clés de statut (voir dimensions.STATUS_ORDER). Vide = tous les statuts sauf « Annulé ».
    statuses: tuple = ()

    @property
    def day_count(self):
        return (self.last_day - self.first_day).days + 1


def _status_q(key, now):
    if key == "confirmed":
        return Q(status=Status.CONFIRMED, starts_at__gt=now)
    if key == UNRECORDED:
        return Q(status=Status.CONFIRMED, starts_at__lte=now)
    return Q(status=key)


def filtered_bookings(filters, now, *, all_statuses=False):
    """Rendez-vous de la période, du périmètre et des filtres.

    `all_statuses=True` garde aussi les annulés (rapport « Annulations », taux d'annulation).
    """
    start, _ = timeutils.day_bounds(filters.first_day)
    _, end = timeutils.day_bounds(filters.last_day)
    queryset = Booking.objects.filter(
        teacher_id__in=filters.teacher_ids, starts_at__gte=start, starts_at__lt=end
    )
    # Confirmation par e-mail : une réservation jamais confirmée n'est pas un rendez-vous (comptée à part).
    queryset = queryset.exclude(confirm_by__isnull=False, confirmed_at__isnull=True)
    if filters.instruments:
        queryset = queryset.filter(instrument__in=filters.instruments)
    if all_statuses:
        return queryset
    if filters.statuses:
        condition = Q(pk__in=[])  # « aucun rendez-vous » : une clé de statut inconnue ne retient rien
        for key in filters.statuses:
            if key in STATUS_ORDER:
                condition |= _status_q(key, now)
        return queryset.filter(condition)
    return queryset.exclude(status=Status.CANCELLED)


ANONYMIZED_NOTE = (
    "Cette période contient des rendez-vous anonymisés\u00a0: leur jour exact est effacé, "
    "ils sont tous comptés le 1er de leur mois. Pour des chiffres justes, choisissez des mois entiers et un "
    "regroupement par mois."
)


def anonymized_notes(filters, now, *, by_day_or_week=False, all_statuses=False):
    """[ANONYMIZED_NOTE] si les rendez-vous anonymisés, ramenés au 1er du mois, faussent ce rapport ; sinon [].

    Ils le faussent avec un regroupement par jour ou par semaine, ou quand la période commence ou finit au milieu d'un
    mois qui en contient (ce mois est alors compté en entier, ou pas du tout). Seuls comptent les rendez-vous que le
    rapport retient (`filtered_bookings`, même `all_statuses`) : une réservation jamais confirmée n'y change rien."""
    first, last = filters.first_day, filters.last_day
    next_month = (last.replace(day=1) + dt.timedelta(days=32)).replace(day=1)
    spans = []
    if by_day_or_week:
        spans.append((first.replace(day=1), last))
    if first.day != 1:
        spans.append((first.replace(day=1), first.replace(day=1)))
    if last + dt.timedelta(days=1) != next_month:
        spans.append((last.replace(day=1), last.replace(day=1)))
    for start, end in spans:
        span = replace(filters, first_day=start, last_day=end)
        if filtered_bookings(span, now, all_statuses=all_statuses).filter(anonymized_at__isnull=False).exists():
            return [ANONYMIZED_NOTE]
    return []


def _components(now):
    """Les compteurs calculés pour chaque groupe (une seule requête SQL)."""
    return {
        "total": Count("id"),
        "upcoming": Count("id", filter=Q(status=Status.CONFIRMED, starts_at__gt=now)),
        "unrecorded": Count("id", filter=Q(status=Status.CONFIRMED, starts_at__lte=now)),
        "attended": Count("id", filter=Q(status=Status.ATTENDED)),
        "absent": Count("id", filter=Q(status=Status.ABSENT)),
        "cancelled": Count("id", filter=Q(status=Status.CANCELLED)),
        "duration": Sum(ExpressionWrapper(F("ends_at") - F("starts_at"), output_field=DurationField())),
    }


def _finish(row):
    """Durée en heures (la base renvoie un intervalle, ou rien s'il n'y a aucun rendez-vous)."""
    duration = row.pop("duration", None)
    row["hours"] = duration.total_seconds() / 3600 if duration else 0.0
    return row


def aggregate(queryset, dimension_keys, now):
    """Regroupe `queryset` selon 0, 1 ou 2 dimensions de la liste blanche.

    Renvoie une liste de dictionnaires : {"keys": (valeurs brutes des dimensions), "total": …,
    "attended": …, "hours": …}. Sans dimension, une seule ligne : le total.
    Une clé absente de DIMENSIONS déclenche une KeyError : c'est une erreur de programmation, jamais
    une saisie d'utilisateur (le générateur valide ses clés avant, voir reports/builder.py).
    """
    names = []
    annotations = {}
    for index, key in enumerate(dimension_keys):
        name = f"dim{index}"
        names.append(name)
        annotations[name] = DIMENSIONS[key].expression(now)
    components = _components(now)

    if not names:
        row = queryset.order_by().aggregate(**components)
        row["keys"] = ()
        return [_finish(row)]

    grouped = queryset.annotate(**annotations).order_by().values(*names).annotate(**components).order_by(*names)
    raw_rows = list(grouped[: MAX_GROUPS + 1])
    if len(raw_rows) > MAX_GROUPS:
        raise TooManyRows
    rows = []
    for raw in raw_rows:
        keys = tuple(normalize_date(raw.pop(name)) for name in names)
        raw["keys"] = keys
        rows.append(_finish(raw))
    return rows


def sum_rows(rows):
    """Total de plusieurs lignes : les compteurs s'additionnent, les taux se recalculent ensuite."""
    total = defaultdict(float)
    for row in rows:
        for name in ("total", "upcoming", "unrecorded", "attended", "absent", "cancelled", "hours"):
            total[name] += row[name]
    for name in ("total", "upcoming", "unrecorded", "attended", "absent", "cancelled"):
        total[name] = int(total[name])
    return dict(total)


def teacher_names(teacher_ids):
    """{identifiant: nom affiché} pour les professeurs demandés (une requête)."""
    return dict(Teacher.objects.filter(id__in=teacher_ids).values_list("id", "display_name"))


# ---------------------------------------------------------------------------
# Périodes (jour, semaine, mois)
# ---------------------------------------------------------------------------


def period_starts(granularity, first_day, last_day):
    """Début de chaque période entre deux jours, y compris les périodes sans rendez-vous (courbes continues)."""
    starts = []
    if granularity == "day":
        day = first_day
        while day <= last_day:
            starts.append(day)
            day += dt.timedelta(days=1)
    elif granularity == "week":
        day = timeutils.monday_of(first_day)
        while day <= last_day:
            starts.append(day)
            day += dt.timedelta(days=7)
    else:
        day = first_day.replace(day=1)
        while day <= last_day:
            starts.append(day)
            day = (day.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    return starts


# ---------------------------------------------------------------------------
# Annulations : qui a annulé ?
# ---------------------------------------------------------------------------


# Auteur d'une annulation (BookingEvent.actor_type) → compteur du rapport.
CANCEL_AUTHOR_KEYS = {
    BookingEvent.ActorType.FAMILY: "by_family",
    BookingEvent.ActorType.STAFF: "by_staff",
    BookingEvent.ActorType.SYSTEM: "by_system",
}


def cancellations_by_teacher(filters, now):
    """Pour chaque professeur : rendez-vous pris (tous statuts), annulés et annulés par famille / agent / système.

    L'auteur d'une annulation est lu dans l'historique (BookingEvent « cancelled »), pas dans
    Booking.source qui indique seulement comment le rendez-vous a été CRÉÉ.

    Deux requêtes plutôt qu'une : la recherche du dernier événement « annulation » ne porte que sur les rendez-vous
    annulés, et une seule fois par rendez-vous. En une requête, Django la recopiait trois fois (famille, agent,
    système) et la faisait pour CHAQUE rendez-vous de la période, annulé ou non (constat qualite-code-performance#4).
    """
    bookings = filtered_bookings(filters, now, all_statuses=True)
    rows = {
        row["teacher_id"]: {**row, "by_family": 0, "by_staff": 0, "by_system": 0}
        for row in bookings.order_by()
        .values("teacher_id")
        .annotate(total=Count("id"), cancelled=Count("id", filter=Q(status=Status.CANCELLED)))
    }
    last_cancel_actor = (
        BookingEvent.objects.filter(booking=OuterRef("pk"), action=BookingEvent.Action.CANCELLED)
        .order_by("-at", "-id")
        .values("actor_type")[:1]
    )
    authors = (
        bookings.filter(status=Status.CANCELLED)
        .annotate(cancel_actor=Subquery(last_cancel_actor))
        .order_by()
        .values("teacher_id", "cancel_actor")
        .annotate(n=Count("id"))
    )
    for row in authors:
        key = CANCEL_AUTHOR_KEYS.get(row["cancel_actor"])
        if key and row["teacher_id"] in rows:  # auteur inconnu : compté dans « annulés » seulement
            rows[row["teacher_id"]][key] += row["n"]
    return list(rows.values())


# ---------------------------------------------------------------------------
# Remplissage
# ---------------------------------------------------------------------------


def occupancy_rows(filters, now):
    """Remplissage par professeur et par semaine (semaine ISO, du lundi au dimanche).

    Créneaux proposés = créneaux encore libres selon les horaires (core.services.availability, horizon et
    passé ignorés, donc les semaines écoulées comptent aussi) + rendez-vous pris de la semaine.
    Approximation assumée : les créneaux déjà réservés ne sont pas recalculés un par un (le service ne
    sait pas les lister) ; on les ajoute aux créneaux libres. Conséquences :
    - un rendez-vous pris hors des horaires habituels (saisie par un agent) compte comme un créneau proposé ;
    - les horaires sont ceux d'AUJOURD'HUI appliqués au passé (ils ne sont pas historisés) ;
    - les heures bloquées par un créneau personnel de l'agenda ne sont pas proposées aux familles : elles ne comptent
      pas comme créneaux libres (comme une fermeture).
    Le taux est donc toujours compris entre 0 et 100 %.
    """
    site = SiteSettings.load()
    teachers = list(Teacher.objects.filter(id__in=filters.teacher_ids))

    booked = defaultdict(int)
    booked_qs = (
        filtered_bookings(filters, now)
        .annotate(week=TruncWeek("starts_at", tzinfo=timeutils.PARIS))
        .order_by()
        .values("teacher_id", "week")
        .annotate(n=Count("id"))
    )
    for row in booked_qs:
        booked[(row["teacher_id"], normalize_date(row["week"]))] = row["n"]

    # Créneaux personnels bloquants de tous les professeurs, lus en une seule requête (heures non proposées).
    personal = availability.blocking_personal_slots(
        [teacher.pk for teacher in teachers],
        timeutils.day_bounds(filters.first_day)[0],
        timeutils.day_bounds(filters.last_day)[1],
    )

    # Horaires, ouvertures et fermetures, rendez-vous de tous les professeurs : trois requêtes en tout, et non trois
    # par professeur (audit MET-06).
    preloaded = availability.preload_teachers([teacher.pk for teacher in teachers], filters.first_day, filters.last_day)

    rows = []
    for teacher in teachers:
        free = defaultdict(int)
        slots_by_day = availability.free_slots_by_day(
            teacher,
            filters.first_day,
            filters.last_day,
            now=LONG_AGO,
            enforce_horizon=False,
            settings=site,
            personal_blocks=personal.get(teacher.pk, []),
            preloaded=preloaded[teacher.pk],
        )
        for day, slots in slots_by_day.items():
            free[timeutils.monday_of(day)] += len(slots)
        for week in sorted(set(free) | {week for (teacher_id, week) in booked if teacher_id == teacher.id}):
            taken = booked.get((teacher.id, week), 0)
            offered = free.get(week, 0) + taken
            if offered:
                rows.append({"teacher_id": teacher.id, "teacher": teacher.display_name, "week": week,
                             "offered": offered, "booked": taken})
    rows.sort(key=lambda row: (row["week"], collation_key(row["teacher"])))
    return rows
