"""Créneaux personnels de l'agenda (core.models.PersonalSlot) : ajout, modification, suppression.

Règles (demande du propriétaire) :
- un créneau personnel n'est vu que des agents qui voient l'agenda du professeur, jamais des familles ; seuls les
  agents qui GÈRENT cet agenda l'ajoutent, le modifient ou le suppriment (les vues le vérifient avec
  core.permissions avant d'appeler ce module) ;
- « Bloquer les réservations » (coché par défaut) : ses heures ne sont plus proposées aux familles
  (core/services/availability.py). Posé sur des rendez-vous déjà pris, il ne les annule JAMAIS : l'agent voit d'abord
  la liste de ces rendez-vous et confirme (BookingsUnderSlot). La liste est revérifiée sous le verrou du professeur :
  un rendez-vous pris entre l'affichage et la confirmation est montré à son tour, rien n'est enregistré sans lui. Les
  demandes prioritaires à confirmer sur ces heures sont dans la même liste : elles n'aboutiront pas tant que le
  blocage reste (STATUSES_UNDER) ;
- non bloquant : une simple note, qui ne change rien aux créneaux.

Chaque écriture se fait dans une transaction, sous le verrou du professeur (même verrou que la réservation d'un
rendez-vous, core.services.booking) : une famille ne peut pas réserver une heure pendant qu'elle est bloquée, et la
liste des rendez-vous montrée à l'agent est exacte au moment de l'enregistrement. Ordre des verrous : professeur, puis
le créneau personnel (comme « professeur puis rendez-vous » ailleurs).
"""

import datetime as dt
from dataclasses import dataclass

from django.db import transaction

from core import timeutils
from core.models import AgendaCategory, Booking, PersonalSlot, Teacher
from core.services import categories, series


@dataclass(frozen=True)
class SlotValues:
    """Valeurs saisies pour un créneau personnel (formulaire déjà validé)."""

    starts_at: dt.datetime
    ends_at: dt.datetime
    title: str
    note: str = ""
    blocks_bookings: bool = True
    # Catégorie (None : « Personnel ») et couleur propre (« #rrggbb » ou vide), version 0.6.0. La catégorie doit être
    # commune ou propre à l'agenda du créneau (le formulaire le vérifie, et add / update le revérifient).
    category_id: int | None = None
    color: str = ""


class PersonalSlotError(Exception):
    """Refus d'une écriture : `message` est affichable tel quel à l'agent."""

    message = "Ce créneau personnel ne peut pas être enregistré."

    def __init__(self, message=None):
        super().__init__(message or self.message)
        if message:
            self.message = message


class SlotGone(PersonalSlotError):
    message = "Ce créneau personnel n'existe plus : il a été supprimé entre-temps."


class SlotChanged(PersonalSlotError):
    message = (
        "Ce créneau personnel a été modifié entre-temps par une autre personne. Voici sa version à jour : vérifiez-la "
        "avant de recommencer. Rien n'a été écrasé."
    )


class TeacherGone(PersonalSlotError):
    message = "Ce professeur n'existe plus."


class BookingsUnderSlot(PersonalSlotError):
    """Créneau bloquant posé sur des rendez-vous à venir : rien n'est enregistré avant la confirmation de l'agent.

    `bookings` : ces rendez-vous (sans coordonnées) ; `changed` : vrai si l'agent avait déjà confirmé une AUTRE liste
    (un rendez-vous a été pris entre-temps), pour le lui dire.
    """

    message = "Des rendez-vous sont déjà pris sur ce créneau."

    def __init__(self, bookings, changed=False):
        super().__init__()
        self.bookings = bookings
        self.changed = changed


# Ce que l'agent doit voir avant de bloquer des heures : les rendez-vous qui occupent leur créneau (confirmés ou en
# attente de confirmation : ils restent en place) et les demandes prioritaires qui attendent la confirmation de la
# famille. Une demande n'occupe pas le créneau, mais sa confirmation recalcule le créneau comme pour une famille
# (core.services.booking.confirm_claim, sans include_personal) : tant que ces heures sont bloquées, elle n'aboutit pas
# et la famille choisit un autre créneau. L'agent en est donc prévenu, comme des rendez-vous.
STATUSES_UNDER = (*Booking.UPCOMING_STATUSES, Booking.Status.CLAIM)


