"""Agenda modifiable : créneaux libres et fermetures dans la grille, fenêtre « Que voulez-vous faire ? ».

Demande du propriétaire : tout doit pouvoir se faire depuis l'agenda (ajouter, modifier, supprimer un créneau ou un
rendez-vous). Ce module prépare :
- les créneaux LIBRES proposés aux familles (FreeSlotRow), dessinés dans l'agenda d'un professeur : on voit où un
  rendez-vous peut être ajouté. Ils se distinguent des rendez-vous par le texte (« Libre », « Prioritaire · libre »),
  la bordure en tirets et le fond ; jamais par la couleur seule ;
- les heures habituelles FERMÉES un jour donné (ClosureRow), pour pouvoir les rouvrir ;
- la liste des ouvertures ponctuelles et des fermetures de la semaine, au-dessus de la grille (modifier, supprimer,
  rouvrir), utile surtout en vue « Tous les professeurs », où les créneaux libres ne sont pas dessinés ;
- la page des actions possibles à un moment donné (`agenda_actions`, /gestion/agenda/actions/) : le clic sur une
  heure de la grille, sur un créneau libre ou sur une fermeture l'ouvre dans une boîte de dialogue
  (staff/static/staff/agenda.js) ; sans JavaScript, la même page s'ouvre en entier.
Rien n'est modifié ici : chaque action mène à la page qui la fait (saisie d'un rendez-vous, ouverture, fermeture,
créneau personnel), qui revérifie les droits et passe par les services habituels (core.services.booking pour les
rendez-vous), avec POST, jeton CSRF et journal de sécurité. Le retour se fait vers l'agenda (paramètre « next »).
Droits : seuls les agents qui GÈRENT l'agenda d'un professeur (core.permissions.managed_teacher_ids) voient ces
actions ; les autres (lecteurs, collègues en lecture seule) voient les créneaux libres et les fermetures, sans lien.
"""

import datetime as dt
from dataclasses import dataclass, field
from urllib.parse import urlencode

from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_safe

from core import security, timeutils
from core.francais import de
from core.models import AvailabilityException, Booking, PersonalSlot, StaffUser, WeeklyAvailability
from core.services import availability, priority
from staff import prioritaires
from staff.agenda import safe_color
from staff.common import message_page, next_url_of, permissions_of, visible_teachers
from staff.display import ClosureRow, FreeSlotRow
from staff.forms import AgendaActionsForm, clock_change_message
from staff.links import url_with_query

NBSP = " "
UTC = dt.timezone.utc
Kind = AvailabilityException.Kind

# Durée proposée pour un créneau personnel ajouté depuis une heure de l'agenda (réunion, répétition…).
PERSONAL_DEFAULT_MINUTES = 60


def _utc(moment):
    return moment.astimezone(UTC)


def _hm(moment):
    """« 14:00 » (heure de Paris)."""
    return timeutils.format_time(moment)


def _contains(start, end, moment):
    return _utc(start) <= _utc(moment) < _utc(end)


# ---------------------------------------------------------------------------
# Adresses
# ---------------------------------------------------------------------------


def actions_url(teacher_id, day, agenda_url="", *, moment=None, time=None):
    """Page (ou boîte de dialogue) des actions possibles : le jour entier, une heure, ou un instant exact."""
    query = {"prof": teacher_id or "", "jour": day.isoformat()}
    if moment is not None:
        query["creneau"] = timeutils.to_local(moment).isoformat()
    elif time is not None:
        query["heure"] = f"{time:%H:%M}"
    if agenda_url:
        query["next"] = agenda_url
    return f"{reverse('staff:agenda_actions')}?{urlencode(query)}"


def agenda_url_for(teacher_id, day):
    """L'agenda de la semaine de `day`, sur l'agenda du professeur."""
    query = {"semaine": timeutils.monday_of(day).isoformat(), "prof": teacher_id or ""}
    return f"{reverse('staff:agenda')}?{urlencode(query)}"


def _with_next(name, args, agenda_url, **params):
    url = reverse(name, args=args)
    params = {key: value for key, value in params.items() if value not in (None, "")}
    if agenda_url:
        params["next"] = agenda_url
    return f"{url}?{urlencode(params)}" if params else url


