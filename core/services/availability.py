"""Calcul des créneaux libres d'un professeur.

Règles :
- les plages viennent des horaires hebdomadaires et des ouvertures ponctuelles ;
- chaque plage a sa durée d'un rendez-vous (version 0.7.0-rc2, demande du propriétaire : « tous les mardis de 9h à
  12h des créneaux de 15 min puis de 14h à 16h des créneaux d'une heure ») : celle de l'horaire habituel ou de
  l'ouverture (champ `duration`), sinon la durée habituelle du professeur (Teacher.default_duration) ;
- pour un professeur et un jour, les plages sont d'abord rangées en BLOCS (day_blocks) : deux plages sont fusionnées
  seulement si elles se chevauchent ou se touchent ET ont la même durée. Deux plages de durées différentes qui se
  touchent restent deux blocs (9:00-12:00 en 15 minutes puis 12:00-13:00 en 1 heure). Deux plages de durées
  différentes ne se chevauchent pas : le formulaire des créneaux ponctuels ou prioritaires et l'agenda l'empêchent
  (opening_duration_clash), celui des horaires habituels l'empêche entre horaires habituels. Des horaires habituels
  ajoutés sur des créneaux ponctuels déjà enregistrés d'une autre durée sont acceptés après confirmation (le
  formulaire liste d'abord les créneaux libres à venir qui changeraient de durée : weekly_duration_changes, choix du
  propriétaire du 1er décembre 2026), puis signalés, comme des données anciennes ou importées. Règle déterministe
  dans ces cas (_resolve_parts) : la plage qui commence la première garde ses heures, l'autre commence à sa fin (à
  début égal, l'horaire habituel l'emporte), et la page « Disponibilités » signale le conflit avec ce que voient les
  familles et quoi faire (duration_conflicts) ;
- chaque bloc est découpé en créneaux consécutifs de SA durée (ou de la durée demandée par l'appelant, `duration`), à
  partir du début du bloc, en temps réel (UTC). Une seule grille par bloc : deux créneaux proposés ne se chevauchent
  jamais, même si une ouverture ponctuelle a été saisie « décalée » par rapport aux horaires habituels (avant la
  version 0.7.0-rc1, chaque plage était découpée à partir de son propre début : horaires 14:00-16:00 et ouverture
  14:15-15:15 donnaient 14:00, 14:15, 14:30… qui se recouvraient). Le formulaire d'une ouverture propose des heures
  alignées sur ce découpage (opening_misalignment) ;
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
import hashlib
import logging
from collections import defaultdict
from dataclasses import dataclass, replace

from core import timeutils
from core.models import AvailabilityException, Booking, PersonalSlot, SiteSettings, WeeklyAvailability
from core.services import priority

logger = logging.getLogger("resco.availability")

NBSP = "\u00a0"


def duration_text(minutes):
    """Durée d'un rendez-vous en toutes lettres : « 15 minutes », « 1 heure », « 1 heure 30 », « 2 heures »."""
    hours, rest = divmod(int(minutes), 60)
    if not hours:
        return f"{rest}{NBSP}minute" + ("s" if rest > 1 else "")
    text = f"{hours}{NBSP}heure" + ("s" if hours > 1 else "")
    return f"{text}{NBSP}{rest:02d}" if rest else text


def of_duration(minutes):
    """« de 15 minutes », « d'une heure », « d'une heure 30 », « de 2 heures » (« des rendez-vous d'une heure »)."""
    text = duration_text(minutes)
    if text.startswith(f"1{NBSP}heure"):
        return "d'une" + text[1:]
    return f"de {text}"


def short_duration_text(minutes):
    """Durée courte, pour une pastille ou un bouton : « 15 min », « 1 h », « 1 h 30 » (espaces ordinaires, comme la
    pastille « 30 min » des pages des familles avant la version 0.7.0-rc2)."""
    hours, rest = divmod(int(minutes), 60)
    if not hours:
        return f"{rest} min"
    return f"{hours} h" + (f" {rest:02d}" if rest else "")


def short_durations_text(values):
    """« 30 min », « 15 min ou 1 h » (durées triées, sans doublon) : durée des créneaux d'une journée."""
    texts = [short_duration_text(value) for value in sorted(set(values))]
    if len(texts) <= 1:
        return "".join(texts)
    return f"{', '.join(texts[:-1])} ou {texts[-1]}"