def bookings_under(teacher_id, starts_at, ends_at, now=None):
    """Rendez-vous à venir (ou en cours) d'un professeur qui chevauchent [starts_at, ends_at), demandes prioritaires
    à confirmer comprises (STATUSES_UNDER ; `is_claim` les distingue). Les coordonnées ne sont pas lues."""
    now = now or timeutils.now()
    return list(
        Booking.objects.filter(
            teacher_id=teacher_id,
            status__in=STATUSES_UNDER,
            starts_at__lt=ends_at,
            ends_at__gt=max(starts_at, now),
        )
        .select_related("teacher")
        .defer("email", "phone")
        .order_by("starts_at", "pk")
    )


def is_claim(booking):
    """Demande prioritaire à confirmer : elle n'aboutira pas tant qu'un créneau personnel bloque ses heures."""
    return booking.status == Booking.Status.CLAIM


def split_under(under):
    """(rendez-vous laissés en place, demandes prioritaires qui n'aboutiront pas si le blocage reste)."""
    return [booking for booking in under if not is_claim(booking)], [booking for booking in under if is_claim(booking)]


def journal_moment(moment):
    """Instant écrit dans le journal de sécurité : ISO 8601 en heure de Paris (affiché « 11/11/2026 10:00 »)."""
    return timeutils.to_local(moment).isoformat()


def snapshot(slot):
    """Valeurs d'un créneau personnel pour le journal de sécurité : horaires et blocage SEULEMENT.

    Le titre et la note (textes libres, qui peuvent citer une personne) ne sont jamais écrits au journal, gardé plus
    longtemps et ailleurs : « fields » dit seulement s'ils ont changé.
    """
    return {
        "starts_at": journal_moment(slot.starts_at),
        "ends_at": journal_moment(slot.ends_at),
        "blocks_bookings": slot.blocks_bookings,
    }


def _instant(moment):
    """Instant en UTC : deux datetimes du MÊME fuseau se comparent à l'heure murale en Python (heure d'octobre)."""
    return moment.astimezone(dt.timezone.utc)


def _comparable(value):
    return _instant(value) if isinstance(value, dt.datetime) else value


def _category(values, teacher_id):
    """Catégorie choisie, revérifiée sous le verrou du professeur (PersonalSlotError si elle ne convient plus)."""
    try:
        return categories.category_for(values.category_id, teacher_id)
    except categories.CategoryError as error:
        raise PersonalSlotError(error.message) from error


def _lock_teacher(teacher_id):
    teacher = Teacher.objects.select_for_update().filter(pk=teacher_id).first()
    if teacher is None:
        raise TeacherGone()
    return teacher


def _check_bookings(teacher_id, values, confirmed_ids, already, now):
    """Refuse (BookingsUnderSlot) un créneau bloquant posé sur des rendez-vous que l'agent n'a pas encore vus.

    `already` : rendez-vous déjà sous ce créneau AVANT la modification (s'il bloquait déjà) : l'agent les connaît, une
    simple correction du titre ne le prévient pas de nouveau. Renvoie les rendez-vous laissés sous le créneau.
    """
    if not values.blocks_bookings:
        return []
    under = bookings_under(teacher_id, values.starts_at, values.ends_at, now)
    new = [booking for booking in under if booking.pk not in already]
    if new and not {booking.pk for booking in new} <= set(confirmed_ids or ()):
        raise BookingsUnderSlot(new, changed=confirmed_ids is not None)
    return under


def add(teacher_id, values, *, user, confirmed_ids=None, now=None):
    """Ajoute un créneau personnel. Renvoie (créneau, rendez-vous laissés dessous).

    `confirmed_ids` : identifiants des rendez-vous que l'agent a vus et acceptés de laisser sous le créneau (None : il
    n'a encore rien confirmé).
    """
    now = now or timeutils.now()
    with transaction.atomic():
        teacher = _lock_teacher(teacher_id)
        category = _category(values, teacher.pk)
        under = _check_bookings(teacher.pk, values, confirmed_ids, set(), now)
        slot = PersonalSlot.objects.create(
            teacher=teacher,
            starts_at=values.starts_at,
            ends_at=values.ends_at,
            title=values.title,
            note=values.note,
            blocks_bookings=values.blocks_bookings,
            created_by=user if getattr(user, "pk", None) else None,
            category=category,
            color=categories.clean_color(values.color),
        )
    return slot, under