# ---------------------------------------------------------------------------
# Créneaux libres et fermetures dessinés dans la grille (agenda d'un seul professeur)
# ---------------------------------------------------------------------------


def free_slot_rows(
    teacher, monday, now, *, can_manage, agenda_url, show_teacher=False, settings=None, personal_slots=None
):
    """Créneaux libres de la semaine tels que les familles les voient (FreeSlotRow), ordinaires et prioritaires.

    Même calcul que le site des familles (core.services.availability, horizon de réservation compris) : un créneau
    réservé, fermé ou bloqué par un créneau personnel n'y est pas. Professeur qui ne propose plus de rendez-vous en
    ligne : aucun. `personal_slots` : créneaux personnels de CE professeur pour la semaine, déjà lus par l'agenda
    (None : lus par le moteur).
    """
    if not teacher.active:
        return []
    blocks = None
    if personal_slots is not None:
        Block = availability.PersonalBlock
        blocks = [
            (slot.starts_at, slot.ends_at, Block(slot.pk, slot.title, slot.starts_at, slot.ends_at))
            for slot in personal_slots
            if slot.blocks_bookings
        ]
    by_day = availability.free_slots_by_day(
        teacher, monday, monday + dt.timedelta(days=6), now=now, settings=settings, personal_blocks=blocks
    )
    rows = []
    for day, slots in sorted(by_day.items()):
        for slot in slots:
            rows.append(
                FreeSlotRow(
                    teacher_id=teacher.pk,
                    teacher_name=teacher.display_name,
                    teacher_color=safe_color(teacher.color),
                    starts_at=slot.starts_at,
                    ends_at=slot.ends_at,
                    reason=slot.priority_reason if slot.priority else "",
                    create_url=prioritaires.create_url(teacher.pk, day, slot, agenda_url) if can_manage else "",
                    actions_url=actions_url(teacher.pk, day, agenda_url, moment=slot.starts_at) if can_manage else "",
                    show_teacher=show_teacher,
                )
            )
    return rows


def closure_rows(teacher, monday, *, can_manage, agenda_url, show_teacher=False, exceptions=None):
    """Heures habituelles fermées de la semaine (ClosureRow) : chaque fermeture, coupée aux heures d'ouverture du
    professeur ce jour-là (horaires habituels et ouvertures ponctuelles). Une fermeture qui ne touche aucune heure
    d'ouverture n'est pas dessinée (elle reste dans la liste au-dessus de la grille). `exceptions` : week_exceptions
    déjà lues (None : lues ici)."""
    sunday = monday + dt.timedelta(days=6)
    if exceptions is None:
        exceptions = week_exceptions([teacher.pk], monday)
    closures = [item for item in exceptions if item.kind == Kind.CLOSED and item.teacher_id == teacher.pk]
    if not closures:
        return []
    openings = [item for item in exceptions if item.kind == Kind.OPEN and item.teacher_id == teacher.pk]
    hours = availability.opening_hours_by_day(teacher, monday, sunday, openings=openings)
    rows = []
    for day in sorted(hours):
        for range_start, range_end in hours[day]:
            for closure in closures:
                part_start, part_end = max(range_start, _utc(closure.starts_at)), min(range_end, _utc(closure.ends_at))
                if part_start >= part_end:
                    continue
                rows.append(
                    ClosureRow(
                        pk=closure.pk,
                        teacher_id=teacher.pk,
                        teacher_name=teacher.display_name,
                        teacher_color=safe_color(teacher.color),
                        starts_at=timeutils.to_local(part_start),
                        ends_at=timeutils.to_local(part_end),
                        closure_starts_at=closure.starts_at,
                        closure_ends_at=closure.ends_at,
                        reason=closure.reason,
                        actions_url=actions_url(teacher.pk, day, agenda_url, moment=part_start) if can_manage else "",
                        show_teacher=show_teacher,
                    )
                )
    return rows


