"""Calcul des créneaux libres d'un professeur.

Règles :
- les plages viennent des horaires hebdomadaires et des ouvertures ponctuelles ;
- chaque plage est découpée en créneaux consécutifs de la durée demandée
  (par défaut, la durée du professeur), à partir du début de la plage ;
- un créneau est retiré s'il chevauche une fermeture ou un rendez-vous actif,
  s'il commence dans le passé ou au-delà de l'horizon de réservation ;
- un créneau dont le début tombe dans une ouverture prioritaire est marqué « prioritaire » (motif, délai de
  remplacement : core/services/priority.py) ; il reste proposé à tous ;
- avec `include_replaceable`, un créneau prioritaire occupé par UN SEUL rendez-vous pris avec la réponse « Non », et
  encore remplaçable, est aussi proposé, marqué `replaces` (le rendez-vous qu'un élève prioritaire peut remplacer).
  Sans ce choix (réglage par défaut : rapports, aperçu de l'administration…), seuls les créneaux libres sont rendus ;
- un créneau qui chevauche un créneau personnel « bloquant » (core.models.PersonalSlot) n'est jamais proposé aux
  familles. Avec `include_personal` (agents seulement : saisie et déplacement d'un rendez-vous), il est rendu quand
  même, marqué `personal` (les créneaux personnels qui le bloquent) : l'agent est prévenu et confirme son choix.
"""

import datetime as dt
from dataclasses import dataclass, replace

from core import timeutils
from core.models import AvailabilityException, Booking, PersonalSlot, SiteSettings, WeeklyAvailability
from core.services import priority


@dataclass(frozen=True)
class PersonalBlock:
    """Créneau personnel bloquant qui chevauche un créneau proposé à un agent (titre et horaires, pour le prévenir)."""

    pk: int
    title: str
    starts_at: dt.datetime
    ends_at: dt.datetime

    @property
    def period_label(self):
        """« 14:00 – 15:30 » (heure de Paris)."""
        return f"{timeutils.format_time(self.starts_at)} – {timeutils.format_time(self.ends_at)}"


def personal_titles(blocks):
    """Titres des créneaux personnels (PersonalBlock) entre guillemets : « Réunion », ou « A », « B » et « C »."""
    titles = [f"«\u00a0{block.title}\u00a0»" for block in blocks]
    if len(titles) <= 1:
        return "".join(titles)
    return f"{', '.join(titles[:-1])} et {titles[-1]}"


@dataclass(frozen=True)
class Slot:
    starts_at: dt.datetime
    ends_at: dt.datetime
    # Créneau prioritaire : motif (jamais vide) et délai de remplacement de l'ouverture (None : pas de remplacement).
    priority: bool = False
    priority_reason: str = ""
    replace_hours: int | None = None
    # Créneau déjà réservé avec la réponse « Non », encore remplaçable par un élève prioritaire : identifiant de ce
    # rendez-vous et dernier instant du remplacement. None pour un créneau libre.
    replaces: int | None = None
    replace_until: dt.datetime | None = None
    # Créneaux personnels bloquants qui chevauchent ce créneau (PersonalBlock), rendus seulement avec include_personal :
    # un agent peut y placer un rendez-vous s'il le confirme. Vide pour un créneau ordinaire.
    personal: tuple = ()

    @property
    def is_replaceable(self):
        return self.replaces is not None

    @property
    def blocked_by_personal(self):
        return bool(self.personal)

    @property
    def personal_titles(self):
        """« Réunion », « Réunion » et « Concert »… : titres des créneaux personnels qui bloquent ce créneau."""
        return personal_titles(self.personal)

    @property
    def priority_someone(self):
        """« un élève qui prépare un examen » : à qui ce créneau prioritaire est d'abord proposé."""
        return priority.someone(self.priority_reason)

    @property
    def priority_offered_to(self):
        return priority.offered_to(self.priority_reason)

    @property
    def priority_question(self):
        return priority.question(self.priority_reason)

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


def blocking_personal_slots(teacher_ids, range_start, range_end):
    """Créneaux personnels bloquants qui touchent [range_start, range_end) : {professeur: [(début, fin, bloc), …]}.

    Une seule requête pour tous les professeurs donnés (le rapport « Remplissage » calcule tous les professeurs).
    """
    result = {}
    queryset = PersonalSlot.objects.filter(
        teacher_id__in=teacher_ids, blocks_bookings=True, starts_at__lt=range_end, ends_at__gt=range_start
    ).order_by("starts_at", "pk")
    for item in queryset:
        block = PersonalBlock(item.pk, item.title, item.starts_at, item.ends_at)
        result.setdefault(item.teacher_id, []).append((item.starts_at, item.ends_at, block))
    return result


