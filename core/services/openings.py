"""Ouvertures ponctuelles et fermetures déplacées, étirées, copiées ou répétées depuis l'agenda (version 0.6.0).

Mêmes règles que les pages « Disponibilités » (administration/views_availability.py), dont l'ajout d'une ouverture
passe aussi par create_openings :
- chaque écriture se fait sous le verrou du professeur (même verrou que la réservation d'un rendez-vous), ou des deux
  professeurs, dans l'ordre de leurs numéros, quand l'élément change d'agenda ;
- une ouverture prioritaire change les dates limites de remplacement des rendez-vous « Non » qu'elle couvre : elles
  sont calculées avant et après (booking.current_deadlines), et les familles dont la date limite est repoussée sont
  prévenues (booking.notify_postponed_deadlines), comme pour une modification faite dans la page ;
- une fermeture déplacée, étirée ou copiée n'annule JAMAIS de rendez-vous : ceux qui tombent dedans restent en place
  (comme « Ne pas toucher aux rendez-vous » de la page « Ajouter une fermeture ») et l'agent en est prévenu. Pour les
  annuler, il passe par la page « Ajouter une fermeture », qui montre la liste avant de confirmer.
Aucune donnée n'est vérifiée ici sur les droits de l'agent : les vues le font (managed_teacher_ids) avant d'appeler.
"""

from dataclasses import dataclass, field

from django.db import DatabaseError, transaction

from core import timeutils
from core.models import AgendaCategory, AvailabilityException, Booking, Teacher
from core.services import categories, series
from core.services.booking import bookings_in_period, current_deadlines, notify_postponed_deadlines

Kind = AvailabilityException.Kind


class OpeningError(Exception):
    """Refus d'une écriture : `message` est affichable tel quel à l'agent."""

    message = "Cette modification ne peut pas être enregistrée."

    def __init__(self, message=None):
        super().__init__(message or self.message)
        if message:
            self.message = message


class ItemGone(OpeningError):
    message = "Cet élément n'existe plus : il a été supprimé entre-temps."


class TeacherGone(OpeningError):
    message = "Ce professeur n'existe plus."


@dataclass
class Outcome:
    """Résultat d'une écriture : éléments écrits, valeurs avant (journal), familles prévenues d'une date limite,
    rendez-vous laissés en place sous une fermeture, jours sautés (changement d'heure) et occurrences laissées à leurs
    heures."""

    items: list
    before: dict = field(default_factory=dict)
    notified: int = 0
    kept: int = 0
    skipped: list = field(default_factory=list)
    unchanged: list = field(default_factory=list)
    # Plages déjà enregistrées à l'identique, pas ajoutées une seconde fois (create_openings, skip_existing).
    already: list = field(default_factory=list)

    @property
    def item(self):
        return self.items[0] if self.items else None


def snapshot(item):
    """Valeurs d'une ouverture ou d'une fermeture pour le journal de sécurité (heures de Paris), jamais le motif."""
    return {
        "starts_at": timeutils.to_local(item.starts_at).isoformat(),
        "ends_at": timeutils.to_local(item.ends_at).isoformat(),
        "teacher": item.teacher_id,
    }


def _lock_teachers(teacher_ids):
    wanted = set(teacher_ids)
    locked = list(Teacher.objects.select_for_update().filter(pk__in=wanted).order_by("pk"))
    if len(locked) != len(wanted):
        raise TeacherGone()
    return locked


def _deadlines(pairs, now):
    """Dates limites actuelles des rendez-vous « Non » sous les plages données, pour plusieurs professeurs."""
    merged = {}
    for teacher_id, ranges in pairs:
        merged.update(current_deadlines(teacher_id, ranges, now))
    return merged


def _check(starts_at, ends_at, now):
    if series.utc(ends_at) <= series.utc(starts_at):
        raise OpeningError("La fin doit être après le début.")
    if series.utc(ends_at) <= now:
        raise OpeningError("Ce moment est déjà passé : choisissez un moment à venir.")


def kept_category(category_id, teacher_id):
    """Catégorie gardée dans l'agenda d'arrivée : commune ou propre à cet agenda ; sinon None (catégorie de base)."""
    if not category_id:
        return None
    category = AgendaCategory.objects.filter(pk=category_id).first()
    return category.pk if category is not None and categories.fits(category, teacher_id) else None


def kept_bookings(teacher_id, starts_at, ends_at, now):
    """Nombre de rendez-vous à venir laissés en place sous une fermeture (jamais annulés ici)."""
    return sum(1 for booking in bookings_in_period(teacher_id, starts_at, ends_at) if booking.starts_at > now)