# ---------------------------------------------------------------------------
# Ouvertures et fermetures de la semaine (liste au-dessus de la grille)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ChangeItem:
    """Ouverture ponctuelle ordinaire ou fermeture de la semaine, telle que la liste de l'agenda la présente."""

    kind: str  # "opening" ou "closure"
    starts_at: object
    teacher_name: str
    period: str  # « Jeudi 12 novembre, de 14:00 à 17:00 »
    period_phrase: str  # « du jeudi 12 novembre, de 14:00 à 17:00 » (texte des lecteurs d'écran)
    reason: str
    edit_url: str = ""  # ouverture seulement
    delete_url: str = ""  # supprimer l'ouverture, ou rouvrir (supprimer la fermeture)

    @property
    def is_closure(self):
        return self.kind == "closure"


def week_exceptions(teacher_ids, monday):
    """Ouvertures ponctuelles (prioritaires ou non) et fermetures de la semaine de ces professeurs, en une requête,
    triées par début."""
    start, _ = timeutils.day_bounds(monday)
    _, end = timeutils.day_bounds(monday + dt.timedelta(days=6))
    return list(
        AvailabilityException.objects.filter(
            teacher_id__in=list(teacher_ids), starts_at__lt=end, ends_at__gt=start
        ).order_by("starts_at", "pk")
    )


def week_changes(snapshot, shown_teachers, exceptions, agenda_url):
    """Ouvertures ponctuelles ORDINAIRES et fermetures de la semaine, des professeurs affichés (ChangeItem).

    `exceptions` : week_exceptions. Les ouvertures prioritaires sont préparées par staff/prioritaires.py (même liste,
    présentation propre). Liens « Modifier », « Supprimer », « Rouvrir » seulement pour un agent qui gère ce
    professeur.
    """
    names = {teacher.pk: teacher.display_name for teacher in shown_teachers}
    result = []
    for item in exceptions:
        if item.teacher_id not in names or (item.kind == Kind.OPEN and item.priority):
            continue
        managed = item.teacher_id in snapshot.managed
        closure = item.kind == Kind.CLOSED
        edit_url = delete_url = ""
        if managed and closure:
            delete_url = _with_next("administration:availability_closure_delete", [item.pk], agenda_url)
        elif managed:
            edit_url = _with_next("administration:availability_open_edit", [item.pk], agenda_url)
            delete_url = _with_next("administration:availability_open_delete", [item.pk], agenda_url)
        result.append(
            ChangeItem(
                kind="closure" if closure else "opening",
                starts_at=item.starts_at,
                teacher_name=names[item.teacher_id],
                period=prioritaires.period_text(item.starts_at, item.ends_at),
                period_phrase=prioritaires.period_phrase(item.starts_at, item.ends_at),
                reason=item.reason,
                edit_url=edit_url,
                delete_url=delete_url,
            )
        )
    return result


# ---------------------------------------------------------------------------
# Page « Que voulez-vous faire ? » (/gestion/agenda/actions/)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StateLine:
    """Ce qui se trouve à ce moment-là (texte, et lien vers le détail d'un rendez-vous ou d'un créneau personnel)."""

    kind: str  # free, priority, booking, personal, closure, opening, weekly, none
    text: str
    url: str = ""
    link_text: str = ""
    dialog_label: str = ""


@dataclass(frozen=True)
class ActionLink:
    """Une action proposée : un lien vers la page qui la fait (rien n'est modifié par la page des actions)."""

    group: str  # rendez-vous, ouvertures, fermetures, personnel, horaires
    label: str
    url: str
    hint: str = ""
    icon: str = "plus"
    danger: bool = False
    primary: bool = False  # action principale de la fenêtre (bouton plein)


@dataclass
class MomentActions:
    teacher: object
    day: dt.date
    moment: object = None  # instant choisi (None : la journée entière)
    title: str = ""
    past: bool = False
    clock_message: str = ""
    states: list = field(default_factory=list)
    actions: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    free_slots: list = field(default_factory=list)  # [(libellé, adresse)] : la journée entière seulement

    def group(self, name):
        return [action for action in self.actions if action.group == name]

    @property
    def booking_actions(self):
        return self.group("rendez-vous")

    @property
    def opening_actions(self):
        return self.group("ouvertures")

    @property
    def closure_actions(self):
        return self.group("fermetures")

    @property
    def personal_actions(self):
        return self.group("personnel")

    @property
    def weekly_actions(self):
        return self.group("horaires")