def _overlaps(start, end, other_start, other_end):
    return start < other_end and other_start < end


def _by_day(intervals, first_day, last_day):
    """Range chaque intervalle [début, fin) sous chaque jour de Paris qu'il touche : {date: [(début, fin), …]}.

    Pourquoi : un créneau d'une journée ne peut chevaucher qu'un intervalle qui touche cette journée. Comparer chaque
    créneau à TOUS les rendez-vous de la période rendait le calcul quadratique (rapport « Remplissage » sur un an :
    plusieurs secondes de calcul par professeur). Un intervalle de plusieurs jours (fermeture d'une semaine,
    rendez-vous qui passe minuit) est rangé sous chacun de ses jours, bornés à la période demandée.
    Un jour de trop (intervalle qui finit pile à minuit) est sans effet : le chevauchement est toujours vérifié.
    Chaque élément commence par (début, fin) ; il est rangé tel quel (il peut porter d'autres informations).
    """
    days = {}
    one_day = dt.timedelta(days=1)
    for item in intervals:
        start, end = item[0], item[1]
        day = max(timeutils.to_local(start).date(), first_day)
        last = min(timeutils.to_local(end).date(), last_day)
        while day <= last:
            days.setdefault(day, []).append(item)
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
    include_replaceable=False,
    include_personal=False,
    personal_blocks=None,
):
    """Créneaux libres de first_day à last_day inclus : {date: [Slot, …]}.

    Toutes les données nécessaires sont chargées en quatre requêtes. Chaque créneau n'est comparé qu'aux fermetures,
    aux créneaux personnels bloquants et aux rendez-vous de SA journée (_by_day) : le temps de calcul suit le nombre
    de jours, pas son carré.
    `include_replaceable` : ajoute les créneaux prioritaires déjà réservés avec « Non » et encore remplaçables
    (Slot.replaces), à leur place dans la journée.
    `include_personal` (agents seulement) : garde les créneaux bloqués par un créneau personnel, marqués
    Slot.personal. Sans ce choix, ils sont retirés comme ceux d'une fermeture (familles, rapports…).
    `personal_blocks` : créneaux personnels bloquants de CE professeur déjà lus (blocking_personal_slots, une requête
    pour plusieurs professeurs, rapport « Remplissage ») ; None : ils sont lus ici.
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
    # Rendez-vous qui occupent leur créneau : ni annulés, ni demandes prioritaires à confirmer (Booking.CLAIM).
    busy = list(
        Booking.objects.filter(teacher=teacher, starts_at__lt=range_end, ends_at__gt=range_start)
        .exclude(status__in=Booking.FREEING_STATUSES)
        .exclude(pk=exclude_booking_id)
        .values_list("starts_at", "ends_at", "pk", "priority_answer", "status", "anonymized_at")
    )
    # Créneaux personnels « Bloquer les réservations » : leurs heures ne sont pas proposées aux familles. Une simple
    # note (non bloquante) ne change rien aux créneaux.
    if personal_blocks is None:
        personal_blocks = blocking_personal_slots([teacher.pk], range_start, range_end).get(teacher.pk, [])
    personal = _by_day(personal_blocks, first_day, last_day)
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
    priority_openings = _by_day(
        [(e.starts_at, e.ends_at, e) for e in exceptions if e.kind == AvailabilityException.Kind.OPEN and e.priority],
        first_day,
        last_day,
    )
    busy = _by_day(busy, first_day, last_day)

    horizon_day = timeutils.local_today(now) + dt.timedelta(days=settings.booking_horizon_days)

    result = {}
    day = first_day
    while day <= last_day:
        ranges = _day_ranges(day, rules, openings.get(day, ()))

        day_closures = closures.get(day, ())
        day_personal = personal.get(day, ())
        day_busy = busy.get(day, ())
        day_priority = priority_openings.get(day, ())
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
                    ):
                        blocks = tuple(
                            item[2] for item in day_personal if _overlaps(cursor, candidate_end, item[0], item[1])
                        )
                        taken = [item for item in day_busy if _overlaps(cursor, candidate_end, item[0], item[1])]
                        slot = None
                        if include_personal or not blocks:
                            slot = _slot(cursor, candidate_end, day_priority, taken, now, include_replaceable)
                        if slot is not None:
                            if blocks:
                                slot = replace(slot, personal=blocks)
                            seen.add(cursor)
                            slots.append(slot)
                    cursor = candidate_end
        # Tri sur l'INSTANT (UTC) : entre deux heures du même fuseau, Python compare l'heure murale, et l'heure répétée
        # d'octobre mettait « 02:00 (+01:00) » avant « 02:30 (+02:00) ».
        result[day] = sorted(slots, key=lambda slot: slot.starts_at.astimezone(dt.timezone.utc))
        day += dt.timedelta(days=1)
    return result


def _day_ranges(day, rules, day_openings):
    """Plages proposées le jour `day` (heure de Paris), avant fermetures et rendez-vous : horaires hebdomadaires en
    vigueur ce jour-là et ouvertures ponctuelles (bornées à la journée). Liste de (début, fin), non fusionnées."""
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
    for start, end in day_openings:
        if _overlaps(start, end, day_start, day_end):
            ranges.append((max(start, day_start), min(end, day_end)))
    return ranges


def opening_hours_by_day(teacher, first_day, last_day, openings=None, rules=None):
    """Heures d'ouverture du professeur, jour par jour, AVANT fermetures et rendez-vous : {date: [(début, fin), …]}.

    Horaires hebdomadaires et ouvertures ponctuelles, plages qui se touchent ou se chevauchent fusionnées, instants
    en UTC. Sert à l'agenda des agents : une fermeture n'y est dessinée que sur ces heures-là (« fermé » n'a de sens
    que là où des créneaux auraient été proposés). Deux requêtes, une seule si `openings` (ouvertures ponctuelles de ce
    professeur sur la période, déjà lues) est donné, aucune si `rules` (ses horaires hebdomadaires, déjà lus pour
    plusieurs professeurs en une requête) l'est aussi.
    """
    range_start, _ = timeutils.day_bounds(first_day)
    _, range_end = timeutils.day_bounds(last_day)
    if rules is None:
        rules = list(WeeklyAvailability.objects.filter(teacher=teacher).order_by("weekday", "start_time"))
    if openings is None:
        openings = AvailabilityException.objects.filter(
            teacher=teacher, kind=AvailabilityException.Kind.OPEN, starts_at__lt=range_end, ends_at__gt=range_start
        )
    openings = _by_day(
        [(item.starts_at, item.ends_at) for item in openings if item.kind == AvailabilityException.Kind.OPEN],
        first_day,
        last_day,
    )
    result = {}
    day = first_day
    utc = dt.timezone.utc
    while day <= last_day:
        merged = []
        ranges = _day_ranges(day, rules, openings.get(day, ()))
        for start, end in sorted((start.astimezone(utc), end.astimezone(utc)) for start, end in ranges):
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))
        result[day] = merged
        day += dt.timedelta(days=1)
    return result


def _slot(start, end, day_priority, taken, now, include_replaceable):
    """Créneau [start, end) (instants UTC) à proposer, ou None.

    - libre (`taken` vide) : proposé, marqué prioritaire si son début tombe dans une ouverture prioritaire ;
    - occupé : proposé seulement avec `include_replaceable`, s'il est prioritaire et que le SEUL rendez-vous qui
      l'occupe a été pris avec la réponse « Non » et peut encore être remplacé (priority.is_replaceable).
    """
    opening = next((item[2] for item in day_priority if item[0] <= start < item[1]), None)
    values = {}
    if opening is not None:
        values = {
            "priority": True,
            "priority_reason": priority.reason_text(opening.priority_reason),
            "replace_hours": opening.replace_hours,
        }
    if taken:
        if not (include_replaceable and opening is not None and len(taken) == 1):
            return None
        booking_start, _end, pk, answer, status, anonymized_at = taken[0]
        if answer != priority.NO or status not in Booking.UPCOMING_STATUSES or anonymized_at is not None:
            return None
        if booking_start.astimezone(dt.timezone.utc) != start.astimezone(dt.timezone.utc):
            # Le rendez-vous « Non » ne commence pas à ce créneau : il ne fait que le recouvrir (durée allongée par un
            # agent, version 0.6.1). Ce créneau n'est pas le sien : il n'est pas proposé, comme tout créneau occupé.
            return None
        deadline = priority.replace_deadline(booking_start, opening.replace_hours)
        if deadline is None or now >= deadline:
            return None
        values.update(replaces=pk, replace_until=deadline)
    # Même instant, exprimé en heure de Paris (affichage, adresses des créneaux).
    return Slot(timeutils.to_local(start), timeutils.to_local(end), **values)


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


@dataclass(frozen=True)
class ClaimProspect:
    """Ce que donnerait, À CET INSTANT, la confirmation d'une demande prioritaire (statut « claim »).

    Même calcul que core.services.booking.confirm_claim, sans rien écrire : les pages et l'e-mail de la demande disent
    ce qui se passerait vraiment.
    - `possible` : la place serait attribuée (rendez-vous « Non » encore remplaçable, ou créneau redevenu libre) ;
      `until` : dernier instant où l'élève inscrit peut être remplacé (Slot.replace_until), s'il tombe AVANT
      l'échéance de confirmation (sinon l'échéance arrive la première, rien de plus à dire), None sinon.
    - impossible : confirmer annulerait la demande (CLAIM_FAILED) et la page du lien personnel proposerait un autre
      créneau, sans rien ressaisir ; `until` : la date limite de remplacement, déjà passée, si c'est la raison (None
      pour une autre raison : autre élève prioritaire arrivé avant, réponse corrigée en « Oui », fermeture…).
    """

    possible: bool
    until: dt.datetime | None = None

    @property
    def lost(self):
        return not self.possible


def claim_prospect(claim, now):
    """ClaimProspect d'une demande prioritaire à confirmer (claim.confirm_by renseigné)."""
    slot = find_slot(
        claim.teacher,
        claim.starts_at,
        duration=claim.duration,
        now=now,
        enforce_horizon=False,
        include_replaceable=True,
    )
    if slot is not None:
        until = slot.replace_until
        return ClaimProspect(True, until if until is not None and until < claim.confirm_by else None)
    opening = priority.opening_for(claim.teacher_id, claim.starts_at)
    deadline = priority.replace_deadline(claim.starts_at, opening.replace_hours) if opening is not None else None
    return ClaimProspect(False, deadline if deadline is not None and now >= deadline else None)