def _identical(teacher, ranges, priority, duration):
    """Plages de `ranges` déjà enregistrées à l'identique pour ce professeur : créneaux ponctuels (ou prioritaires,
    selon `priority`) qui commencent et finissent aux mêmes instants, avec la même durée d'un rendez-vous (la durée
    habituelle du professeur compte comme telle). Ensemble de (début, fin) en UTC."""
    utc = series.utc
    minutes = duration or teacher.default_duration
    found = AvailabilityException.objects.filter(
        teacher_id=teacher.pk, kind=Kind.OPEN, priority=priority, starts_at__in=[start for start, _end in ranges]
    )
    return {
        (utc(item.starts_at), utc(item.ends_at))
        for item in found
        if (item.duration or teacher.default_duration) == minutes
    }


def create_openings(teacher_id, ranges, *, reason="", priority=False, priority_reason="", replace_hours=None,
                    category_id=None, color="", user=None, series_id=None, duration=None, now=None,
                    skip_existing=False):
    """Ajoute une ouverture (une plage) ou une ouverture répétée chaque semaine (plusieurs plages, même `series_id`).

    `duration` : durée d'un rendez-vous de ces créneaux (None : durée habituelle du professeur).

    `skip_existing` (formulaire « Ajouter des créneaux ponctuels ») : une plage déjà enregistrée à l'identique (mêmes
    heures, même sorte, même durée) n'est pas ajoutée une seconde fois ; elle est rendue dans Outcome.already. Un
    second envoi du même formulaire (double appui sur une tablette lente, retour arrière) n'enregistre donc rien de
    plus. Vérifié sous le verrou du professeur : deux envois simultanés passent l'un après l'autre.

    Rendez-vous « Non » déjà pris sur ces plages : ils redeviennent remplaçables, ou leur date limite change ; si elle
    est repoussée, la famille est prévenue. Renvoie Outcome (éléments, familles prévenues, plages déjà enregistrées).
    """
    now = now or timeutils.now()
    with transaction.atomic():
        (teacher,) = _lock_teachers({teacher_id})
        category = categories.category_for(category_id, teacher_id)
        already = []
        if skip_existing:
            identical = _identical(teacher, ranges, priority, duration)
            already = [(start, end) for start, end in ranges if (series.utc(start), series.utc(end)) in identical]
            ranges = [(start, end) for start, end in ranges if (start, end) not in already]
            if len(ranges) < 2:
                series_id = None  # une seule date reste : pas de série
        before = current_deadlines(teacher_id, ranges, now)
        items = [
            AvailabilityException.objects.create(
                teacher_id=teacher_id,
                kind=Kind.OPEN,
                starts_at=start,
                ends_at=end,
                reason=reason,
                priority=priority,
                priority_reason=priority_reason,
                replace_hours=replace_hours,
                created_by=user if getattr(user, "pk", None) else None,
                category=category,
                color=categories.clean_color(color),
                series=series_id,
                duration=duration,
            )
            for start, end in ranges
        ]
        notified = notify_postponed_deadlines(before, current_deadlines(teacher_id, ranges, now)) if items else 0
    return Outcome(items=items, notified=notified, already=already)


def reschedule(item_id, *, starts_at, ends_at, teacher_id=None, now=None):
    """Déplace une ouverture ou une fermeture (glisser-déposer, page « Déplacer ») ou change sa durée (étirer). Seul cet
    élément change, même s'il fait partie d'une série. Vers un autre agenda (`teacher_id`), une catégorie propre à
    l'ancien agenda est retirée. Renvoie Outcome (élément, valeurs avant, familles prévenues, rendez-vous laissés sous
    une fermeture)."""
    now = now or timeutils.now()
    known = AvailabilityException.objects.filter(pk=item_id).values_list("teacher_id", flat=True).first()
    if known is None:
        raise ItemGone()
    target = teacher_id or known
    with transaction.atomic():
        _lock_teachers({known, target})
        item = AvailabilityException.objects.select_for_update().filter(pk=item_id, teacher_id=known).first()
        if item is None:
            raise ItemGone()
        _check(starts_at, ends_at, now)
        before = snapshot(item)
        pairs = [(known, [(item.starts_at, item.ends_at)]), (target, [(starts_at, ends_at)])]
        deadlines_before = _deadlines(pairs, now) if item.kind == Kind.OPEN else {}
        item.starts_at, item.ends_at = starts_at, ends_at
        fields = ["starts_at", "ends_at"]
        if item.school_closure is not None:
            # Déplacée ou changée de durée, elle n'est plus la période de la fermeture de l'établissement (MET-02) :
            # elle devient une fermeture de ce seul professeur (« Rouvrir pour tous » ne la retire plus).
            item.school_closure = None
            fields.append("school_closure")
        if target != known:
            item.teacher_id = target
            item.category_id = kept_category(item.category_id, target)
            fields += ["teacher", "category"]
        item.save(update_fields=fields)
        notified = 0
        if item.kind == Kind.OPEN:
            notified = notify_postponed_deadlines(deadlines_before, _deadlines(pairs, now))
        kept = kept_bookings(target, starts_at, ends_at, now) if item.kind == Kind.CLOSED else 0
    return Outcome(items=[item], before=before, notified=notified, kept=kept)