def _weekly_rules_of(teacher, day):
    """Horaires habituels en vigueur ce jour-là (règles hebdomadaires du jour de la semaine)."""
    return [
        rule
        for rule in WeeklyAvailability.objects.filter(teacher=teacher, weekday=day.weekday()).order_by("start_time")
        if (rule.valid_from is None or rule.valid_from <= day) and (rule.valid_until is None or day <= rule.valid_until)
    ]


def _period(start, end):
    """Période en français, au milieu d'une phrase (heure de Paris) :
    « de 14:00 à 14:30 », « toute la journée du jeudi 12 novembre », « du lundi 9 novembre au vendredi 13 novembre
    inclus », « du jeudi 12 novembre à 14:00 au vendredi 13 novembre à 10:00 »."""
    local_start, local_end = timeutils.to_local(start), timeutils.to_local(end)
    first, last = local_start.date(), local_end.date()
    if first == last:
        return f"de {_hm(start)} à {_hm(end)}"
    midnight = dt.time(0, 0)
    if local_start.time() == midnight and local_end.time() == midnight:
        last_day = last - dt.timedelta(days=1)
        if last_day == first:
            return f"toute la journée du {timeutils.format_day(first, with_year=False)}"
        return (
            f"du {timeutils.format_day(first, with_year=False)} au {timeutils.format_day(last_day, with_year=False)} "
            "inclus"
        )
    return (
        f"du {timeutils.format_day(first, with_year=False)} à {_hm(start)} au "
        f"{timeutils.format_day(last, with_year=False)} à {_hm(end)}"
    )


def _hours(start, end):
    """« 14:00 – 14:30 » : horaire court d'un rendez-vous ou d'un créneau."""
    return f"{_hm(start)}{NBSP}–{NBSP}{_hm(end)}"


def _capitalized(text):
    return f"{text[:1].upper()}{text[1:]}"


def _aligned_slot(hours, moment, minutes):
    """Créneau de `minutes` minutes qui contient `moment`, compté depuis le début de sa plage d'ouverture (comme le
    découpage proposé aux familles), ou None si `moment` n'est dans aucune plage."""
    step = dt.timedelta(minutes=minutes)
    for start, end in hours:
        if _contains(start, end, moment):
            offset = (_utc(moment) - start) // step
            slot_start = start + offset * step
            if slot_start + step <= end:
                return timeutils.to_local(slot_start), timeutils.to_local(slot_start + step)
            return None
    return None


def build_moment_actions(snapshot, teacher, day, moment, agenda_url, now, clock_message=""):
    """Ce qui se trouve à ce moment (ou ce jour-là) dans l'agenda de `teacher`, et ce que l'agent peut y faire.

    `moment` : instant choisi (heure de Paris), ou None pour la journée entière. L'agent gère cet agenda (vérifié par
    la vue). Aucune écriture.
    """
    result = MomentActions(teacher=teacher, day=day, moment=moment, clock_message=clock_message)
    day_start, day_end = timeutils.day_bounds(day)
    day_text = timeutils.format_day(day)
    result.title = f"{day_text[:1].upper()}{day_text[1:]}" + (f" à {_hm(moment)}" if moment is not None else "")
    result.past = _utc(moment if moment is not None else day_end) <= now

    day_free = availability.free_slots(teacher, day, now=now) if teacher.active else []
    exceptions = list(
        AvailabilityException.objects.filter(teacher=teacher, starts_at__lt=day_end, ends_at__gt=day_start).order_by(
            "starts_at", "pk"
        )
    )
    closures = [item for item in exceptions if item.kind == Kind.CLOSED]
    openings = [item for item in exceptions if item.kind == Kind.OPEN]
    hours = availability.opening_hours_by_day(teacher, day, day, openings=openings)[day]
    bookings = list(
        Booking.objects.filter(teacher=teacher, starts_at__lt=day_end, ends_at__gt=day_start)
        .exclude(status__in=Booking.FREEING_STATUSES)
        .defer("email", "phone")
        .order_by("starts_at", "pk")
    )
    personal_slots = list(
        PersonalSlot.objects.filter(teacher=teacher, starts_at__lt=day_end, ends_at__gt=day_start).order_by(
            "starts_at", "pk"
        )
    )
    rules = _weekly_rules_of(teacher, day)
    free = day_free

    if moment is not None:
        free = [slot for slot in free if _contains(slot.starts_at, slot.ends_at, moment)]
        closures = [item for item in closures if _contains(item.starts_at, item.ends_at, moment)]
        openings = [item for item in openings if _contains(item.starts_at, item.ends_at, moment)]
        bookings = [item for item in bookings if _contains(item.starts_at, item.ends_at, moment)]
        personal_slots = [item for item in personal_slots if _contains(item.starts_at, item.ends_at, moment)]
        local_time = timeutils.to_local(moment).time()
        rules = [rule for rule in rules if rule.start_time <= local_time < rule.end_time]

    found = Found(day_free, free, closures, openings, bookings, personal_slots, rules, hours)
    _states(result, teacher, day, moment, found, agenda_url, now)
    if not result.past:
        context = (teacher, day, moment, found, agenda_url)
        _booking_actions(result, *context)
        _closure_actions(result, *context)
        _opening_actions(result, *context, now)
        _personal_action(result, teacher, day, moment, agenda_url)
    return result