def update(slot_id, values, *, expected_updated_at=None, confirmed_ids=None, now=None):
    """Modifie un créneau personnel (son professeur ne change pas).

    Renvoie (créneau, valeurs avant, rendez-vous dessous, champs modifiés).

    `expected_updated_at` : date de dernière modification lue par l'agent ; si le créneau a été modifié depuis, rien
    n'est écrasé (SlotChanged).
    """
    now = now or timeutils.now()
    teacher_id = PersonalSlot.objects.filter(pk=slot_id).values_list("teacher_id", flat=True).first()
    if teacher_id is None:
        raise SlotGone()
    with transaction.atomic():
        _lock_teacher(teacher_id)
        slot = PersonalSlot.objects.select_for_update().filter(pk=slot_id, teacher_id=teacher_id).first()
        if slot is None:
            raise SlotGone()
        if expected_updated_at is not None and _instant(slot.updated_at) != _instant(expected_updated_at):
            raise SlotChanged()
        before = snapshot(slot)
        already = set()
        if slot.blocks_bookings:
            already = {booking.pk for booking in bookings_under(teacher_id, slot.starts_at, slot.ends_at, now)}
        category = _category(values, teacher_id)
        under = _check_bookings(teacher_id, values, confirmed_ids, already, now)
        fields = [
            name
            for name in ("starts_at", "ends_at", "title", "note", "blocks_bookings")
            if _comparable(getattr(slot, name)) != _comparable(getattr(values, name))
        ]
        for name in fields:
            setattr(slot, name, getattr(values, name))
        # Catégorie et couleur : présentation de l'agenda seulement, comptées à part (`look`) pour le journal.
        look = []
        if slot.category_id != (category.pk if category else None):
            slot.category = category
            look.append("category")
        color = categories.clean_color(values.color)
        if slot.color != color:
            slot.color = color
            look.append("color")
        if fields or look:
            slot.save(update_fields=[*fields, *look, "updated_at"])
        fields = [*fields, *look]
    return slot, before, under, fields


def delete(slot_id, *, expected_teacher_id=None):
    """Supprime un créneau personnel. Renvoie ses valeurs (journal) et son titre (message)."""
    teacher_id = PersonalSlot.objects.filter(pk=slot_id).values_list("teacher_id", flat=True).first()
    if teacher_id is None or (expected_teacher_id is not None and teacher_id != expected_teacher_id):
        raise SlotGone()
    with transaction.atomic():
        _lock_teacher(teacher_id)
        slot = PersonalSlot.objects.select_for_update().filter(pk=slot_id, teacher_id=teacher_id).first()
        if slot is None:
            raise SlotGone()
        values = snapshot(slot)
        slot.delete()
    return values


def blocks_between(teacher_id, starts_at, ends_at):
    """Vrai si un créneau personnel qui bloque les réservations chevauche [starts_at, ends_at) chez ce professeur."""
    return PersonalSlot.objects.filter(
        teacher_id=teacher_id, blocks_bookings=True, starts_at__lt=ends_at, ends_at__gt=starts_at
    ).exists()


def between(teacher_ids, starts_at, ends_at):
    """Créneaux personnels des professeurs donnés qui COMMENCENT dans [starts_at, ends_at) (agenda de la semaine)."""
    return list(
        PersonalSlot.objects.filter(teacher_id__in=teacher_ids, starts_at__gte=starts_at, starts_at__lt=ends_at)
        .select_related("teacher", "created_by", "category")
        .order_by("starts_at", "pk")
    )


def set_look(slot_id, *, category_id, color):
    """Catégorie et couleur propre d'un créneau personnel (page « Catégorie, couleur et rappel » de l'agenda).

    Sous le verrou du professeur puis du créneau, comme les autres écritures. Renvoie (créneau, champs modifiés).
    """
    teacher_id = PersonalSlot.objects.filter(pk=slot_id).values_list("teacher_id", flat=True).first()
    if teacher_id is None:
        raise SlotGone()
    with transaction.atomic():
        _lock_teacher(teacher_id)
        slot = PersonalSlot.objects.select_for_update().filter(pk=slot_id, teacher_id=teacher_id).first()
        if slot is None:
            raise SlotGone()
        category = _category(SlotValues(slot.starts_at, slot.ends_at, slot.title, category_id=category_id), teacher_id)
        color = categories.clean_color(color)
        fields = []
        if slot.category_id != (category.pk if category else None):
            slot.category = category
            fields.append("category")
        if slot.color != color:
            slot.color = color
            fields.append("color")
        if fields:
            slot.save(update_fields=[*fields, "updated_at"])
    return slot, fields


