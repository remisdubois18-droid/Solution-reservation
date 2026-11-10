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
from core.models import Booking, PersonalSlot, Teacher
from core.services import categories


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