def families_to_notify(item_id, *, starts_at, ends_at, teacher_id=None, copying=False, now=None):
    """Nombre de familles que le déplacement (ou la copie) de cette ouverture préviendrait par e-mail (date limite de
    remplacement repoussée), sans rien écrire : le calcul se fait dans une transaction annulée aussitôt. 0 pour une
    fermeture ou un moment refusé. Sert à demander confirmation avant un glisser-déposer qui préviendrait des familles.
    """
    now = now or timeutils.now()
    item = AvailabilityException.objects.filter(pk=item_id, kind=Kind.OPEN).first()
    if item is None or series.utc(ends_at) <= series.utc(starts_at):
        return 0
    target = teacher_id or item.teacher_id
    pairs = [(target, [(starts_at, ends_at)])]
    if not copying:
        pairs.insert(0, (item.teacher_id, [(item.starts_at, item.ends_at)]))
    try:
        return _families_to_notify(item, pairs, starts_at, ends_at, target, copying, now)
    except DatabaseError:
        return 0


def _families_to_notify(item, pairs, starts_at, ends_at, target, copying, now):
    with transaction.atomic():
        before = _deadlines(pairs, now)
        if copying:
            AvailabilityException.objects.create(
                teacher_id=target,
                kind=Kind.OPEN,
                starts_at=starts_at,
                ends_at=ends_at,
                priority=item.priority,
                priority_reason=item.priority_reason,
                replace_hours=item.replace_hours,
                duration=item.duration,
            )
        else:
            AvailabilityException.objects.filter(pk=item.pk).update(
                starts_at=starts_at, ends_at=ends_at, teacher_id=target
            )
        after = _deadlines(pairs, now)
        transaction.set_rollback(True)
    postponed = [pk for pk, deadline in after.items() if pk not in before or deadline > before[pk]]
    return Booking.objects.filter(pk__in=postponed, status=Booking.Status.CONFIRMED).count()


def copy(item_id, *, starts_at, ends_at, teacher_id=None, user=None, now=None):
    """Copie d'une ouverture ou d'une fermeture à un autre moment (Ctrl+C / Ctrl+V, « Dupliquer ») : mêmes motif,
    réglages prioritaires, durée d'un rendez-vous, catégorie (si proposée dans l'agenda d'arrivée) et couleur. Copie
    seule, hors série. Une fermeture copiée laisse en place les rendez-vous déjà pris. Renvoie Outcome."""
    now = now or timeutils.now()
    source = AvailabilityException.objects.filter(pk=item_id).first()
    if source is None:
        raise ItemGone()
    target = teacher_id or source.teacher_id
    _check(starts_at, ends_at, now)
    category_id = kept_category(source.category_id, target)
    if source.kind == Kind.OPEN:
        return create_openings(
            target,
            [(starts_at, ends_at)],
            reason=source.reason,
            priority=source.priority,
            priority_reason=source.priority_reason,
            replace_hours=source.replace_hours,
            category_id=category_id,
            color=source.color,
            user=user,
            duration=source.duration,
            now=now,
        )
    with transaction.atomic():
        _lock_teachers({target})
        item = AvailabilityException.objects.create(
            teacher_id=target,
            kind=Kind.CLOSED,
            starts_at=starts_at,
            ends_at=ends_at,
            reason=source.reason,
            created_by=user if getattr(user, "pk", None) else None,
            category_id=category_id,
            color=source.color,
        )
        kept = kept_bookings(target, starts_at, ends_at, now)
    return Outcome(items=[item], kept=kept)


def series_members(item, now=None):
    """Occurrences pas encore terminées de la série de cette ouverture, elle comprise (dans l'ordre)."""
    now = now or timeutils.now()
    if item.series is None:
        return [item]
    members = list(
        AvailabilityException.objects.filter(
            series=item.series, teacher_id=item.teacher_id, kind=item.kind, ends_at__gt=now
        ).order_by("starts_at", "pk")
    )
    if all(member.pk != item.pk for member in members):
        members.insert(0, item)
    return members