# ---------------------------------------------------------------------------
# Déplacer, étirer, copier, répéter chaque semaine (agenda « comme Outlook », version 0.6.0)
# ---------------------------------------------------------------------------


class PastMoment(PersonalSlotError):
    message = "Ce moment est déjà passé\u00a0: choisissez un moment à venir."


class EndBeforeStart(PersonalSlotError):
    message = "La fin doit être après le début."


def kept_category(category_id, teacher_id):
    """Catégorie gardée par une copie ou un changement d'agenda : commune, ou propre à l'agenda d'arrivée ; sinon None
    (la copie prend la catégorie de base, « Personnel »). Une catégorie propre à un autre agenda n'y est pas proposée.
    """
    if not category_id:
        return None
    category = AgendaCategory.objects.filter(pk=category_id).first()
    return category.pk if category is not None and categories.fits(category, teacher_id) else None


def _lock_teachers(teacher_ids):
    """Verrou des professeurs, dans l'ordre des numéros (même ordre partout : pas d'interblocage)."""
    wanted = set(teacher_ids)
    locked = list(Teacher.objects.select_for_update().filter(pk__in=wanted).order_by("pk"))
    if len(locked) != len(wanted):
        raise TeacherGone()
    return locked


def _check_moment(starts_at, ends_at, now):
    if series.utc(ends_at) <= series.utc(starts_at):
        raise EndBeforeStart()
    if series.utc(ends_at) <= now:
        raise PastMoment()


def _under_ranges(teacher_id, ranges, now):
    """Rendez-vous (et demandes prioritaires) sous l'une des plages, sans doublon, dans l'ordre."""
    found = {}
    for start, end in ranges:
        for booking in bookings_under(teacher_id, start, end, now):
            found.setdefault(booking.pk, booking)
    return sorted(found.values(), key=lambda booking: (booking.starts_at, booking.pk))


def _check_ranges(teacher_id, blocks, ranges, confirmed_ids, already, now):
    """Comme _check_bookings, pour plusieurs plages (série, ou une occurrence déplacée)."""
    if not blocks:
        return []
    under = _under_ranges(teacher_id, ranges, now)
    new = [booking for booking in under if booking.pk not in already]
    if new and not {booking.pk for booking in new} <= set(confirmed_ids or ()):
        raise BookingsUnderSlot(new, changed=confirmed_ids is not None)
    return under


def reschedule(slot_id, *, starts_at, ends_at, teacher_id=None, expected_updated_at=None, confirmed_ids=None,
               now=None):
    """Déplace un créneau personnel (glisser-déposer, ou page « Déplacer ») ou change sa durée (étirer) : nouvelles
    heures, et éventuellement l'agenda d'un autre professeur (`teacher_id`). Seul ce créneau change, même s'il fait
    partie d'une série.

    Mêmes règles qu'une modification : un créneau bloquant posé sur des rendez-vous que l'agent n'a pas vus lève
    BookingsUnderSlot ; rien n'est jamais annulé. Vers un autre agenda, une catégorie propre à l'ancien agenda est
    retirée (une catégorie commune reste). Renvoie (créneau, valeurs avant, rendez-vous dessous, champs modifiés).
    """
    now = now or timeutils.now()
    known = PersonalSlot.objects.filter(pk=slot_id).values_list("teacher_id", flat=True).first()
    if known is None:
        raise SlotGone()
    target = teacher_id or known
    with transaction.atomic():
        _lock_teachers({known, target})
        slot = PersonalSlot.objects.select_for_update().filter(pk=slot_id, teacher_id=known).first()
        if slot is None:
            raise SlotGone()
        if expected_updated_at is not None and _instant(slot.updated_at) != _instant(expected_updated_at):
            raise SlotChanged()
        _check_moment(starts_at, ends_at, now)
        before = {**snapshot(slot), "teacher": slot.teacher_id}
        already = set()
        if slot.blocks_bookings and target == known:
            already = {booking.pk for booking in bookings_under(known, slot.starts_at, slot.ends_at, now)}
        under = _check_ranges(target, slot.blocks_bookings, [(starts_at, ends_at)], confirmed_ids, already, now)
        fields = []
        if _instant(slot.starts_at) != _instant(starts_at):
            slot.starts_at = starts_at
            fields.append("starts_at")
        if _instant(slot.ends_at) != _instant(ends_at):
            slot.ends_at = ends_at
            fields.append("ends_at")
        if target != known:
            slot.teacher_id = target
            fields.append("teacher")
            category_id = kept_category(slot.category_id, target)
            if category_id != slot.category_id:
                slot.category_id = category_id
                fields.append("category")
        if fields:
            slot.save(update_fields=[*fields, "updated_at"])
    return slot, before, under, fields