@dataclass(frozen=True)
class Found:
    """Ce que l'agenda contient ce jour-là (`day_free`) et au moment choisi (les autres listes ; toute la journée si
    aucun moment n'est choisi)."""

    day_free: list
    free: list
    closures: list
    openings: list
    bookings: list
    personal_slots: list
    rules: list
    hours: list


def _states(result, teacher, day, moment, found, agenda_url, now):
    """Lignes « Ce qui se trouve à ce moment » (ou ce jour-là)."""
    states = result.states
    now_free = found.free if moment is not None else []
    for slot in now_free:
        period = _period(slot.starts_at, slot.ends_at)
        if slot.priority:
            text = (
                f"Créneau prioritaire libre, {period}{NBSP}: proposé en priorité aux {slot.priority_reason}, mais "
                "ouvert à tous les élèves."
            )
            states.append(StateLine("priority", text))
        else:
            states.append(StateLine("free", f"Créneau libre, {period}{NBSP}: proposé aux familles."))
    if moment is None:
        result.free_slots = [
            (
                f"{slot.start_label}{' (prioritaire)' if slot.priority else ''}",
                actions_url(teacher.pk, day, agenda_url, moment=slot.starts_at),
            )
            for slot in found.day_free
        ]
    for booking in found.bookings:
        states.append(
            StateLine(
                "booking",
                "Rendez-vous",
                url=url_with_query("staff:booking_detail", booking.pk, next=agenda_url),
                link_text=f"{_hours(booking.starts_at, booking.ends_at)} · {booking.student_name} "
                f"({booking.display_status(now).lower()})",
                dialog_label="Détail du rendez-vous",
            )
        )
    for slot in found.personal_slots:
        blocking = "bloque les réservations" if slot.blocks_bookings else "simple note"
        states.append(
            StateLine(
                "personal",
                "Créneau personnel",
                url=url_with_query("staff:personal_slot_detail", slot.pk, next=agenda_url),
                link_text=f"«{NBSP}{slot.title}{NBSP}», {_hours(slot.starts_at, slot.ends_at)} ({blocking})",
                dialog_label="Détail du créneau personnel",
            )
        )
    for closure in found.closures:
        reason = f" Motif{NBSP}: {closure.reason}." if closure.reason else ""
        text = f"Fermé {_period(closure.starts_at, closure.ends_at)}{NBSP}: aucun créneau n'est proposé aux familles."
        states.append(StateLine("closure", text + reason))
    for opening in found.openings:
        kind = "Ouverture prioritaire" if opening.priority else "Ouverture ponctuelle"
        reason = f" ({opening.reason})" if opening.reason else ""
        states.append(StateLine("opening", f"{kind} {_period(opening.starts_at, opening.ends_at)}{reason}."))
    for rule in found.rules:
        states.append(
            StateLine(
                "weekly",
                f"Horaire habituel{NBSP}: chaque {rule.get_weekday_display().lower()}, de {rule.start_time:%H:%M} à "
                f"{rule.end_time:%H:%M}.",
            )
        )
    if moment is not None and not now_free and not found.bookings and not found.closures:
        if any(_contains(start, end, moment) for start, end in found.hours):
            if not result.past:
                states.append(StateLine("none", "Aucun créneau libre à cette heure."))
        else:
            states.append(StateLine("none", "Aucun créneau n'est proposé aux familles à cette heure."))