def durations_text(values):
    """« 15 minutes », « 15 minutes ou 1 heure », « 15 minutes, 30 minutes ou 1 heure » (durées triées, sans
    doublon)."""
    texts = [duration_text(value) for value in sorted(set(values))]
    if len(texts) <= 1:
        return "".join(texts)
    return f"{', '.join(texts[:-1])} ou {texts[-1]}"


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
    def duration_label(self):
        """« 15 minutes », « 1 heure » : durée de CE créneau, telle que la famille la lit."""
        return duration_text(self.duration)

    @property
    def short_duration_label(self):
        """« 15 min », « 1 h » : durée de CE créneau, écrite sur son bouton quand la journée en mélange plusieurs."""
        return short_duration_text(self.duration)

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
    rules=None,
    family=False,
    preloaded=None,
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
    `duration` : durée imposée par l'appelant (déplacement d'un rendez-vous dans l'agenda, qui garde sa durée ;
    demande prioritaire, qui garde celle de sa demande) : chaque bloc est alors découpé à cette durée, toujours à
    partir de son début. None (familles, saisie et page « Déplacer ») : chaque bloc prend sa propre durée.
    `rules` : horaires habituels à utiliser au lieu de ceux de la base (WeeklyAvailability, enregistrés ou non) : sert à
    calculer, sans rien écrire, ce que donneraient des horaires habituels pas encore enregistrés
    (weekly_duration_changes). None : ils sont lus ici.
    `family` : créneaux proposés à une famille (site public, lien personnel, réservation en ligne). Le délai minimal
    avant un rendez-vous réservé en ligne (SiteSettings.booking_min_notice_hours, audit MET-03) s'applique alors : un
    créneau qui commence moins de N heures après `now` n'est pas proposé. 0 (défaut) : rien ne change. Jamais pour
    un agent ni pour les rapports.
    `preloaded` : horaires, ouvertures et fermetures, rendez-vous de CE professeur déjà lus pour plusieurs professeurs
    (preload_teachers, rapport « Remplissage » : trois requêtes en tout au lieu de trois par professeur) ; None : ils
    sont lus ici. Ne se combine pas avec `exclude_booking_id`.
    """
    now = now or timeutils.now()
    settings = settings or SiteSettings.load()
    forced_step = dt.timedelta(minutes=duration) if duration else None
    # Premier début possible : après `now` ; pour une famille, au moins N heures après (0 : aucun délai).
    notice_hours = settings.booking_min_notice_hours if family else 0
    # En temps réel (UTC) : N heures vraies, même au changement d'heure.
    earliest = now.astimezone(dt.timezone.utc) + dt.timedelta(hours=notice_hours) if notice_hours else None

    range_start, _ = timeutils.day_bounds(first_day)
    _, range_end = timeutils.day_bounds(last_day)

    if preloaded is not None:
        if exclude_booking_id is not None:
            raise ValueError("preloaded ne se combine pas avec exclude_booking_id")
        if rules is None:
            rules = preloaded.rules
        exceptions, busy = preloaded.exceptions, preloaded.busy
    else:
        if rules is None:
            rules = list(WeeklyAvailability.objects.filter(teacher=teacher).order_by("weekday", "start_time"))
        exceptions = list(_exceptions_between([teacher.pk], range_start, range_end))
        busy = list(
            _busy_between([teacher.pk], range_start, range_end)
            .exclude(pk=exclude_booking_id)
            .values_list(*BUSY_FIELDS)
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
        [(e.starts_at, e.ends_at, e) for e in exceptions if e.kind == AvailabilityException.Kind.OPEN],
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
    invalid_logged = False  # garde-fou de durée : une seule ligne de journal par calcul
    day = first_day
    while day <= last_day:
        blocks = day_blocks(_day_parts(day, rules, openings.get(day, ()), teacher.default_duration))

        day_closures = closures.get(day, ())
        day_personal = personal.get(day, ())
        day_busy = busy.get(day, ())
        day_priority = priority_openings.get(day, ())
        slots = []
        if not (enforce_horizon and day > horizon_day):
            # Blocs de même durée : un bloc continu = une seule grille, partie de son début, à sa durée. Les créneaux
            # d'une journée ne se chevauchent donc jamais (un professeur ne peut pas être à deux endroits à la fois).
            for block in blocks:
                start, end = block.starts_at, block.ends_at
                step = forced_step or dt.timedelta(minutes=block.minutes or 0)
                if step <= dt.timedelta(0):
                    # Garde-fou (MET-05) : une durée nulle ou négative ferait tourner la boucle sans fin (le curseur
                    # n'avancerait pas). La base l'interdit depuis la migration 0045 ; on ne propose aucun créneau.
                    if not invalid_logged:
                        logger.error("Durée invalide (%s) pour le professeur %s : bloc ignoré.", step, teacher.pk)
                        invalid_logged = True
                    continue
                # On avance en TEMPS RÉEL (UTC) et non en heure murale : « 02:30 + 30 min » le dernier dimanche
                # de mars n'existe pas, et celui d'octobre existe deux fois. En UTC, chaque créneau dure
                # exactement la durée demandée ; l'heure manquante de mars est sautée, l'heure doublée
                # d'octobre donne deux créneaux distincts (décalages +02:00 puis +01:00).
                cursor = start
                while cursor + step <= end:
                    candidate_end = cursor + step
                    too_soon = cursor <= now or (earliest is not None and cursor < earliest)
                    if not too_soon and not any(_overlaps(cursor, candidate_end, s, e) for s, e in day_closures):
                        personal_here = tuple(
                            item[2] for item in day_personal if _overlaps(cursor, candidate_end, item[0], item[1])
                        )
                        taken = [item for item in day_busy if _overlaps(cursor, candidate_end, item[0], item[1])]
                        slot = None
                        if include_personal or not personal_here:
                            slot = _slot(cursor, candidate_end, day_priority, taken, now, include_replaceable)
                        if slot is not None:
                            if personal_here:
                                slot = replace(slot, personal=personal_here)
                            slots.append(slot)
                    cursor = candidate_end
        # Tri sur l'INSTANT (UTC) : entre deux heures du même fuseau, Python compare l'heure murale, et l'heure répétée
        # d'octobre mettait « 02:00 (+01:00) » avant « 02:30 (+02:00) ».
        result[day] = sorted(slots, key=lambda slot: slot.starts_at.astimezone(dt.timezone.utc))
        day += dt.timedelta(days=1)
    return result


# Champs d'un rendez-vous qui occupe son créneau, tels que free_slots_by_day les lit.
BUSY_FIELDS = ("starts_at", "ends_at", "pk", "priority_answer", "status", "anonymized_at")


def _exceptions_between(teacher_ids, range_start, range_end):
    """Ouvertures et fermetures ponctuelles de ces professeurs qui recouvrent [range_start, range_end[."""
    return AvailabilityException.objects.filter(
        teacher_id__in=teacher_ids, starts_at__lt=range_end, ends_at__gt=range_start
    )


def _busy_between(teacher_ids, range_start, range_end):
    """Rendez-vous de ces professeurs qui occupent leur créneau (ni annulés, ni demandes prioritaires à confirmer,
    Booking.CLAIM) et recouvrent [range_start, range_end[."""
    return Booking.objects.filter(
        teacher_id__in=teacher_ids, starts_at__lt=range_end, ends_at__gt=range_start
    ).exclude(status__in=Booking.FREEING_STATUSES)


@dataclass(frozen=True)
class Preloaded:
    """Ce que free_slots_by_day lit pour UN professeur, lu d'avance (preload_teachers)."""

    rules: list
    exceptions: list
    busy: list


def preload_teachers(teacher_ids, first_day, last_day):
    """{professeur: Preloaded} pour la période de first_day à last_day inclus, en trois requêtes pour tous les
    professeurs (audit MET-06 : le rapport « Remplissage » en faisait trois par professeur). Mêmes filtres que
    free_slots_by_day : le résultat est identique à une lecture professeur par professeur."""
    teacher_ids = list(teacher_ids)
    range_start, _ = timeutils.day_bounds(first_day)
    _, range_end = timeutils.day_bounds(last_day)
    rules, exceptions, busy = defaultdict(list), defaultdict(list), defaultdict(list)
    for rule in WeeklyAvailability.objects.filter(teacher_id__in=teacher_ids).order_by("weekday", "start_time", "pk"):
        rules[rule.teacher_id].append(rule)
    for item in _exceptions_between(teacher_ids, range_start, range_end).order_by("starts_at", "pk"):
        exceptions[item.teacher_id].append(item)
    for teacher_id, *values in _busy_between(teacher_ids, range_start, range_end).order_by("pk").values_list(
        "teacher_id", *BUSY_FIELDS
    ):
        busy[teacher_id].append(tuple(values))
    return {
        teacher_id: Preloaded(rules[teacher_id], exceptions[teacher_id], busy[teacher_id])
        for teacher_id in teacher_ids
    }


def merge_ranges(ranges):
    """Plages (début, fin) fusionnées quand elles se chevauchent ou se touchent : [(début, fin), …] en UTC, dans
    l'ordre. Une plage vide (fin au plus tard à son début, par exemple dans l'heure qui n'existe pas en mars) est
    ignorée. Comparaison en UTC : deux heures du même fuseau se comparent à l'heure murale en Python."""
    utc = dt.timezone.utc
    merged = []
    for start, end in sorted((start.astimezone(utc), end.astimezone(utc)) for start, end in ranges):
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


# Sorte d'une plage : à début égal, l'horaire habituel passe avant l'ouverture ponctuelle (_resolve_parts).
WEEKLY = "weekly"
OPENING = "opening"


@dataclass(frozen=True)
class DayPart:
    """Une plage d'un jour, avant fermetures et rendez-vous : horaire habituel en vigueur ce jour-là, ou ouverture
    ponctuelle bornée à la journée. Instants en UTC ; `minutes` : sa durée d'un rendez-vous (la sienne, sinon celle du
    professeur) ; `item` : l'horaire (WeeklyAvailability) ou l'ouverture (AvailabilityException), None pour une
    plage sans objet enregistré."""

    starts_at: dt.datetime
    ends_at: dt.datetime
    minutes: int
    kind: str = OPENING
    item: object = None

    @property
    def order(self):
        """Ordre de traitement : début, puis l'horaire habituel avant l'ouverture, puis l'identifiant (déterministe)."""
        return (self.starts_at, 0 if self.kind == WEEKLY else 1, getattr(self.item, "pk", None) or 0, self.ends_at)


@dataclass(frozen=True)
class Block:
    """Bloc continu d'un jour : plages de même durée qui se chevauchent ou se touchent, fusionnées. Une seule grille,
    à partir de son début, de `minutes` en `minutes` (instants UTC)."""

    starts_at: dt.datetime
    ends_at: dt.datetime
    minutes: int

    def contains(self, moment):
        return self.starts_at <= moment.astimezone(dt.timezone.utc) < self.ends_at

    @property
    def local_start(self):
        return timeutils.to_local(self.starts_at)

    @property
    def local_end(self):
        return timeutils.to_local(self.ends_at)


@dataclass(frozen=True)
class Overlap:
    """Deux plages d'un même jour, de durées différentes, qui se chevauchent (données anciennes ou importées) :
    `kept` garde ses heures, `cut` commence à sa fin (ou disparaît s'il ne reste rien)."""

    kept: DayPart
    cut: DayPart


def _day_parts(day, rules, day_openings, default_minutes):
    """Plages du jour `day` (heure de Paris), avant fermetures et rendez-vous : horaires habituels en vigueur ce
    jour-là et ouvertures ponctuelles (bornées à la journée), chacune avec sa durée. Liste de DayPart, instants UTC.

    `day_openings` : éléments (début, fin) ou (début, fin, ouverture) ; sans l'ouverture, la plage prend la durée
    habituelle `default_minutes`.
    """
    utc = dt.timezone.utc
    day_start, day_end = timeutils.day_bounds(day)
    parts = []
    for rule in rules:
        if rule.weekday != day.weekday():
            continue
        if rule.valid_from and day < rule.valid_from:
            continue
        if rule.valid_until and day > rule.valid_until:
            continue
        start, end = timeutils.aware(day, rule.start_time), timeutils.aware(day, rule.end_time)
        minutes = getattr(rule, "duration", None) or default_minutes
        parts.append(DayPart(start.astimezone(utc), end.astimezone(utc), minutes, WEEKLY, rule))
    for entry in day_openings:
        start, end = entry[0], entry[1]
        item = entry[2] if len(entry) > 2 else None
        if _overlaps(start, end, day_start, day_end):
            minutes = getattr(item, "duration", None) or default_minutes
            parts.append(
                DayPart(
                    max(start, day_start).astimezone(utc), min(end, day_end).astimezone(utc), minutes, OPENING, item
                )
            )
    return parts


def _resolve_parts(parts):
    """Plages gardées (DayPart, heures éventuellement raccourcies) et chevauchements de durées différentes (Overlap).

    Règle pour des données anciennes ou importées (les formulaires n'enregistrent jamais deux durées différentes sur
    les mêmes heures) : les plages sont prises dans l'ordre de leur début (à début égal, l'horaire habituel d'abord) ;
    une plage qui chevauche une plage déjà gardée d'une AUTRE durée commence à la fin de celle-ci, ou disparaît s'il
    ne lui reste rien. Deux plages de même durée qui se chevauchent sont gardées telles quelles (day_blocks les
    fusionne). Plage vide (heure qui n'existe pas en mars) : ignorée.
    """
    kept, overlaps = [], []
    for part in sorted(parts, key=lambda item: item.order):
        start, end = part.starts_at, part.ends_at
        if end <= start:
            continue
        first = None
        while start < end:
            clashes = [
                other for other in kept
                if other.minutes != part.minutes and other.starts_at < end and start < other.ends_at
            ]
            if not clashes:
                break
            first = first or min(clashes, key=lambda other: other.order)
            start = max(other.ends_at for other in clashes)
        if first is not None:
            overlaps.append(Overlap(first, part))
        if start < end:
            kept.append(replace(part, starts_at=start))
    return kept, overlaps


def day_blocks(parts):
    """Blocs du jour (Block), dans l'ordre : plages gardées (_resolve_parts) fusionnées quand elles se chevauchent ou
    se touchent ET ont la même durée. Deux plages de durées différentes qui se touchent restent deux blocs."""
    kept, _overlaps = _resolve_parts(parts)
    blocks = []
    for part in sorted(kept, key=lambda item: (item.starts_at, item.ends_at)):
        last = blocks[-1] if blocks else None
        if last is not None and last.minutes == part.minutes and part.starts_at <= last.ends_at:
            blocks[-1] = Block(last.starts_at, max(last.ends_at, part.ends_at), last.minutes)
        else:
            blocks.append(Block(part.starts_at, part.ends_at, part.minutes))
    return blocks


def blocks_by_day(teacher, first_day, last_day, openings=None, rules=None):
    """Blocs (Block) du professeur, jour par jour, AVANT fermetures et rendez-vous : {date: [Block, …]}.

    Horaires habituels et ouvertures ponctuelles, chacun avec sa durée ; plages de même durée qui se touchent ou se
    chevauchent fusionnées (day_blocks). Deux requêtes, une seule si `openings` (ouvertures ponctuelles de ce
    professeur sur la période, déjà lues) est donné, aucune si `rules` (ses horaires habituels) l'est aussi.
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
        [(item.starts_at, item.ends_at, item) for item in openings if item.kind == AvailabilityException.Kind.OPEN],
        first_day,
        last_day,
    )
    result = {}
    day = first_day
    while day <= last_day:
        result[day] = day_blocks(_day_parts(day, rules, openings.get(day, ()), teacher.default_duration))
        day += dt.timedelta(days=1)
    return result


def block_at(blocks, moment):
    """Bloc (Block) qui contient l'instant `moment`, ou None (heure hors des horaires de ce jour-là)."""
    return next((block for block in blocks if block.contains(moment)), None)


def opening_hours_by_day(teacher, first_day, last_day, openings=None, rules=None):
    """Heures d'ouverture du professeur, jour par jour, AVANT fermetures et rendez-vous : {date: [(début, fin), …]}.

    Horaires habituels et ouvertures ponctuelles, plages qui se touchent ou se chevauchent fusionnées, quelle que soit
    leur durée, instants en UTC. Sert à l'agenda des agents : une fermeture n'y est dessinée que sur ces heures-là
    (« fermé » n'a de sens que là où des créneaux auraient été proposés). Mêmes requêtes que blocks_by_day.
    """
    by_day = blocks_by_day(teacher, first_day, last_day, openings=openings, rules=rules)
    return {day: merge_ranges((block.starts_at, block.ends_at) for block in blocks) for day, blocks in by_day.items()}


@dataclass(frozen=True)
class Misalignment:
    """Ouverture ponctuelle dont les heures ne tombent pas sur le découpage de sa journée (opening_misalignment).

    `grid_start` : début du découpage (début du bloc continu formé par les AUTRES plages du jour qu'elle chevauche ou
    touche), heure de Paris ; `duration` : minutes entre deux débuts de créneau ; `proposed` : (début, fin) alignés,
    heure de Paris, à proposer à l'agent, ou None quand aucune proposition sûre n'existe.
    """

    day: dt.date
    starts_at: dt.datetime
    ends_at: dt.datetime
    grid_start: dt.datetime
    duration: int
    proposed: tuple | None

    @property
    def grid_start_label(self):
        return timeutils.format_time(self.grid_start)

    @property
    def proposed_label(self):
        """« 14:30 – 15:00 » (heure de Paris), ou "" sans proposition."""
        if self.proposed is None:
            return ""
        return f"{timeutils.format_time(self.proposed[0])} – {timeutils.format_time(self.proposed[1])}"


def _misalignment(day, starts_at, ends_at, other_ranges, duration):
    """Calcul pur de opening_misalignment : `other_ranges` = plages (début, fin) des AUTRES plages du jour.

    L'ouverture ne pose aucun problème si elle ne chevauche ni ne touche aucune autre plage (son bloc est découpé à
    partir de son propre début), ou si son début ET sa fin tombent sur le découpage du bloc qu'elle rejoint : début du
    bloc + n × durée, en temps réel (UTC, comme free_slots_by_day), n pouvant être négatif quand elle commence avant
    les horaires habituels. Une fin égale à la fin d'une de ces plages est acceptée : elle ne change rien à ce qui est
    proposé.

    Proposition, dans le sens le plus sûr (jamais plus de temps que demandé) : début reporté au découpage suivant, fin
    avancée au découpage précédent. S'il ne reste pas un créneau entier, un seul créneau du découpage : celui qui
    recouvre le plus les heures demandées (à égalité, le plus tardif, qui ne commence pas avant l'heure demandée) ;
    c'est le seul cas où la fin proposée peut dépasser la fin demandée, pour finir sur une limite de créneau.
    """
    utc = dt.timezone.utc
    step = dt.timedelta(minutes=duration)
    start, end = starts_at.astimezone(utc), ends_at.astimezone(utc)
    if end <= start:
        return None
    touched = [(first, last) for first, last in merge_ranges(other_ranges) if first <= end and start <= last]
    if not touched:
        return None
    anchor = touched[0][0]

    def on_grid(moment):
        return (moment - anchor) % step == dt.timedelta(0)

    start_ok = on_grid(start)
    end_ok = on_grid(end) or any(end == last for _first, last in touched)
    if start_ok and end_ok:
        return None
    new_start = start if start_ok else anchor + ((start - anchor) // step + 1) * step
    new_end = end if end_ok else anchor + ((end - anchor) // step) * step
    if new_end <= new_start:
        cell = anchor + ((start - anchor) // step) * step

        def covered(cell_start):
            return min(end, cell_start + step) - max(start, cell_start)

        new_start = cell if covered(cell) > covered(cell + step) else cell + step
        new_end = new_start + step
    return Misalignment(
        day=day,
        starts_at=starts_at,
        ends_at=ends_at,
        grid_start=timeutils.to_local(anchor),
        duration=duration,
        proposed=(timeutils.to_local(new_start), timeutils.to_local(new_end)),
    )


def _other_parts(teacher, day, rules, openings, exclude_ids):
    """Plages du jour `day` (DayPart) autres que les ouvertures `exclude_ids` : horaires habituels en vigueur et
    autres ouvertures ponctuelles. `rules` / `openings` : déjà lus, sinon lus ici (deux requêtes)."""
    day_start, day_end = timeutils.day_bounds(day)
    if rules is None:
        rules = list(WeeklyAvailability.objects.filter(teacher=teacher))
    if openings is None:
        openings = AvailabilityException.objects.filter(
            teacher=teacher, kind=AvailabilityException.Kind.OPEN, starts_at__lt=day_end, ends_at__gt=day_start
        )
    excluded = set(exclude_ids)
    others = [
        (item.starts_at, item.ends_at, item)
        for item in openings
        if item.kind == AvailabilityException.Kind.OPEN
        and item.pk not in excluded
        and _overlaps(item.starts_at, item.ends_at, day_start, day_end)
    ]
    return _day_parts(day, rules, others, teacher.default_duration)


def _single_day(starts_at, ends_at):
    """Le jour (heure de Paris) d'une plage qui ne dépasse pas minuit, sinon None (pas vérifiée ici)."""
    utc = dt.timezone.utc
    day = timeutils.to_local(starts_at).date()
    if ends_at.astimezone(utc) > timeutils.day_bounds(day)[1].astimezone(utc):
        return None
    return day


def opening_misalignment(teacher, starts_at, ends_at, *, exclude_ids=(), duration=None, rules=None, openings=None):
    """Les heures d'une ouverture ponctuelle [starts_at, ends_at) tombent-elles sur le découpage de sa journée ?

    None si oui (ou si elle ne touche aucune autre plage DE MÊME DURÉE ce jour-là), sinon Misalignment avec des heures
    alignées à proposer. `duration` : durée d'un rendez-vous de cette ouverture (None : durée habituelle du
    professeur). Les autres plages : horaires habituels en vigueur ce jour-là et autres ouvertures (celles de
    `exclude_ids` mises à part : l'ouverture modifiée elle-même, ou toute sa série), de la même durée : une plage d'une
    autre durée forme son propre bloc (day_blocks) ; si elle chevauche l'ouverture, c'est opening_duration_clash qui
    le dit. Fermetures, rendez-vous et créneaux personnels ne changent pas le découpage : ils n'entrent pas en compte.
    Une ouverture sur plusieurs jours n'est pas vérifiée ici (free_slots_by_day reste le garde-fou). `rules`
    (horaires habituels du professeur) et `openings` (ses ouvertures, sur au moins cette journée) évitent les
    requêtes quand on vérifie plusieurs dates.
    """
    duration = duration or teacher.default_duration
    day = _single_day(starts_at, ends_at)
    if day is None:
        return None
    kept, _overlaps = _resolve_parts(_other_parts(teacher, day, rules, openings, exclude_ids))
    other_ranges = [(part.starts_at, part.ends_at) for part in kept if part.minutes == duration]
    found = _misalignment(day, starts_at, ends_at, other_ranges, duration)
    # La proposition doit elle-même tomber sur le découpage : plus courte, elle peut ne plus toucher les mêmes plages
    # (ouverture à cheval sur deux plages découpées différemment). Deux reprises au plus, sinon pas de proposition.
    for _attempt in range(2):
        if found is None or found.proposed is None:
            return found
        again = _misalignment(day, found.proposed[0], found.proposed[1], other_ranges, duration)
        if again is None:
            return found
        found = replace(found, proposed=again.proposed)
    return replace(found, proposed=None)


@dataclass(frozen=True)
class OpenSpan:
    """Heures déjà ouvertes un jour donné, avec leur durée d'un rendez-vous (heure de Paris). `weekly` : ces heures
    comprennent des horaires habituels (la page « Disponibilités » propose alors aussi de les modifier)."""

    starts_at: dt.datetime
    ends_at: dt.datetime
    minutes: int
    weekly: bool = False

    @property
    def label(self):
        """« de 14:00 à 16:00 »."""
        return f"de {timeutils.format_time(self.starts_at)} à {timeutils.format_time(self.ends_at)}"


@dataclass(frozen=True)
class DurationClash:
    """Plage [starts_at, ends_at) d'une durée `minutes` qui chevauche, ce jour-là, des heures déjà ouvertes avec une
    AUTRE durée (`spans`, OpenSpan, dans l'ordre).

    `same` : heures de MÊME durée qu'elle chevauche aussi (OpenSpan). Elles comptent parmi les durées déjà en place :
    9:00-12:00 en 15 minutes et 14:00-16:00 en 1 heure, saisie 11:00-15:00 en 15 minutes. Sans elles, le formulaire
    proposerait 1 heure, puis 15 minutes au second envoi, et ainsi de suite sans fin.

    `offered` : ce que les familles voient vraiment sur les heures de cette plage (OpenSpan bornés à ses heures), pour
    une plage déjà enregistrée (duration_conflicts) ; vide sinon. À début égal, par exemple, les horaires habituels
    l'emportent (_resolve_parts) : des créneaux prioritaires d'une heure posés sur des horaires de 30 minutes sont
    proposés en 30 minutes.
    """

    day: dt.date
    starts_at: dt.datetime
    ends_at: dt.datetime
    minutes: int
    spans: tuple
    same: tuple = ()
    offered: tuple = ()

    @property
    def overlapped(self):
        """Toutes les heures déjà ouvertes que la plage chevauche (autre durée et même durée), dans l'ordre."""
        return tuple(sorted(self.spans + self.same, key=lambda span: span.starts_at))

    @property
    def durations_in_place(self):
        """Durées déjà en place sur les heures de la plage (ensemble)."""
        return frozenset(span.minutes for span in self.overlapped)

    @property
    def proposed_minutes(self):
        """La durée déjà en place si elle est la même sur toutes les heures chevauchées (le formulaire la propose),
        sinon None : aucune durée ne convient, il faut changer les heures."""
        values = self.durations_in_place
        return next(iter(values)) if len(values) == 1 else None

    @property
    def weekly(self):
        """Vrai si des horaires habituels font partie des heures d'une autre durée."""
        return any(span.weekly for span in self.spans)


def _blocks_with_kind(parts):
    """Blocs du jour (day_blocks) et, pour chacun, s'il contient des horaires habituels : [(Block, bool), …]."""
    kept, _overlaps = _resolve_parts(parts)
    result = []
    for block in day_blocks(parts):
        weekly = any(
            part.kind == WEEKLY
            and part.minutes == block.minutes
            and part.starts_at < block.ends_at
            and block.starts_at < part.ends_at
            for part in kept
        )
        result.append((block, weekly))
    return result


def _span(block, weekly=False, start=None, end=None):
    """OpenSpan d'un bloc, éventuellement borné à [start, end) (instants UTC), en heure de Paris."""
    starts_at = max(block.starts_at, start) if start is not None else block.starts_at
    ends_at = min(block.ends_at, end) if end is not None else block.ends_at
    return OpenSpan(timeutils.to_local(starts_at), timeutils.to_local(ends_at), block.minutes, weekly)


def opening_duration_clash(teacher, starts_at, ends_at, *, minutes=None, exclude_ids=(), rules=None, openings=None):
    """Les heures [starts_at, ends_at) d'une ouverture de durée `minutes` (None : durée habituelle du professeur)
    chevauchent-elles des heures déjà ouvertes ce jour-là avec une autre durée ? DurationClash si oui, sinon None.

    Deux durées différentes sur les mêmes heures d'un même jour ne s'enregistrent jamais (un professeur ne peut pas
    être à deux endroits à la fois) : le formulaire propose alors la durée déjà en place, s'il n'y en a qu'une sur
    toutes les heures chevauchées (celles de même durée comprises, DurationClash.same). Toucher seulement (finir à
    14:00 quand les autres commencent à 14:00) est permis : chaque durée garde son bloc. Mêmes plages que
    opening_misalignment (`exclude_ids`, `rules`, `openings`) ; une ouverture sur plusieurs jours n'est pas vérifiée.
    """
    utc = dt.timezone.utc
    minutes = minutes or teacher.default_duration
    day = _single_day(starts_at, ends_at)
    if day is None:
        return None
    start, end = starts_at.astimezone(utc), ends_at.astimezone(utc)
    overlapping = [
        (block, weekly)
        for block, weekly in _blocks_with_kind(_other_parts(teacher, day, rules, openings, exclude_ids))
        if block.starts_at < end and start < block.ends_at
    ]
    spans = tuple(_span(block, weekly) for block, weekly in overlapping if block.minutes != minutes)
    if not spans:
        return None
    same = tuple(_span(block, weekly) for block, weekly in overlapping if block.minutes == minutes)
    return DurationClash(day, timeutils.to_local(starts_at), timeutils.to_local(ends_at), minutes, spans, same)


def _offered(teacher, item, rules, items):
    """Ce que les familles voient sur les heures d'une ouverture déjà enregistrée : blocs de sa journée (elle comprise,
    _resolve_parts tranche les chevauchements de durées différentes) bornés à ses heures, OpenSpan dans l'ordre."""
    utc = dt.timezone.utc
    day = _single_day(item.starts_at, item.ends_at)
    if day is None:
        return ()
    start, end = item.starts_at.astimezone(utc), item.ends_at.astimezone(utc)
    return tuple(
        _span(block, weekly, start, end)
        for block, weekly in _blocks_with_kind(_other_parts(teacher, day, rules, items, ()))
        if block.starts_at < end and start < block.ends_at
    )


def opening_conflict(teacher, item, *, rules=None, openings=None):
    """Ouverture déjà enregistrée (`item`) qui chevauche des heures d'une autre durée : DurationClash, avec ce que les
    familles voient vraiment sur ses heures (`offered`), sinon None. `rules` (horaires habituels du professeur) et
    `openings` (ses ouvertures, sur au moins cette journée, `item` compris) évitent les requêtes."""
    clash = opening_duration_clash(
        teacher, item.starts_at, item.ends_at, minutes=item.slot_minutes(teacher), exclude_ids={item.pk},
        rules=rules, openings=openings,
    )
    if clash is None:
        return None
    return replace(clash, offered=_offered(teacher, item, rules, openings))


def offered_text(spans):
    """Ce que voient les familles (OpenSpan, dans l'ordre) : « des rendez-vous de 30 minutes », ou « des rendez-vous
    d'une heure de 13:00 à 14:00, puis de 30 minutes de 14:00 à 16:00 »."""
    if not spans:
        return ""
    if len({span.minutes for span in spans}) == 1:
        return f"des rendez-vous {of_duration(spans[0].minutes)}"
    return "des rendez-vous " + ", puis ".join(f"{of_duration(span.minutes)} {span.label}" for span in spans)


def _future_openings(teacher, now):
    """(horaires habituels, ouvertures pas terminées avant le début de la journée) du professeur. Deux requêtes.
    Les ouvertures du jour déjà terminées sont comprises : elles font partie du découpage de la journée."""
    today_start = timeutils.day_bounds(timeutils.local_today(now))[0]
    rules = list(WeeklyAvailability.objects.filter(teacher=teacher))
    items = list(
        AvailabilityException.objects.filter(
            teacher=teacher, kind=AvailabilityException.Kind.OPEN, ends_at__gt=today_start
        ).order_by("starts_at", "pk")
    )
    return rules, items


def misaligned_openings(teacher, now):
    """Ouvertures ponctuelles pas encore terminées de ce professeur dont les heures ne tombent pas sur le découpage
    de leur journée : [(ouverture, Misalignment), …] dans l'ordre. Deux requêtes.

    Sert à les signaler dans la page « Disponibilités » et après un changement d'horaire habituel ou de durée : leurs
    créneaux suivent le découpage de la journée (free_slots_by_day), l'agent ajuste leurs heures pour qu'elles disent
    la même chose. Chaque ouverture est vérifiée avec SA durée ; une ouverture qui chevauche des heures d'une autre
    durée est signalée par duration_conflicts, pas ici.
    """
    rules, items = _future_openings(teacher, now)
    found = []
    for item in items:
        if item.ends_at <= now:
            continue
        options = {"exclude_ids": {item.pk}, "rules": rules, "openings": items}
        minutes = item.slot_minutes(teacher)
        if opening_duration_clash(teacher, item.starts_at, item.ends_at, minutes=minutes, **options) is not None:
            continue
        problem = opening_misalignment(teacher, item.starts_at, item.ends_at, duration=minutes, **options)
        if problem is not None:
            found.append((item, problem))
    return found


@dataclass(frozen=True)
class WeeklyClash:
    """Deux horaires habituels d'un même jour, valables en même temps, qui se chevauchent avec des durées différentes
    (données anciennes : le formulaire refuse deux horaires qui se chevauchent). Le premier (`kept`) garde ses heures,
    le second (`cut`) commence à sa fin (_resolve_parts)."""

    kept: object
    cut: object


@dataclass
class DurationConflicts:
    """Plages enregistrées qui chevauchent d'autres heures avec une autre durée (duration_conflicts).

    `weekly` : {identifiant d'horaire habituel : [WeeklyClash, …]} ; `openings` : {identifiant d'ouverture :
    DurationClash}."""

    weekly: dict
    openings: dict

    @property
    def count(self):
        return len(self.weekly) + len(self.openings)

    def __bool__(self):
        return bool(self.weekly or self.openings)


def _validity_overlaps(first, second):
    """Les périodes de validité de deux horaires habituels se recoupent-elles ? (borne vide : sans limite)."""
    starts_before = second.valid_until is None or first.valid_from is None or first.valid_from <= second.valid_until
    ends_after = first.valid_until is None or second.valid_from is None or second.valid_from <= first.valid_until
    return starts_before and ends_after


def duration_conflicts(teacher, now):
    """Horaires habituels et ouvertures pas encore terminées qui chevauchent d'autres heures avec une AUTRE durée
    (DurationConflicts). Deux requêtes.

    Les formulaires ne l'enregistrent jamais ; cela arrive avec des données anciennes ou importées, ou quand la durée
    habituelle du professeur change (une plage sans durée propre la suit). Les créneaux proposés suivent alors une
    règle déterministe (_resolve_parts) ; la page « Disponibilités » signale chaque cas et dit quoi faire.
    """
    rules, items = _future_openings(teacher, now)
    weekly = {}
    for index, first in enumerate(rules):
        for second in rules[index + 1:]:
            if first.weekday != second.weekday or first.slot_minutes(teacher) == second.slot_minutes(teacher):
                continue
            if not (first.start_time < second.end_time and second.start_time < first.end_time):
                continue
            if not _validity_overlaps(first, second):
                continue
            kept, cut = sorted((first, second), key=lambda rule: (rule.start_time, rule.pk))
            clash = WeeklyClash(kept, cut)
            weekly.setdefault(first.pk, []).append(clash)
            weekly.setdefault(second.pk, []).append(clash)
    openings = {}
    for item in items:
        if item.ends_at <= now:
            continue
        clash = opening_conflict(teacher, item, rules=rules, openings=items)
        if clash is not None:
            openings[item.pk] = clash
    return DurationConflicts(weekly, openings)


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
class DurationChange:
    """Créneaux libres à venir d'un même jour dont la durée changerait (slot_duration_changes) : de `starts_at` à
    `ends_at` (heure de Paris), des rendez-vous de `before` minutes deviendraient des rendez-vous de `after` minutes
    (tuple trié ; une seule durée, sauf découpage très inhabituel)."""

    day: dt.date
    starts_at: dt.datetime
    ends_at: dt.datetime
    before: int
    after: tuple

    @property
    def period_label(self):
        """« de 14:00 à 16:00 » (heure de Paris)."""
        return f"de {timeutils.format_time(self.starts_at)} à {timeutils.format_time(self.ends_at)}"

    @property
    def after_text(self):
        """« de 30 minutes », « d'une heure », « de 15 minutes ou 30 minutes »."""
        if len(self.after) == 1:
            return of_duration(self.after[0])
        return f"de {durations_text(self.after)}"

    @property
    def before_text(self):
        """« de 30 minutes », « d'une heure »."""
        return of_duration(self.before)

    @property
    def key(self):
        """Texte stable qui décrit ce changement (instants UTC, durées) : sert à l'empreinte de la liste."""
        utc = dt.timezone.utc
        start, end = self.starts_at.astimezone(utc).isoformat(), self.ends_at.astimezone(utc).isoformat()
        return f"{start}/{end}/{self.before}/{'+'.join(str(minutes) for minutes in self.after)}"


def slot_duration_changes(before, after):
    """Créneaux libres de `before` dont la durée n'est plus la même dans `after` (deux résultats de free_slots_by_day,
    {date: [Slot, …]}) : [DurationChange, …], dans l'ordre.

    Un créneau d'avant change de durée quand des créneaux d'après le recouvrent avec une autre durée : les mêmes heures
    sont proposées aux familles, découpées autrement. Ne sont PAS des changements de durée : un créneau qui disparaît
    (heures retirées, fermeture, rendez-vous pris entre-temps), un créneau nouveau, un créneau décalé qui garde sa
    durée. Les créneaux voisins d'un même jour qui changent de la même façon forment une seule période (« de 14:00 à
    16:00 »). Comparaisons en UTC (heure répétée d'octobre).
    """
    utc = dt.timezone.utc
    found = []  # [jour, début, fin, durée avant, durées après], instants UTC
    for day in sorted(before):
        later = [
            (slot.starts_at.astimezone(utc), slot.ends_at.astimezone(utc), slot.duration) for slot in after.get(day, ())
        ]
        current = None
        for slot in before[day]:
            start, end = slot.starts_at.astimezone(utc), slot.ends_at.astimezone(utc)
            durations = {minutes for first, last, minutes in later if first < end and start < last}
            new = tuple(sorted(minutes for minutes in durations if minutes != slot.duration))
            if not new:
                current = None
                continue
            if current is not None and current[2] == start and (current[3], current[4]) == (slot.duration, new):
                current[2] = end
                continue
            current = [day, start, end, slot.duration, new]
            found.append(current)
    return [
        DurationChange(day, timeutils.to_local(start), timeutils.to_local(end), minutes, new)
        for day, start, end, minutes, new in found
    ]


def weekly_duration_changes(teacher, proposed, *, replaced=None, now=None, settings=None):
    """Créneaux libres à venir, dans l'horizon de réservation, dont la durée changerait pour les familles si les
    horaires habituels `proposed` (WeeklyAvailability pas enregistré) étaient enregistrés à la place de l'horaire
    `replaced` (son identifiant ; None pour un ajout) : [DurationChange, …], vide s'il n'y en a pas. Rien n'est écrit.

    Ce que voient les familles est calculé deux fois par free_slots_by_day, avec les horaires habituels de la base puis
    avec les horaires proposés : mêmes règles que les créneaux réellement proposés (blocs de même durée, conflit de
    durées tranché par _resolve_parts, fermetures, rendez-vous, créneaux personnels bloquants), donc le formulaire des
    horaires habituels annonce exactement ce qui changera. Les rendez-vous déjà pris, eux, gardent leur durée. Le même
    nombre de requêtes (six ou sept) quelle que soit la longueur de l'horizon.
    """
    now = now or timeutils.now()
    settings = settings or SiteSettings.load()
    first_day = timeutils.local_today(now)
    last_day = first_day + dt.timedelta(days=settings.booking_horizon_days)
    rules = list(WeeklyAvailability.objects.filter(teacher=teacher))
    proposed_rules = [rule for rule in rules if replaced is None or rule.pk != replaced] + [proposed]
    range_start, _ = timeutils.day_bounds(first_day)
    _, range_end = timeutils.day_bounds(last_day)
    blocks = blocking_personal_slots([teacher.pk], range_start, range_end).get(teacher.pk, [])
    options = {"now": now, "settings": settings, "personal_blocks": blocks}
    before = free_slots_by_day(teacher, first_day, last_day, rules=rules, **options)
    after = free_slots_by_day(teacher, first_day, last_day, rules=proposed_rules, **options)
    return slot_duration_changes(before, after)


def duration_changes_key(changes):
    """Empreinte courte d'une liste de DurationChange. Le formulaire des horaires habituels la renvoie avec
    « Enregistrer quand même » : le serveur recalcule la liste et n'enregistre que si elle est restée la même (sinon il
    la montre de nouveau). Ce n'est pas un secret : l'agent a de toute façon le droit d'enregistrer ces horaires."""
    text = ";".join(change.key for change in changes)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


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