def copy(slot_id, *, starts_at, ends_at, teacher_id=None, user, confirmed_ids=None, now=None):
    """Copie d'un créneau personnel à un autre moment (Ctrl+C / Ctrl+V, « Dupliquer ») : même titre, note, blocage,
    catégorie (si elle est proposée dans l'agenda d'arrivée) et couleur propre. La copie est un créneau seul (hors
    de la série de l'original). Renvoie (copie, rendez-vous dessous) comme add."""
    now = now or timeutils.now()
    source = PersonalSlot.objects.filter(pk=slot_id).first()
    if source is None:
        raise SlotGone()
    target = teacher_id or source.teacher_id
    _check_moment(starts_at, ends_at, now)
    values = SlotValues(
        starts_at=starts_at,
        ends_at=ends_at,
        title=source.title,
        note=source.note,
        blocks_bookings=source.blocks_bookings,
        category_id=kept_category(source.category_id, target),
        color=source.color,
    )
    return add(target, values, user=user, confirmed_ids=confirmed_ids, now=now)


def add_series(teacher_id, values, until, *, user, confirmed_ids=None, now=None):
    """Ajoute un créneau personnel répété chaque semaine, jusqu'au jour `until` inclus (aux mêmes heures de Paris).

    Tous les rendez-vous déjà pris sous l'une des occurrences sont montrés ensemble à l'agent (BookingsUnderSlot) ;
    rien n'est créé avant sa confirmation. Renvoie (créneaux, rendez-vous dessous, jours sautés pour cause de
    changement d'heure).
    """
    now = now or timeutils.now()
    ranges, skipped = series.weekly_ranges(values.starts_at, values.ends_at, until)
    series_id = series.new_id() if len(ranges) > 1 else None
    with transaction.atomic():
        teacher = _lock_teacher(teacher_id)
        category = _category(values, teacher.pk)
        under = _check_ranges(teacher.pk, values.blocks_bookings, ranges, confirmed_ids, set(), now)
        slots = [
            PersonalSlot.objects.create(
                teacher=teacher,
                starts_at=start,
                ends_at=end,
                title=values.title,
                note=values.note,
                blocks_bookings=values.blocks_bookings,
                created_by=user if getattr(user, "pk", None) else None,
                category=category,
                color=categories.clean_color(values.color),
                series=series_id,
            )
            for start, end in ranges
        ]
    return slots, under, skipped


def series_members(slot, now=None):
    """Occurrences de la série de ce créneau qui ne sont pas terminées, ce créneau compris (dans l'ordre). Un créneau
    seul est sa propre « série » d'une occurrence."""
    now = now or timeutils.now()
    if slot.series is None:
        return [slot]
    members = list(
        PersonalSlot.objects.filter(series=slot.series, teacher_id=slot.teacher_id, ends_at__gt=now).order_by(
            "starts_at", "pk"
        )
    )
    if all(member.pk != slot.pk for member in members):
        members.insert(0, slot)
    return members