def _booking_actions(result, teacher, day, moment, found, agenda_url):
    """Ajouter un rendez-vous : sur le créneau libre choisi, sinon un autre créneau libre du jour."""
    day_iso = day.isoformat()
    if not teacher.active:
        result.notes.append(
            f"{teacher.display_name} ne propose pas de rendez-vous en ligne pour l'instant{NBSP}: aucun rendez-vous ne "
            "peut être ajouté. Un administrateur peut le remettre en ligne depuis la page Professeurs."
        )
        return
    if moment is not None and found.free:
        slot = found.free[0]
        hint = _capitalized(_period(slot.starts_at, slot.ends_at))
        if slot.priority:
            hint += f", créneau prioritaire{NBSP}: la fiche demande si l'élève fait partie des {slot.priority_reason}"
        url = _with_next("staff:booking_create", [], agenda_url, prof=teacher.pk, jour=day_iso, creneau=slot.iso)
        result.actions.append(
            ActionLink("rendez-vous", "Ajouter un rendez-vous sur ce créneau", url, hint=f"{hint}.", primary=True)
        )
        return
    if found.day_free:
        count = len(found.day_free)
        choice = (
            f"{count}{NBSP}créneau{'x' if count > 1 else ''} libre{'s' if count > 1 else ''} ce jour-là{NBSP}: vous "
            "choisirez l'heure à l'étape suivante."
        )
        hint = f"Aucun créneau libre à {_hm(moment)}. {choice}" if moment is not None else _capitalized(choice)
        url = _with_next("staff:booking_create", [], agenda_url, prof=teacher.pk, jour=day_iso)
        result.actions.append(ActionLink("rendez-vous", "Ajouter un rendez-vous ce jour-là", url, hint=hint))
        return
    result.notes.append(
        "Aucun créneau libre ce jour-là. Pour y placer un rendez-vous, ajoutez d'abord une ouverture ponctuelle "
        "(ci-dessous), puis choisissez l'un de ses créneaux."
    )


def _slot_bounds(found, moment, duration):
    """Créneau qui contient `moment` : le créneau libre, le rendez-vous, sinon le découpage habituel de la plage."""
    if found.free:
        return found.free[0].starts_at, found.free[0].ends_at
    if found.bookings:
        return timeutils.to_local(found.bookings[0].starts_at), timeutils.to_local(found.bookings[0].ends_at)
    return _aligned_slot(found.hours, moment, duration)