def series_moments(item, members, starts_at, ends_at, now):
    """Heures de chaque occurrence quand on modifie toute la série de `item` (update_series), sans rien écrire :
    ({pk: (début, fin)}, occurrences laissées à leurs heures).

    Si le jour ou les heures de `item` changent, les autres occurrences sont décalées d'autant de jours et prennent les
    mêmes heures de Paris, sauf celles qui tomberaient dans le changement d'heure ou dans le passé (`unchanged`). Sert
    aussi au formulaire, qui vérifie chaque date avant d'enregistrer (heures alignées sur le découpage du jour).
    """
    utc = series.utc
    times_changed = utc(item.starts_at) != utc(starts_at) or utc(item.ends_at) != utc(ends_at)
    days, _minutes = series.wall_delta(item.starts_at, starts_at)
    start_l, end_l = timeutils.to_local(starts_at), timeutils.to_local(ends_at)
    span = (end_l.date() - start_l.date()).days
    moments, unchanged = {}, []
    for member in members:
        moment = (member.starts_at, member.ends_at)
        if member.pk == item.pk:
            moment = (starts_at, ends_at)
        elif times_changed:
            shifted = series.series_moment(
                member.starts_at, member.ends_at, days=days, start_time=start_l.time(), end_time=end_l.time(),
                span_days=span,
            )
            if shifted is None or utc(shifted[1]) <= now:
                unchanged.append(member)
            else:
                moment = shifted
        moments[member.pk] = moment
    return moments, unchanged


def update_series(item_id, *, starts_at, ends_at, reason, priority, priority_reason, replace_hours, category_id,
                  color, duration=None, now=None):
    """Modifie cette ouverture et toutes les occurrences à venir de sa série.

    Motif, réglages prioritaires, durée d'un rendez-vous, catégorie et couleur : recopiés partout. Jour et heures :
    seulement s'ils changent pour cette ouverture ; les autres occurrences sont alors décalées d'autant de jours et
    prennent les mêmes heures de Paris (celles qui tomberaient dans le changement d'heure ou dans le passé gardent les
    leurs : `unchanged`).
    """
    now = now or timeutils.now()
    teacher_id = AvailabilityException.objects.filter(pk=item_id).values_list("teacher_id", flat=True).first()
    if teacher_id is None:
        raise ItemGone()
    with transaction.atomic():
        _lock_teachers({teacher_id})
        item = AvailabilityException.objects.filter(pk=item_id, kind=Kind.OPEN).first()
        if item is None:
            raise ItemGone()
        category = categories.category_for(category_id, teacher_id)
        members = series_members(item, now)
        before = snapshot(item)
        moments, unchanged = series_moments(item, members, starts_at, ends_at, now)
        ranges = [(m.starts_at, m.ends_at) for m in members] + list(moments.values())
        deadlines_before = current_deadlines(teacher_id, ranges, now)
        for member in members:
            member.starts_at, member.ends_at = moments[member.pk]
            member.reason = reason
            member.priority, member.priority_reason, member.replace_hours = priority, priority_reason, replace_hours
            member.category = category
            member.color = categories.clean_color(color)
            member.duration = duration
            member.save(
                update_fields=[
                    "starts_at", "ends_at", "reason", "priority", "priority_reason", "replace_hours", "category",
                    "color", "duration",
                ]
            )
        notified = notify_postponed_deadlines(deadlines_before, current_deadlines(teacher_id, ranges, now))
    return Outcome(items=members, before=before, notified=notified, unchanged=unchanged)


def delete_series(item_id, *, now=None):
    """Supprime cette ouverture et toutes les occurrences à venir de sa série (les dates passées restent). Une autre
    ouverture prioritaire qui couvre les mêmes heures s'applique ensuite : les familles dont la date limite est
    repoussée sont prévenues. Renvoie Outcome (éléments supprimés, valeurs de l'ouverture choisie)."""
    now = now or timeutils.now()
    teacher_id = AvailabilityException.objects.filter(pk=item_id).values_list("teacher_id", flat=True).first()
    if teacher_id is None:
        raise ItemGone()
    with transaction.atomic():
        _lock_teachers({teacher_id})
        item = AvailabilityException.objects.filter(pk=item_id, kind=Kind.OPEN).first()
        if item is None:
            raise ItemGone()
        before = snapshot(item)
        members = series_members(item, now)
        ranges = [(member.starts_at, member.ends_at) for member in members]
        deadlines_before = current_deadlines(teacher_id, ranges, now)
        AvailabilityException.objects.filter(pk__in=[member.pk for member in members]).delete()
        notified = notify_postponed_deadlines(deadlines_before, current_deadlines(teacher_id, ranges, now))
    return Outcome(items=members, before=before, notified=notified)