def update_series(slot_id, values, *, expected_updated_at=None, confirmed_ids=None, now=None):
    """Modifie toutes les occurrences à venir de la série de ce créneau (et ce créneau lui-même).

    Titre, note, blocage, catégorie et couleur : recopiés partout. Jour et heures : seulement si l'agent les a changés
    pour ce créneau ; chaque autre occurrence est alors décalée du même nombre de jours et prend les mêmes heures de
    Paris (une occurrence dont l'heure tombe dans le changement d'heure, ou qui serait déjà passée, garde les siennes :
    `unchanged`). Renvoie (créneaux, valeurs avant du créneau, rendez-vous dessous, champs modifiés, unchanged).
    """
    now = now or timeutils.now()
    teacher_id = PersonalSlot.objects.filter(pk=slot_id).values_list("teacher_id", flat=True).first()
    if teacher_id is None:
        raise SlotGone()
    with transaction.atomic():
        _lock_teacher(teacher_id)
        slot = PersonalSlot.objects.select_for_update().filter(pk=slot_id, teacher_id=teacher_id).first()
        if slot is None:
            raise SlotGone()
        if expected_updated_at is not None and _instant(slot.updated_at) != _instant(expected_updated_at):
            raise SlotChanged()
        members = series_members(slot, now)
        members = list(
            PersonalSlot.objects.select_for_update().filter(pk__in=[m.pk for m in members]).order_by("starts_at", "pk")
        )
        before = snapshot(slot)
        category = _category(values, teacher_id)
        times_changed = _instant(slot.starts_at) != _instant(values.starts_at) or _instant(slot.ends_at) != _instant(
            values.ends_at
        )
        days, _minutes = series.wall_delta(slot.starts_at, values.starts_at)
        start_l, end_l = timeutils.to_local(values.starts_at), timeutils.to_local(values.ends_at)
        span = (end_l.date() - start_l.date()).days
        moments, unchanged = {}, []
        for member in members:
            if member.pk == slot.pk:
                moments[member.pk] = (values.starts_at, values.ends_at)
                continue
            moment = (member.starts_at, member.ends_at)
            if times_changed:
                shifted = series.series_moment(
                    member.starts_at, member.ends_at, days=days, start_time=start_l.time(), end_time=end_l.time(),
                    span_days=span,
                )
                if shifted is None or series.utc(shifted[1]) <= now:
                    unchanged.append(member)
                else:
                    moment = shifted
            moments[member.pk] = moment
        already = set()
        for member in members:
            if member.blocks_bookings:
                already |= {b.pk for b in bookings_under(teacher_id, member.starts_at, member.ends_at, now)}
        under = _check_ranges(
            teacher_id, values.blocks_bookings, list(moments.values()), confirmed_ids, already, now
        )
        color = categories.clean_color(values.color)
        changed_fields = set()
        for member in members:
            start, end = moments[member.pk]
            fields = []
            for name, value in (("starts_at", start), ("ends_at", end)):
                if _instant(getattr(member, name)) != _instant(value):
                    setattr(member, name, value)
                    fields.append(name)
            for name in ("title", "note", "blocks_bookings"):
                if getattr(member, name) != getattr(values, name):
                    setattr(member, name, getattr(values, name))
                    fields.append(name)
            if member.category_id != (category.pk if category else None):
                member.category = category
                fields.append("category")
            if member.color != color:
                member.color = color
                fields.append("color")
            if fields:
                member.save(update_fields=[*fields, "updated_at"])
                changed_fields.update(fields)
    order = ("starts_at", "ends_at", "title", "note", "blocks_bookings", "category", "color")
    return members, before, under, [name for name in order if name in changed_fields], unchanged


def delete_series(slot_id, *, expected_teacher_id=None, now=None):
    """Supprime ce créneau et toutes les occurrences à venir de sa série (les dates passées restent dans l'agenda).
    Renvoie le nombre de créneaux supprimés et les valeurs du créneau choisi (journal)."""
    now = now or timeutils.now()
    teacher_id = PersonalSlot.objects.filter(pk=slot_id).values_list("teacher_id", flat=True).first()
    if teacher_id is None or (expected_teacher_id is not None and teacher_id != expected_teacher_id):
        raise SlotGone()
    with transaction.atomic():
        _lock_teacher(teacher_id)
        slot = PersonalSlot.objects.select_for_update().filter(pk=slot_id, teacher_id=teacher_id).first()
        if slot is None:
            raise SlotGone()
        values = snapshot(slot)
        ids = [member.pk for member in series_members(slot, now)]
        count, _detail = PersonalSlot.objects.filter(pk__in=ids, teacher_id=teacher_id).delete()
    return count, values