def _closure_actions(result, teacher, day, moment, found, agenda_url):
    """Fermer ce créneau ou la journée ; rouvrir ce créneau seulement, ou toute la période fermée."""
    actions = result.actions
    day_iso = day.isoformat()
    bounds = _slot_bounds(found, moment, teacher.default_duration) if moment is not None else None
    for closure in found.closures:
        whole = _period(closure.starts_at, closure.ends_at)
        delete_url = _with_next("administration:availability_closure_delete", [closure.pk], agenda_url)
        larger = bounds is not None and (
            _utc(closure.starts_at) < _utc(bounds[0]) or _utc(bounds[1]) < _utc(closure.ends_at)
        )
        if larger:
            reopen_url = _with_next(
                "administration:availability_closure_reopen",
                [closure.pk],
                agenda_url,
                debut=timeutils.to_local(bounds[0]).isoformat(),
                fin=timeutils.to_local(bounds[1]).isoformat(),
            )
            hint = (
                f"{_capitalized(_period(*bounds))}{NBSP}: il sera de nouveau proposé aux familles. Le reste de la "
                "fermeture est gardé."
            )
            actions.append(ActionLink("fermetures", "Rouvrir ce créneau seulement", reopen_url, hint, "refresh"))
            hint = f"Fermeture {whole}{NBSP}: tous ses créneaux seront de nouveau proposés aux familles."
            actions.append(ActionLink("fermetures", "Rouvrir toute la période fermée", delete_url, hint, "refresh"))
        else:
            label = "Rouvrir ce créneau" if moment is not None else "Rouvrir"
            hint = f"Fermeture {whole}{NBSP}: ses créneaux seront de nouveau proposés aux familles."
            actions.append(ActionLink("fermetures", label, delete_url, hint, "refresh"))
    if moment is not None and not found.closures and bounds is not None:
        if any(_contains(start, end, moment) for start, end in found.hours):
            url = _with_next(
                "administration:availability_closure_add",
                [teacher.pk],
                agenda_url,
                jour=day_iso,
                debut=_hm(bounds[0]),
                fin=_hm(bounds[1]),
            )
            hint = (
                f"{_capitalized(_period(*bounds))}{NBSP}: il ne sera plus proposé aux familles. Vous verrez les "
                "rendez-vous concernés avant de valider."
            )
            actions.append(ActionLink("fermetures", "Fermer ce créneau ce jour-là", url, hint, "block"))
    day_start, day_end = timeutils.day_bounds(day)
    whole_day_closed = any(
        _utc(item.starts_at) <= _utc(day_start) and _utc(day_end) <= _utc(item.ends_at) for item in found.closures
    )
    if not whole_day_closed:
        url = _with_next(
            "administration:availability_closure_add", [teacher.pk], agenda_url, jour=day_iso, journee="1"
        )
        hint = "Absence, jour férié… Vous verrez les rendez-vous concernés avant de valider."
        actions.append(ActionLink("fermetures", "Fermer toute la journée", url, hint, "block"))


def _opening_actions(result, teacher, day, moment, found, agenda_url, now):
    """Modifier ou supprimer l'ouverture ponctuelle de ce moment ; en ajouter une, ordinaire ou prioritaire."""
    actions = result.actions
    for opening in found.openings:
        kind = "l'ouverture prioritaire" if opening.priority else "l'ouverture"
        period = _capitalized(_period(opening.starts_at, opening.ends_at))
        if _utc(opening.ends_at) > now:
            url = _with_next("administration:availability_open_edit", [opening.pk], agenda_url)
            actions.append(ActionLink("ouvertures", f"Modifier {kind}", url, f"{period}.", "edit"))
        url = _with_next("administration:availability_open_delete", [opening.pk], agenda_url)
        hint = f"{period}. Les rendez-vous déjà pris ne sont pas modifiés."
        actions.append(ActionLink("ouvertures", f"Supprimer {kind}", url, hint, "trash", danger=True))
    params = {"jour": day.isoformat()}
    if moment is not None:
        end = timeutils.to_local(moment) + dt.timedelta(minutes=teacher.default_duration)
        params["debut"] = _hm(moment)
        if end.date() == day:
            params["fin"] = _hm(end)
    start_text = f" à partir de {_hm(moment)}" if moment is not None else " ce jour-là"
    url = _with_next("administration:availability_open_add", [teacher.pk], agenda_url, **params)
    hint = "Des créneaux en plus, proposés à toutes les familles."
    actions.append(ActionLink("ouvertures", f"Ajouter une ouverture ponctuelle{start_text}", url, hint))
    url = _with_next("administration:availability_open_add", [teacher.pk], agenda_url, prioritaire="1", **params)
    hint = (
        f"Créneaux proposés en priorité, par exemple aux {priority.DEFAULT_REASON}, mais ouverts à tous les élèves. "
        f"Ils ont une autre couleur et la mention «{NBSP}Prioritaire{NBSP}»."
    )
    actions.append(ActionLink("ouvertures", f"Ajouter une ouverture prioritaire{start_text}", url, hint, "star"))