@dataclass(frozen=True)
class ReopenObstacles:
    """Ce qui occupera encore [début, fin) une fois une fermeture rouverte (reopen_obstacles).

    Sert à dire juste, avant et après la réouverture, si ces heures seront de nouveau proposées aux familles : la page
    de confirmation et le message de « Rouvrir ce créneau », et la fenêtre « Que voulez-vous faire ? » de l'agenda
    utilisent ce même calcul.
    """

    bookings: int = 0  # rendez-vous gardés (ni annulés ni libérés) qui chevauchent la période
    personal_blocks: int = 0  # créneaux personnels « Bloquer les réservations » qui la chevauchent
    closures: tuple = ()  # AUTRES fermetures qui la chevauchent (AvailabilityException), dans l'ordre
    covered: bool = False  # ces autres fermetures couvrent toute la période

    @property
    def none(self):
        return not (self.bookings or self.personal_blocks or self.closures)


def reopen_obstacles(teacher_id, starts_at, ends_at, *, closure_pk=None):
    """Rendez-vous gardés, créneaux personnels bloquants et autres fermetures sur [starts_at, ends_at) chez ce
    professeur, la fermeture `closure_pk` (celle qu'on rouvre) mise à part. Trois requêtes."""
    utc = dt.timezone.utc
    overlapping = {"teacher_id": teacher_id, "starts_at__lt": ends_at, "ends_at__gt": starts_at}
    bookings = Booking.objects.filter(**overlapping).exclude(status__in=Booking.FREEING_STATUSES).count()
    personal_blocks = PersonalSlot.objects.filter(blocks_bookings=True, **overlapping).count()
    closures = tuple(
        AvailabilityException.objects.filter(kind=AvailabilityException.Kind.CLOSED, **overlapping)
        .exclude(pk=closure_pk)
        .order_by("starts_at", "pk")
    )
    # Couverture complète : les autres fermetures, mises bout à bout, vont du début à la fin de la période.
    reached = starts_at.astimezone(utc)
    for item in sorted(closures, key=lambda item: item.starts_at):
        if item.starts_at.astimezone(utc) > reached:
            break
        reached = max(reached, item.ends_at.astimezone(utc))
    covered = bool(closures) and reached >= ends_at.astimezone(utc)
    return ReopenObstacles(bookings, personal_blocks, closures, covered)