def _personal_action(result, teacher, day, moment, agenda_url):
    """Ajouter un créneau personnel à cette heure (une heure par défaut) ou ce jour-là."""
    params = {"prof": teacher.pk, "jour": day.isoformat()}
    if moment is not None:
        end = timeutils.to_local(moment) + dt.timedelta(minutes=PERSONAL_DEFAULT_MINUTES)
        params["debut"] = _hm(moment)
        if end.date() == day:
            params["fin"] = _hm(end)
    label = f"Ajouter un créneau personnel à {_hm(moment)}" if moment is not None else (
        "Ajouter un créneau personnel ce jour-là"
    )
    hint = (
        "Réunion, concert, simple note… Vu seulement des agents, jamais des familles. Il bloque les réservations, "
        "sauf si vous décochez la case."
    )
    url = _with_next("staff:personal_slot_add", [], agenda_url, **params)
    result.actions.append(ActionLink("personnel", label, url, hint, "lock"))


def weekly_link(teacher):
    """Lien « Modifier les horaires habituels » (page Disponibilités, pour ce professeur)."""
    return f"{reverse('administration:availability')}?{urlencode({'prof': teacher.pk})}"


def default_teacher(user, managed, wanted):
    """Professeur proposé : celui de l'adresse, sinon le seul géré, sinon celui du professeur connecté."""
    by_id = {str(teacher.pk): teacher for teacher in managed}
    if wanted in by_id:
        return by_id[wanted]
    if len(managed) == 1:
        return managed[0]
    if not wanted and user.role == StaffUser.Role.PROFESSOR and str(user.teacher_id) in by_id:
        return by_id[str(user.teacher_id)]
    return None


@require_safe
def agenda_actions(request):
    """Que voulez-vous faire à ce moment (ou ce jour-là) dans l'agenda d'un professeur ?

    GET seulement : la page ne fait que proposer des liens vers les pages qui agissent (aucune modification ici).
    ?prof=<id>&jour=AAAA-MM-JJ&heure=HH:MM, ou ?prof=<id>&creneau=<instant ISO> ; &fragment=1 pour la boîte de
    dialogue de l'agenda ; &next=<adresse de l'agenda> pour y revenir après l'action. Réservée aux agents qui gèrent
    l'agenda concerné : sinon page 403 (ou choix d'un autre professeur), notée au journal de sécurité.
    """
    snapshot = permissions_of(request)
    user = request.user
    managed = [teacher for teacher in visible_teachers(request) if teacher.pk in snapshot.managed]
    wanted = request.GET.get("prof") or ""
    if not managed:
        security.log_event("staff_action_refused", request, user=user, action="agenda_actions")
        return message_page(
            request,
            403,
            "Lecture seule",
            "Votre compte permet de consulter l'agenda, pas de le modifier.",
        )
    if wanted and wanted not in {str(teacher.pk) for teacher in managed}:
        security.log_event("staff_action_refused", request, user=user, action="agenda_actions")
    now = timeutils.now()
    data = request.GET.copy()
    if not data.get("jour") and not data.get("creneau"):
        data["jour"] = timeutils.local_today(now).isoformat()
    form = AgendaActionsForm(data, teachers=managed)
    form.is_valid()
    cleaned = form.cleaned_data
    teacher = default_teacher(user, managed, wanted) if "prof" not in form.errors else None
    day = cleaned.get("jour")
    exact = cleaned.get("creneau")
    time = cleaned.get("heure")
    next_url = next_url_of(request)
    if not next_url and day is not None:
        next_url = agenda_url_for(teacher.pk if teacher else "", day)
    content = None
    if teacher is not None and day is not None:
        clock_message = ""
        moment = None
        if exact is not None:
            moment = timeutils.to_local(exact)
        elif time is not None:
            clock_message = clock_change_message(day, time)
            if not clock_message:
                moment = timeutils.aware(day, time)
        content = build_moment_actions(snapshot, teacher, day, moment, next_url, now, clock_message=clock_message)
    context = {
        "nav_section": "agenda",
        "form": form,
        "error_list": form.error_list(),
        "teacher": teacher,
        "teachers": managed,
        "content": content,
        "next_url": next_url,
        "weekly_url": weekly_link(teacher) if teacher is not None else "",
        "back_url": next_url or reverse("staff:agenda"),
        "agenda_name": f"Agenda {de(teacher.display_name)}" if teacher is not None else "Agenda",
    }
    fragment = request.GET.get("fragment") == "1"
    return render(request, "staff/agenda_actions_fragment.html" if fragment else "staff/agenda_actions.html", context)
