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
actions ; les autres (lecteurs, collègues en lecture seule) voient les créneaux libres et les fermetures. Depuis la
version 0.7.0-rc3, un créneau libre les mène directement à la saisie d'un rendez-vous sur ce créneau (free_slot_rows,
`can_book`) ; rien d'autre.
"""

import datetime as dt
import re
from dataclasses import dataclass, field
from urllib.parse import urlencode

from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_safe

from core import security, timeutils
from core.francais import de
from core.models import AvailabilityException, Booking, PersonalSlot, SiteSettings, StaffUser, WeeklyAvailability
from core.services import availability, categories, priority
from staff import prioritaires
from staff.agenda import safe_color
from staff.categories import look_url
from staff.common import message_page, next_url_of, permissions_of, visible_teachers
from staff.display import ClosureRow, FreeSlotRow, look_values, opening_look
from staff.forms import AgendaActionsForm, clock_change_message
from staff.links import item_copy_url, item_move_url, url_with_query

NBSP = " "
UTC = dt.timezone.utc
Kind = AvailabilityException.Kind

# Durée proposée pour un créneau personnel ajouté depuis une heure de l'agenda (réunion, répétition…).
PERSONAL_DEFAULT_MINUTES = 60


def _utc(moment):
    return moment.astimezone(UTC)


def _hm(moment):
    """« 14:00 » (heure de Paris) : valeur d'un paramètre d'adresse « HH:MM »."""
    return timeutils.format_time(moment)


def _hm_text(moment):
    """« 14:00 » dans un texte ; dans l'heure qui revient deux fois la nuit du passage à l'heure d'hiver, « 02:30 (heure
    d'été) » ou « 02:30 (heure d'hiver) » : sans cela, « de 02:30 à 02:00 » semblerait remonter le temps."""
    local = timeutils.to_local(moment)
    text = _hm(local)
    if timeutils.clock_change(local.date(), local.time().replace(second=0, microsecond=0, fold=0)) == "repeated":
        text += f" (heure d'{'été' if local.dst() else 'hiver'})"
    return text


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
# Menu « Ajouter ou modifier » de la barre de l'agenda
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MenuEntry:
    """Une entrée du menu « Ajouter ou modifier » : un lien vers la page qui fait l'action, avec une phrase d'aide.

    `key` : nom stable de l'entrée (tests, gabarit) ; `label` : ce qui suit « Ajouter » ou « Modifier » dans le menu
    (« Des créneaux prioritaires ») ; le titre du groupe est lu avant lui par les lecteurs d'écran.
    """

    key: str
    label: str
    hint: str
    url: str
    icon: str = "plus"


@dataclass(frozen=True)
class EditMenu:
    """Les deux groupes du menu : « Ajouter » et « Modifier ». Vide (faux) pour un agent qui ne peut rien y faire."""

    add: tuple = ()
    change: tuple = ()

    def __bool__(self):
        return bool(self.add or self.change)

    def entry(self, key):
        """Entrée de ce nom, ou None (tests, et liens repris ailleurs dans la page)."""
        return next((item for item in (*self.add, *self.change) if item.key == key), None)


def _availability_section(teacher, section):
    """Section de la page Disponibilités du professeur ; « duree » ouvre le formulaire « Changer »."""
    params = {"prof": teacher.pk}
    if section == "duree":
        params["changer"] = "duree"
    return f"{reverse('administration:availability')}?{urlencode(params)}#{section}"


def edit_menu(
    snapshot,
    teachers,
    single,
    monday,
    today,
    agenda_url,
    *,
    booking_url="",
    personal_url="",
    categories_url="",
    teacher_url="",
):
    """Menu « Ajouter ou modifier » de la barre de l'agenda (EditMenu).

    Professeur concerné : celui de l'agenda affiché (`single`), s'il est géré par l'agent ; en vue « Tous les
    professeurs », le seul agenda que l'agent gère, ou, s'il en gère plusieurs, la page « Pour quel professeur ? »
    (administration:availability_open_add_choose, paramètre « cible »), qui mène ensuite à la même page. Agenda
    affiché en lecture seule (lecteur, collègue d'un professeur) : aucune entrée sur ses disponibilités. Chaque page
    visée revérifie les droits : ces liens ne sont qu'un raccourci.

    Les entrées « Un rendez-vous », « Un créneau personnel » et « Les catégories de l'agenda » reprennent les liens
    déjà calculés par la vue (`booking_url`, `personal_url`, `categories_url` : vides si l'agent n'y a pas droit),
    qui choisissent eux-mêmes le professeur. Les ajouts reprennent le premier jour à venir de la semaine affichée et
    reviennent à l'agenda (`next`) ; les « Modifier » mènent à la section de la page Disponibilités.
    « Un professeur » (`teacher_url`, administrateur seulement) : le menu reste là même quand le site n'a encore aucun
    professeur, pour tout commencer depuis l'agenda.
    """
    # Ses entrées (sauf « Un rendez-vous », lien calculé par la vue) touchent aux disponibilités (version 1.2.0).
    managed = [teacher for teacher in teachers if teacher.pk in snapshot.availability]
    if single is not None:
        target = single if single.pk in snapshot.availability else None
        choose = False
    else:
        target = managed[0] if len(managed) == 1 else None
        choose = len(managed) > 1
    day = max(monday, today)

    def chooser(cible):
        query = {"cible": cible, "jour": day.isoformat(), "next": agenda_url}
        return f"{reverse('administration:availability_open_add_choose')}?{urlencode(query)}"

    def adding(route, cible, **params):
        if target is not None:
            return _with_next(route, [target.pk], agenda_url, **params)
        return chooser(cible) if choose else ""

    def changing(section):
        # Les sections de la page Disponibilités (#horaires-habituels…) portent le même nom que la « cible » de la
        # page « Pour quel professeur ? » qui y mène (administration.views_availability.CHOOSE_TARGETS).
        if target is not None:
            return _availability_section(target, section)
        return chooser(section) if choose else ""

    add = [
        MenuEntry("rendez-vous", "Un rendez-vous", "Pour une famille, sur un créneau libre.", booking_url, "user"),
        MenuEntry(
            "creneaux-ponctuels",
            "Des créneaux ponctuels",
            "Un jour précis, en plus des horaires habituels.",
            adding("administration:availability_open_add", "ajouter-creneaux-ponctuels", jour=day.isoformat()),
        ),
        MenuEntry(
            "creneaux-prioritaires",
            "Des créneaux prioritaires",
            "Par exemple pour les élèves qui préparent un examen.",
            adding(
                "administration:availability_open_add",
                "ajouter-creneaux-prioritaires",
                prioritaire="1",
                jour=day.isoformat(),
            ),
            "star",
        ),
        MenuEntry(
            "fermeture",
            "Une fermeture",
            "Absence, vacances, jour férié.",
            adding("administration:availability_closure_add", "fermer-une-periode", jour=day.isoformat()),
            "block",
        ),
        MenuEntry(
            "creneau-personnel",
            "Un créneau personnel",
            "Réunion, concert, simple note… vu seulement des agents.",
            personal_url,
            "lock",
        ),
        MenuEntry(
            "horaires-habituels",
            "Des horaires habituels",
            "Les créneaux qui reviennent chaque semaine.",
            adding("administration:availability_weekly_add", "ajouter-horaires-habituels", jour=day.weekday()),
            "clock",
        ),
        MenuEntry(
            "professeur",
            "Un professeur",
            "Sa fiche, puis ses horaires habituels.",
            teacher_url,
            "music",
        ),
    ]
    if target is not None:
        duration_hint = f"Durée habituelle{NBSP}: {availability.duration_text(target.default_duration)}."
    else:
        duration_hint = "La durée habituelle de chaque professeur."
    change = [
        MenuEntry(
            "modifier-horaires-habituels",
            "Les horaires habituels",
            "Changer ou retirer les créneaux de chaque semaine.",
            changing("horaires-habituels"),
            "clock",
        ),
        MenuEntry(
            "modifier-creneaux-ponctuels",
            "Les créneaux ponctuels et prioritaires",
            "Modifier ou supprimer ceux déjà ajoutés.",
            changing("creneaux-ponctuels"),
            "edit",
        ),
        MenuEntry(
            "modifier-fermetures",
            "Les fermetures (rouvrir)",
            "Rouvrir une période fermée.",
            changing("fermetures"),
            "refresh",
        ),
        MenuEntry(
            "modifier-duree",
            "La durée des rendez-vous",
            duration_hint,
            changing("duree"),
            "clock",
        ),
        MenuEntry(
            "categories",
            "Les catégories de l'agenda",
            "Réunion, examen blanc, concert… et leurs couleurs.",
            categories_url,
            "tag",
        ),
    ]
    return EditMenu(
        add=tuple(item for item in add if item.url), change=tuple(item for item in change if item.url)
    )


# ---------------------------------------------------------------------------
# Créneaux libres et fermetures dessinés dans la grille (agenda d'un seul professeur)
# ---------------------------------------------------------------------------


def free_slot_rows(
    teacher,
    monday,
    now,
    *,
    can_manage,
    agenda_url,
    can_book=False,
    show_teacher=False,
    settings=None,
    personal_slots=None,
    openings=None,
):
    """Créneaux libres de la semaine tels que les familles les voient (FreeSlotRow), ordinaires et prioritaires.

    Même calcul que le site des familles (core.services.availability, horizon de réservation compris) : un créneau
    réservé, fermé ou bloqué par un créneau personnel n'y est pas. Professeur qui ne propose plus de rendez-vous en
    ligne : aucun. `personal_slots` : créneaux personnels de CE professeur pour la semaine, déjà lus par l'agenda
    (None : lus par le moteur). `openings` : ouvertures ponctuelles de la semaine (week_exceptions) : un créneau pris
    dans une ouverture prend sa catégorie et sa couleur (opening_for).
    `can_manage` : la case ouvre « Que voulez-vous faire ? » (actions_url) ; sinon, avec `can_book` (agenda consulté
    sans le gérer, version 0.7.0-rc3), elle ouvre directement la saisie d'un rendez-vous sur ce créneau (create_url).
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
                    # Saisie d'un rendez-vous : selon le profil (constat d'audit DRO-03, consultation seule).
                    create_url=prioritaires.create_url(teacher.pk, day, slot, agenda_url) if can_book else "",
                    actions_url=actions_url(teacher.pk, day, agenda_url, moment=slot.starts_at) if can_manage else "",
                    show_teacher=show_teacher,
                    **opening_look(openings, teacher.pk, slot.starts_at),
                )
            )
    return rows



def week_hours(teachers, monday, exceptions):
    """Heures d'ouverture de la semaine, par professeur : {professeur: {date: [(début, fin), …]}} (instants UTC).

    Horaires habituels lus en UNE requête pour tous les professeurs ; ouvertures ponctuelles prises dans `exceptions`
    (week_exceptions). Sert à dessiner les fermetures (closure_rows) et à signaler, dans la liste de la semaine, une
    fermeture qui ne touche aucune heure d'ouverture (week_changes).
    """
    teachers = list(teachers)
    sunday = monday + dt.timedelta(days=6)
    rules = {}
    weekly = WeeklyAvailability.objects.filter(teacher_id__in=[teacher.pk for teacher in teachers])
    for rule in weekly.order_by("weekday", "start_time"):
        rules.setdefault(rule.teacher_id, []).append(rule)
    result = {}
    for teacher in teachers:
        openings = [item for item in exceptions if item.kind == Kind.OPEN and item.teacher_id == teacher.pk]
        result[teacher.pk] = availability.opening_hours_by_day(
            teacher, monday, sunday, openings=openings, rules=rules.get(teacher.pk, [])
        )
    return result


def _touches_hours(hours, start, end):
    """La période [start, end) touche-t-elle une heure d'ouverture ({date: [(début, fin)]}, instants UTC) ?"""
    return any(
        range_start < _utc(end) and _utc(start) < range_end
        for ranges in hours.values()
        for range_start, range_end in ranges
    )


def closure_rows(teacher, monday, *, can_manage, agenda_url, show_teacher=False, exceptions=None, hours=None):
    """Heures habituelles fermées de la semaine (ClosureRow) : chaque fermeture, coupée aux heures d'ouverture du
    professeur ce jour-là (horaires habituels et ouvertures ponctuelles). Une fermeture qui ne touche aucune heure
    d'ouverture n'est pas dessinée (elle reste dans la liste au-dessus de la grille). `exceptions` : week_exceptions
    déjà lues (None : lues ici) ; `hours` : heures d'ouverture de ce professeur (week_hours), None : lues ici.

    Le motif d'une fermeture, saisi librement (« arrêt maladie »…), n'est montré qu'aux agents qui GÈRENT ce
    professeur (`can_manage`), comme sur la page Disponibilités : les lecteurs et les collègues en lecture seule ne
    lisent que « Fermé ».
    """
    sunday = monday + dt.timedelta(days=6)
    if exceptions is None:
        exceptions = week_exceptions([teacher.pk], monday)
    closures = [item for item in exceptions if item.kind == Kind.CLOSED and item.teacher_id == teacher.pk]
    if not closures:
        return []
    if hours is None:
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
                        reason=closure.reason if can_manage else "",
                        actions_url=actions_url(teacher.pk, day, agenda_url, moment=part_start) if can_manage else "",
                        show_teacher=show_teacher,
                        **look_values(closure),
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
    reason: str  # motif saisi librement : vide pour un agent qui ne gère pas ce professeur
    edit_url: str = ""  # ouverture seulement
    delete_url: str = ""  # supprimer l'ouverture, ou rouvrir (supprimer la fermeture)
    # Fermeture qui ne touche aucune heure d'ouverture de la semaine (morceau resté après « Rouvrir ce créneau
    # seulement », jour sans horaire…) : la liste le dit, pour qu'elle ne paraisse pas absurde.
    outside_hours: bool = False
    # Catégorie (vide : catégorie de base) et page « Catégorie, couleur et rappel » (agent qui gère cet agenda).
    category_name: str = ""
    look_url: str = ""
    # « Déplacer » et « Dupliquer » (agent qui gère cet agenda ; staff/agenda_moves.py) ; ouverture répétée chaque
    # semaine (le détail le dit).
    move_url: str = ""
    copy_url: str = ""
    in_series: bool = False

    @property
    def is_closure(self):
        return self.kind == "closure"


def week_exceptions(teacher_ids, monday):
    """Ouvertures ponctuelles (prioritaires ou non) et fermetures de la semaine de ces professeurs, en une requête,
    triées par début."""
    start, _ = timeutils.day_bounds(monday)
    _, end = timeutils.day_bounds(monday + dt.timedelta(days=6))
    return list(
        AvailabilityException.objects.filter(teacher_id__in=list(teacher_ids), starts_at__lt=end, ends_at__gt=start)
        .select_related("category")
        .order_by("starts_at", "pk")
    )


def week_changes(snapshot, shown_teachers, exceptions, agenda_url, hours=None):
    """Ouvertures ponctuelles ORDINAIRES et fermetures de la semaine, des professeurs affichés (ChangeItem).

    `exceptions` : week_exceptions. Les ouvertures prioritaires sont préparées par staff/prioritaires.py (même liste,
    présentation propre). Liens « Modifier », « Supprimer », « Rouvrir » seulement pour un agent qui gère ce
    professeur. Le motif saisi librement (« arrêt maladie »…) aussi : avant l'agenda modifiable, il n'était lu que sur
    la page Disponibilités, réservée aux agents qui gèrent le planning ; les lecteurs et les collègues en lecture seule
    lisent seulement « Fermé » ou « Ouverture ». `hours` : heures d'ouverture de la semaine par professeur
    (week_hours), pour signaler une fermeture qui n'en touche aucune ; None : rien n'est signalé.
    """
    names = {teacher.pk: teacher.display_name for teacher in shown_teachers}
    result = []
    for item in exceptions:
        if item.teacher_id not in names or (item.kind == Kind.OPEN and item.priority):
            continue
        managed = item.teacher_id in snapshot.availability
        closure = item.kind == Kind.CLOSED
        item_kind = categories.CLOSURE if closure else categories.OPENING
        future = item.ends_at > timeutils.now()
        edit_url = delete_url = ""
        if managed and closure:
            delete_url = _with_next("administration:availability_closure_delete", [item.pk], agenda_url)
        elif managed:
            edit_url = _with_next("administration:availability_open_edit", [item.pk], agenda_url)
            delete_url = _with_next("administration:availability_open_delete", [item.pk], agenda_url)
        outside = (
            closure
            and hours is not None
            and not _touches_hours(hours.get(item.teacher_id, {}), item.starts_at, item.ends_at)
        )
        result.append(
            ChangeItem(
                kind="closure" if closure else "opening",
                starts_at=item.starts_at,
                teacher_name=names[item.teacher_id],
                period=prioritaires.period_text(item.starts_at, item.ends_at),
                period_phrase=prioritaires.period_phrase(item.starts_at, item.ends_at),
                reason=item.reason if managed else "",
                edit_url=edit_url,
                delete_url=delete_url,
                outside_hours=outside,
                category_name=look_values(item)["category_name"],
                look_url=look_url(categories.CLOSURE if closure else categories.OPENING, item.pk, agenda_url)
                if managed
                else "",
                move_url=item_move_url(item_kind, item.pk, agenda_url) if managed and future else "",
                copy_url=item_copy_url(item_kind, item.pk, agenda_url) if managed else "",
                in_series=item.series is not None,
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
    # Fin du nom de l'action lue seulement par les lecteurs d'écran (« (de 09:30 à la fin de la journée) ») : deux
    # actions de même libellé, pour deux fermetures, gardent des noms distincts.
    sr_suffix: str = ""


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


def _opening_conflicts(teacher, day, openings, now):
    """{identifiant : availability.DurationClash} des créneaux ponctuels ou prioritaires `openings` (pas encore
    terminés) qui chevauchent des heures d'une autre durée, avec ce que voient les familles. Deux requêtes, aucune
    sans créneaux à vérifier."""
    current = [item for item in openings if _utc(item.ends_at) > _utc(now)]
    if not current:
        return {}
    day_start, day_end = timeutils.day_bounds(day)
    rules = list(WeeklyAvailability.objects.filter(teacher=teacher))
    known = list(
        AvailabilityException.objects.filter(
            teacher=teacher, kind=Kind.OPEN, starts_at__lt=day_end, ends_at__gt=day_start
        )
    )
    found = {}
    for item in current:
        clash = availability.opening_conflict(teacher, item, rules=rules, openings=known)
        if clash is not None:
            found[item.pk] = clash
    return found


def _period(start, end):
    """Période en français, au milieu d'une phrase (heure de Paris), écrite jour par jour, sans « 00:00 » :
    « de 14:00 à 14:30 », « de 09:30 à la fin de la journée », « du début de la journée à 09:00 », « toute la journée
    du jeudi 12 novembre », « du lundi 9 novembre au vendredi 13 novembre inclus », « du jeudi 12 novembre à 09:30
    jusqu'à la fin du vendredi 13 novembre », « du jeudi 12 novembre à 14:00 au vendredi 13 novembre à 10:00 »."""
    local_start, local_end = timeutils.to_local(start), timeutils.to_local(end)
    midnight = dt.time(0, 0)
    from_start, to_end = local_start.time() == midnight, local_end.time() == midnight
    first = local_start.date()
    last = local_end.date() - dt.timedelta(days=1) if to_end and local_end.date() > first else local_end.date()
    if last == first:
        if from_start and to_end:
            return f"toute la journée du {timeutils.format_day(first, with_year=False)}"
        if from_start:
            return f"du début de la journée à {_hm_text(end)}"
        if to_end:
            return f"de {_hm_text(start)} à la fin de la journée"
        return f"de {_hm_text(start)} à {_hm_text(end)}"
    first_text = timeutils.format_day(first, with_year=False)
    last_text = timeutils.format_day(last, with_year=False)
    if from_start and to_end:
        return f"du {first_text} au {last_text} inclus"
    if to_end:
        return f"du {first_text} à {_hm_text(start)} jusqu'à la fin du {last_text}"
    if from_start:
        return f"du {first_text} au {last_text} à {_hm_text(end)}"
    return f"du {first_text} à {_hm_text(start)} au {last_text} à {_hm_text(end)}"


def _hours(start, end):
    """« 14:00 – 14:30 » : horaire court d'un rendez-vous ou d'un créneau."""
    return f"{_hm_text(start)}{NBSP}–{NBSP}{_hm_text(end)}"


def _capitalized(text):
    return f"{text[:1].upper()}{text[1:]}"


def _aligned_slot(blocks, moment):
    """Créneau qui contient `moment`, compté depuis le début de son bloc, à la durée de ce bloc (comme le découpage
    proposé aux familles : 15 minutes le matin, 1 heure l'après-midi…), ou None si `moment` n'est dans aucun bloc."""
    block = availability.block_at(blocks, moment)
    if block is None:
        return None
    step = dt.timedelta(minutes=block.minutes)
    offset = (_utc(moment) - block.starts_at) // step
    slot_start = block.starts_at + offset * step
    if slot_start + step <= block.ends_at:
        return timeutils.to_local(slot_start), timeutils.to_local(slot_start + step)
    return None


def _minutes_at(found, moment, teacher):
    """Durée d'un rendez-vous à l'heure `moment` : celle du bloc qui la contient (horaires habituels ou créneaux
    ponctuels, chacun avec sa durée), sinon la durée habituelle du professeur."""
    block = availability.block_at(found.blocks, moment) if moment is not None else None
    return block.minutes if block is not None else teacher.default_duration


def _union(intervals):
    """Intervalles [début, fin) fusionnés quand ils se touchent ou se chevauchent (instants UTC, triés)."""
    merged = []
    for start, end in sorted((_utc(start), _utc(end)) for start, end in intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _covers(union, start, end):
    """[start, end) est-il entièrement dans l'un des intervalles fusionnés `union` (_union) ?"""
    return any(low <= _utc(start) and _utc(end) <= high for low, high in union)


def _wall_clock(moment):
    """(jour, « HH:MM ») qui désignent `moment` dans un formulaire « jour + heure », ou None s'il tombe dans un
    changement d'heure (02:30 existe deux fois en octobre : le formulaire comprendrait peut-être l'autre).

    Un créneau qui finit à minuit donne le jour suivant à 00:00 : c'est à l'appelant de passer ce jour de fin au
    formulaire (fermeture), ou de ne pas préremplir l'heure de fin (formulaires d'une seule journée).
    """
    local = timeutils.to_local(moment)
    # fold=0 : l'heure telle qu'on la saisit (la seconde 02:30 d'octobre porte fold=1, qui masquerait l'ambiguïté).
    wall = local.time().replace(second=0, microsecond=0, fold=0)
    if timeutils.clock_change(local.date(), wall):
        return None
    return local.date(), f"{wall:%H:%M}"


def _form_hours(moment, minutes, day):
    """Paramètres « debut » (et « fin », `minutes` plus tard) d'un formulaire d'une seule journée, pour une heure de
    `day` ; {} si l'heure tombe dans un changement d'heure (le formulaire ne saurait pas la désigner)."""
    start = _wall_clock(moment) if moment is not None else None
    if start is None or start[0] != day:
        return {}
    params = {"debut": start[1]}
    end = _wall_clock(timeutils.to_local(_utc(moment) + dt.timedelta(minutes=minutes)))
    if end is not None and end[0] == day:
        params["fin"] = end[1]
    return params


def build_moment_actions(
    snapshot, teacher, day, moment, agenda_url, now, clock_message="", settings=None, *, exact=False
):
    """Ce qui se trouve à ce moment (ou ce jour-là) dans l'agenda de `teacher`, et ce que l'agent peut y faire.

    `moment` : instant choisi (heure de Paris), ou None pour la journée entière. `exact` : le moment est le début d'un
    créneau précis (paramètre « creneau » : clic sur un créneau libre de la grille), et non une heure cliquée. L'agent
    gère cet agenda (vérifié par la vue). Aucune écriture.
    """
    result = MomentActions(teacher=teacher, day=day, moment=moment, clock_message=clock_message)
    day_start, day_end = timeutils.day_bounds(day)
    day_text = timeutils.format_day(day)
    result.title = f"{day_text[:1].upper()}{day_text[1:]}" + (f" à {_hm_text(moment)}" if moment is not None else "")
    result.past = _utc(moment if moment is not None else day_end) <= now
    settings = settings or SiteSettings.load()

    # Créneaux que l'agent peut proposer ce jour-là : libres (ceux des familles), et ceux qu'un créneau personnel
    # bloque (un agent peut y placer un rendez-vous en le confirmant). Même calcul que la saisie d'un rendez-vous.
    agent_slots = (
        availability.free_slots(teacher, day, now=now, settings=settings, include_personal=True)
        if teacher.active
        else []
    )
    day_free = [slot for slot in agent_slots if not slot.personal]
    day_personal_free = [slot for slot in agent_slots if slot.personal]
    exceptions = list(
        AvailabilityException.objects.filter(teacher=teacher, starts_at__lt=day_end, ends_at__gt=day_start).order_by(
            "starts_at", "pk"
        )
    )
    day_closures = [item for item in exceptions if item.kind == Kind.CLOSED]
    openings = [item for item in exceptions if item.kind == Kind.OPEN]
    # Blocs du jour, chacun avec sa durée (durées différentes selon l'heure), et heures d'ouverture qu'ils couvrent.
    blocks = availability.blocks_by_day(teacher, day, day, openings=openings)[day]
    hours = availability.merge_ranges((block.starts_at, block.ends_at) for block in blocks)
    bookings = list(
        Booking.objects.filter(teacher=teacher, starts_at__lt=day_end, ends_at__gt=day_start)
        .exclude(status__in=Booking.FREEING_STATUSES)
        .exclude(anonymized_at__isnull=False)  # plus de date réelle (audit RGP-06)
        .defer("email", "phone")
        .order_by("starts_at", "pk")
    )
    personal_slots = list(
        PersonalSlot.objects.filter(teacher=teacher, starts_at__lt=day_end, ends_at__gt=day_start).order_by(
            "starts_at", "pk"
        )
    )
    rules = _weekly_rules_of(teacher, day)
    free, personal_free, closures = day_free, day_personal_free, day_closures
    day_bookings = bookings

    if moment is not None:
        free = [slot for slot in free if _contains(slot.starts_at, slot.ends_at, moment)]
        personal_free = [slot for slot in personal_free if _contains(slot.starts_at, slot.ends_at, moment)]
        closures = [item for item in closures if _contains(item.starts_at, item.ends_at, moment)]
        openings = [item for item in openings if _contains(item.starts_at, item.ends_at, moment)]
        bookings = [item for item in bookings if _contains(item.starts_at, item.ends_at, moment)]
        personal_slots = [item for item in personal_slots if _contains(item.starts_at, item.ends_at, moment)]
        local_time = timeutils.to_local(moment).time()
        rules = [rule for rule in rules if rule.start_time <= local_time < rule.end_time]

    # Journée fermée : toute la journée (fermetures fusionnées : une journée fermée en deux morceaux l'est aussi), ou
    # toutes ses heures d'ouverture. Au-delà de l'horizon de réservation, ni les familles ni les agents ne réservent.
    closed = _union((item.starts_at, item.ends_at) for item in day_closures)
    horizon_day = timeutils.local_today(now) + dt.timedelta(days=settings.booking_horizon_days)
    found = Found(
        day_free=day_free,
        free=free,
        closures=closures,
        openings=openings,
        bookings=bookings,
        personal_slots=personal_slots,
        rules=rules,
        hours=hours,
        blocks=blocks,
        day_closures=day_closures,
        day_personal_free=day_personal_free,
        personal_free=personal_free,
        whole_day_closed=_covers(closed, day_start, day_end),
        hours_closed=bool(hours) and all(_covers(closed, start, end) for start, end in hours),
        beyond_horizon=day > horizon_day,
        horizon_day=horizon_day,
        open_from=day - dt.timedelta(days=settings.booking_horizon_days),
    )
    _states(result, teacher, day, moment, found, agenda_url, now)
    # Version 1.2.0 : les actions sur les rendez-vous suivent « Rendez-vous des familles » du profil, les autres
    # (fermetures, créneaux, créneaux personnels, horaires) « Disponibilités ». Chaque page revérifie.
    books = teacher.pk in snapshot.managed
    plans = teacher.pk in snapshot.availability
    if not result.past:
        context = (teacher, day, moment, found, agenda_url)
        if books:
            _booking_actions(result, *context)
        if plans:
            _closure_actions(result, *context)
            _opening_actions(result, *context, now)
            end = _personal_end(moment, day_free + day_personal_free, day_bookings) if exact else None
            _personal_action(result, teacher, day, moment, agenda_url, end=end)
    if plans:
        _weekly_action(result, teacher, day)
    return result


def _personal_end(moment, slots, bookings):
    """Fin proposée pour un créneau personnel lancé depuis un créneau précis : la fin de ce créneau (30 minutes pour
    un créneau de 30 minutes, et non une heure qui déborderait sur le rendez-vous suivant), sinon une heure ; jamais
    après le début du rendez-vous suivant. None si le moment n'est pas connu."""
    if moment is None:
        return None
    slot = next((item for item in slots if _utc(item.starts_at) == _utc(moment)), None)
    end = slot.ends_at if slot is not None else moment + dt.timedelta(minutes=PERSONAL_DEFAULT_MINUTES)
    following = [
        booking.starts_at for booking in bookings if _utc(moment) < _utc(booking.starts_at) < _utc(end)
    ]
    return min(following, key=_utc) if following else end


@dataclass(frozen=True)
class Found:
    """Ce que l'agenda contient ce jour-là (`day_…`, `hours`) et au moment choisi (les autres listes ; toute la journée
    si aucun moment n'est choisi)."""

    day_free: list
    free: list
    closures: list
    openings: list
    bookings: list
    personal_slots: list
    rules: list
    hours: list  # heures d'ouverture du jour (instants UTC), avant fermetures
    blocks: list = field(default_factory=list)  # blocs du jour (availability.Block : début, fin, durée)
    day_closures: list = field(default_factory=list)
    day_personal_free: list = field(default_factory=list)  # créneaux bloqués par un créneau personnel
    personal_free: list = field(default_factory=list)
    whole_day_closed: bool = False  # les fermetures couvrent toute la journée
    hours_closed: bool = False  # les fermetures couvrent toutes les heures d'ouverture du jour (il y en a)
    beyond_horizon: bool = False  # jour au-delà de l'horizon de réservation
    horizon_day: dt.date | None = None  # dernier jour réservable aujourd'hui
    open_from: dt.date | None = None  # jour où ce jour-là deviendra réservable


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
                f"{_hm_text(slot.starts_at)}{' (prioritaire)' if slot.priority else ''}",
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
        text = f"Fermé{NBSP}: {_period(closure.starts_at, closure.ends_at)}. Aucun créneau n'est proposé aux familles."
        states.append(StateLine("closure", text + reason))
    conflicts = _opening_conflicts(teacher, day, found.openings, now)
    for opening in found.openings:
        # Chaque plage dit la durée de ses rendez-vous (durées différentes selon les heures).
        kind = "Créneaux prioritaires" if opening.priority else "Créneaux ponctuels"
        reason = f" ({opening.reason})" if opening.reason else ""
        minutes = availability.of_duration(opening.duration or teacher.default_duration)
        text = f"{kind} {_period(opening.starts_at, opening.ends_at)}{reason}, rendez-vous {minutes}."
        clash = conflicts.get(opening.pk)
        if clash is not None:
            # Des heures d'une autre durée chevauchent ces créneaux : la durée prévue n'est pas forcément celle que
            # voient les familles (à début égal, les horaires habituels l'emportent). La fenêtre le dit.
            offered = clash.offered
            if offered and all(span.minutes == clash.minutes for span in offered):
                text = (
                    f"{text} D'autres heures de ce jour-là, d'une autre durée, les chevauchent et ne sont pas "
                    f"proposées sur ces heures{NBSP}: corrigez-le sur la page Disponibilités."
                )
            else:
                text = (
                    f"{text[:-1]} prévus, mais d'autres heures de ce jour-là ont une autre durée{NBSP}: les familles "
                    f"voient {availability.offered_text(offered)} sur ces heures. Corrigez-le sur la page "
                    "Disponibilités."
                )
        states.append(StateLine("opening", text))
    for rule in found.rules:
        minutes = availability.of_duration(rule.duration or teacher.default_duration)
        states.append(
            StateLine(
                "weekly",
                f"Horaires habituels{NBSP}: chaque {rule.get_weekday_display().lower()}, de {rule.start_time:%H:%M} à "
                f"{rule.end_time:%H:%M}, rendez-vous {minutes}.",
            )
        )
    if moment is not None and not now_free and not found.bookings and not found.closures:
        if any(_contains(start, end, moment) for start, end in found.hours):
            if not result.past:
                states.append(StateLine("none", "Aucun créneau libre à cette heure."))
        else:
            states.append(StateLine("none", "Aucun créneau n'est proposé aux familles à cette heure."))


def _horizon_text(found):
    """« Les réservations sont ouvertes jusqu'au … » : pourquoi un jour trop lointain n'a aucun créneau libre."""
    return (
        f"Les réservations sont ouvertes jusqu'au {timeutils.format_day(found.horizon_day)}, pour les familles comme "
        f"dans l'agenda. Ce jour-là le sera à partir du {timeutils.format_day(found.open_from)}."
    )


def _count_text(count, singular, plural):
    return f"{count}{NBSP}{singular if count == 1 else plural}"


def _booking_actions(result, teacher, day, moment, found, agenda_url):
    """« Nouveau rendez-vous » : sur le créneau choisi, sinon un autre créneau du jour ; sinon, dire pourquoi c'est
    impossible ce jour-là et ce qu'il faut faire d'abord (rouvrir, ajouter des créneaux ponctuels, attendre
    l'horizon)."""
    day_iso = day.isoformat()
    actions = result.actions
    if not teacher.active:
        result.notes.append(
            f"{teacher.display_name} est hors réservation pour l'instant{NBSP}: aucun rendez-vous ne peut être "
            f"ajouté dans son agenda. Un administrateur peut choisir «{NBSP}Remettre dans la réservation{NBSP}» sur "
            "la page Professeurs."
        )
        return
    if found.beyond_horizon:
        result.notes.append(f"Aucun rendez-vous ne peut encore être ajouté ce jour-là. {_horizon_text(found)}")
        return
    if moment is not None and found.free:
        slot = found.free[0]
        hint = _capitalized(_period(slot.starts_at, slot.ends_at))
        if slot.priority:
            hint += f", créneau prioritaire{NBSP}: la fiche demande si l'élève fait partie des {slot.priority_reason}"
        url = _with_next("staff:booking_create", [], agenda_url, prof=teacher.pk, jour=day_iso, creneau=slot.iso)
        actions.append(
            ActionLink("rendez-vous", "Nouveau rendez-vous sur ce créneau", url, hint=f"{hint}.", primary=True)
        )
        return
    if moment is not None and found.personal_free:
        # Créneau bloqué par un créneau personnel : la saisie le propose, marqué « Personnel », après confirmation.
        slot = found.personal_free[0]
        hint = (
            f"{_capitalized(_period(slot.starts_at, slot.ends_at))}{NBSP}: le créneau personnel {slot.personal_titles} "
            "bloque cette heure. Vous devrez confirmer pour y placer le rendez-vous."
        )
        url = _with_next("staff:booking_create", [], agenda_url, prof=teacher.pk, jour=day_iso, creneau=slot.iso)
        label = "Nouveau rendez-vous sur ce créneau (confirmation demandée)"
        actions.append(ActionLink("rendez-vous", label, url, hint=hint, primary=True))
        return
    url = _with_next("staff:booking_create", [], agenda_url, prof=teacher.pk, jour=day_iso)
    if found.day_free:
        count = len(found.day_free)
        choice = (
            f"{_count_text(count, 'créneau libre', 'créneaux libres')} ce jour-là{NBSP}: vous choisirez l'heure à "
            "l'étape suivante."
        )
        hint = f"Aucun créneau libre à {_hm_text(moment)}. {choice}" if moment is not None else _capitalized(choice)
        actions.append(ActionLink("rendez-vous", "Nouveau rendez-vous ce jour-là", url, hint=hint))
        return
    if found.day_personal_free:
        count = len(found.day_personal_free)
        hint = (
            f"Aucun créneau libre ce jour-là, mais {_count_text(count, 'créneau bloqué', 'créneaux bloqués')} par un "
            f"créneau personnel{NBSP}: vous pourrez y placer un rendez-vous en le confirmant."
        )
        label = "Nouveau rendez-vous ce jour-là (confirmation demandée)"
        actions.append(ActionLink("rendez-vous", label, url, hint=hint))
        return
    if found.hours and found.hours_closed:
        result.notes.append(
            f"Aucun créneau libre ce jour-là{NBSP}: toutes ses heures sont fermées. Pour y placer un rendez-vous, "
            f"rouvrez d'abord le créneau ou la période fermée (rubrique «{NBSP}Fermer ou rouvrir{NBSP}», ci-dessous)."
        )
    elif not found.hours and found.whole_day_closed:
        result.notes.append(
            f"Aucun horaire ce jour-là, et la journée est fermée. Pour y placer un rendez-vous, rouvrez "
            f"d'abord la journée (rubrique «{NBSP}Fermer ou rouvrir{NBSP}», ci-dessous), puis ajoutez des créneaux "
            "ponctuels."
        )
    elif not found.hours:
        result.notes.append(
            "Aucun horaire ce jour-là. Pour y placer un rendez-vous, ajoutez d'abord des créneaux "
            "ponctuels (ci-dessous), puis choisissez l'un d'eux."
        )
    elif any(_touches_hours({day: found.hours}, item.starts_at, item.ends_at) for item in found.day_closures):
        result.notes.append(
            f"Aucun créneau libre ce jour-là{NBSP}: ils sont déjà pris, fermés ou passés. Pour y placer un "
            f"rendez-vous, rouvrez un créneau fermé (rubrique «{NBSP}Fermer ou rouvrir{NBSP}», ci-dessous), ou ajoutez "
            "des créneaux ponctuels à une autre heure."
        )
    else:
        result.notes.append(
            f"Aucun créneau libre ce jour-là{NBSP}: ils sont déjà pris ou passés. Pour ajouter un rendez-vous, ajoutez "
            "des créneaux ponctuels à une autre heure (ci-dessous), puis choisissez l'un d'eux."
        )


def _slot_bounds(found, moment):
    """Créneau qui contient `moment` : le créneau libre, le rendez-vous, le créneau bloqué par un créneau personnel,
    sinon le découpage du bloc qui contient cette heure, à sa durée."""
    if found.free:
        return found.free[0].starts_at, found.free[0].ends_at
    if found.bookings:
        return timeutils.to_local(found.bookings[0].starts_at), timeutils.to_local(found.bookings[0].ends_at)
    if found.personal_free:
        return found.personal_free[0].starts_at, found.personal_free[0].ends_at
    return _aligned_slot(found.blocks, moment)


def _join(items):
    """« a », « a et b », « a, b et c »."""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} et {items[-1]}"


def _slot_outcome(closure, start, end):
    """Ce que devient le créneau [start, end) une fois rouvert dans `closure` : proposition sans majuscule, finie par
    un point. Même calcul que la confirmation et le message de « Rouvrir ce créneau »
    (core.services.availability.reopen_obstacles) : une autre fermeture qui le couvre encore, un rendez-vous gardé, un
    créneau personnel qui bloque les réservations."""
    obstacles = availability.reopen_obstacles(closure.teacher_id, start, end, closure_pk=closure.pk)
    if len(obstacles.closures) == 1:
        other = obstacles.closures[0]
        return (
            f"ce créneau restera fermé par une autre fermeture ({_period(other.starts_at, other.ends_at)}), à "
            "rouvrir aussi pour qu'il soit proposé aux familles."
        )
    if obstacles.closures:
        return "ce créneau restera fermé par d'autres fermetures, à rouvrir aussi pour qu'il soit proposé aux familles."
    if obstacles.bookings:
        return "le rendez-vous qui l'occupe est gardé, et ce créneau ne sera proposé aux familles que s'il se libère."
    if obstacles.personal_blocks:
        return (
            "un créneau personnel qui bloque les réservations l'occupe, et ce créneau ne sera proposé aux familles "
            "qu'une fois ce créneau personnel supprimé, ou modifié pour ne plus bloquer."
        )
    return "ce créneau sera de nouveau proposé aux familles."


def _period_outcome(closure):
    """Ce que deviennent les créneaux de toute la fermeture une fois supprimée (« Rouvrir toute la période fermée ») :
    tous proposés aux familles, sauf ceux qu'occupent encore des rendez-vous gardés, des créneaux personnels qui
    bloquent les réservations, ou que couvrent d'autres fermetures."""
    obstacles = availability.reopen_obstacles(
        closure.teacher_id, closure.starts_at, closure.ends_at, closure_pk=closure.pk
    )
    others = obstacles.closures
    other = _period(others[0].starts_at, others[0].ends_at) if others else ""
    if obstacles.none:
        return "Tous ses créneaux seront de nouveau proposés aux familles."
    if obstacles.covered:
        if len(others) == 1:
            return (
                f"Une autre fermeture couvre aussi toute cette période ({other}){NBSP}: ses créneaux resteront fermés "
                "tant qu'elle n'est pas rouverte aussi."
            )
        return (
            f"D'autres fermetures couvrent aussi toute cette période{NBSP}: ses créneaux resteront fermés tant "
            "qu'elles ne sont pas rouvertes aussi."
        )
    kept = []
    if obstacles.bookings == 1:
        kept.append("le créneau du rendez-vous déjà pris (il est gardé)")
    elif obstacles.bookings:
        kept.append(f"les créneaux des {obstacles.bookings}{NBSP}rendez-vous déjà pris (ils sont gardés)")
    if obstacles.personal_blocks == 1:
        kept.append("les heures du créneau personnel qui bloque les réservations")
    elif obstacles.personal_blocks:
        kept.append(
            f"les heures des {obstacles.personal_blocks}{NBSP}créneaux personnels qui bloquent les réservations"
        )
    if len(others) == 1:
        kept.append(f"les heures que couvre aussi une autre fermeture ({other})")
    elif others:
        kept.append("les heures que couvrent aussi d'autres fermetures")
    return f"Ses créneaux seront de nouveau proposés aux familles, sauf {_join(kept)}."


def _reopen_actions(actions, closure, bounds, agenda_url, several=False):
    """« Rouvrir ce créneau » (le créneau EST la fermeture), « Rouvrir ce créneau seulement » (la fermeture est plus
    grande : le reste est gardé), « Rouvrir toute la période fermée » (avec la période : c'est elle qui sera rouverte,
    quelle que soit l'heure cliquée). Chaque aide dit si les créneaux seront vraiment proposés aux familles. `several` :
    plusieurs fermetures couvrent ce moment ; leurs liens portent alors leur période (aide écrite et nom lu)."""
    whole = _period(closure.starts_at, closure.ends_at)
    named = f"Fermeture{NBSP}: {whole}."
    suffix = f"(fermeture{NBSP}: {whole})"
    delete_url = _with_next("administration:availability_closure_delete", [closure.pk], agenda_url)
    start, end = _utc(closure.starts_at), _utc(closure.ends_at)
    if bounds is not None:
        part = max(_utc(bounds[0]), start), min(_utc(bounds[1]), end)
        if (start, end) == (_utc(bounds[0]), _utc(bounds[1])):
            hint = f"{named} {_capitalized(_slot_outcome(closure, start, end))}"
            actions.append(
                ActionLink(
                    "fermetures", "Rouvrir ce créneau", delete_url, hint, "refresh", sr_suffix=suffix if several else ""
                )
            )
            return
        if part[0] < part[1] and (start < part[0] or part[1] < end):
            reopen_url = _with_next(
                "administration:availability_closure_reopen",
                [closure.pk],
                agenda_url,
                debut=timeutils.to_local(part[0]).isoformat(),
                fin=timeutils.to_local(part[1]).isoformat(),
            )
            hint = (
                f"{_capitalized(_period(*part))}{NBSP}: {_slot_outcome(closure, *part)} Le reste de la fermeture est "
                "gardé."
            )
            if several:
                hint = f"{named} {hint}"
            actions.append(
                ActionLink(
                    "fermetures",
                    "Rouvrir ce créneau seulement",
                    reopen_url,
                    hint,
                    "refresh",
                    sr_suffix=suffix if several else "",
                )
            )
    hint = f"{named} {_period_outcome(closure)}"
    actions.append(
        ActionLink(
            "fermetures", "Rouvrir toute la période fermée", delete_url, hint, "refresh", sr_suffix=f"({whole})"
        )
    )


def _closure_actions(result, teacher, day, moment, found, agenda_url):
    """Fermer ce créneau ou la journée ; rouvrir ce créneau seulement, ou toute la période fermée."""
    actions = result.actions
    day_iso = day.isoformat()
    bounds = _slot_bounds(found, moment) if moment is not None else None
    offered = list(found.closures)
    if moment is not None and not offered and found.hours_closed:
        # Heure hors des fermetures, mais toutes les heures d'ouverture du jour sont fermées : rouvrir est la première
        # chose à faire, on le propose ici aussi.
        offered = list(found.day_closures)
    for closure in offered:
        target = bounds if closure in found.closures else None
        _reopen_actions(actions, closure, target, agenda_url, several=len(offered) > 1)
    whole_day_hint = "Absence, jour férié… Vous verrez les rendez-vous concernés avant de valider."
    if moment is not None and not found.closures and bounds is not None:
        if any(_contains(start, end, moment) for start, end in found.hours):
            start, end = _wall_clock(bounds[0]), _wall_clock(bounds[1])
            if start is not None and end is not None:
                # Un créneau qui finit à minuit (23:30 – 00:00) : la fermeture va jusqu'au lendemain à 00:00, c'est-à-
                # dire jusqu'à la fin de la journée (le formulaire de fermeture a une date de fin).
                url = _with_next(
                    "administration:availability_closure_add",
                    [teacher.pk],
                    agenda_url,
                    jour=start[0].isoformat(),
                    debut=start[1],
                    fin=end[1],
                    jour_fin=end[0].isoformat() if end[0] != start[0] else None,
                )
                hint = (
                    f"{_capitalized(_period(*bounds))}, ce jour-là seulement{NBSP}: il ne sera plus proposé aux "
                    "familles. Vous verrez les rendez-vous concernés avant de valider."
                )
                actions.append(ActionLink("fermetures", "Fermer ce créneau", url, hint, "block"))
            else:
                # Créneau pris dans le changement d'heure : le formulaire (jour + heures) ne sait pas le désigner.
                whole_day_hint = (
                    "Ce créneau tombe pendant le changement d'heure et ne peut pas être fermé seul. "
                    + whole_day_hint
                )
    if not found.whole_day_closed:
        url = _with_next(
            "administration:availability_closure_add", [teacher.pk], agenda_url, jour=day_iso, journee="1"
        )
        actions.append(ActionLink("fermetures", "Fermer ce jour-là", url, whole_day_hint, "block"))


def _opening_warning(moment, found):
    """Pourquoi des créneaux ponctuels ajoutés ici ne seraient pas proposés aux familles ("" : ils le seraient)."""
    if found.beyond_horizon:
        return (
            f"Ces créneaux ne seront proposés qu'à partir du {timeutils.format_day(found.open_from)}{NBSP}: les "
            f"réservations sont ouvertes jusqu'au {timeutils.format_day(found.horizon_day)}."
        )
    if moment is not None and found.closures:
        return (
            f"Une fermeture couvre cette heure{NBSP}: ces créneaux ne seront pas proposés tant qu'elle n'est pas "
            f"rouverte (rubrique «{NBSP}Fermer ou rouvrir{NBSP}», ci-dessus)."
        )
    if moment is None and found.whole_day_closed:
        return (
            f"La journée est fermée{NBSP}: ces créneaux ne seront pas proposés tant qu'elle n'est pas rouverte "
            f"(rubrique «{NBSP}Fermer ou rouvrir{NBSP}», ci-dessus)."
        )
    return ""


def _opening_actions(result, teacher, day, moment, found, agenda_url, now):
    """Modifier ou supprimer les créneaux ponctuels ou prioritaires de ce moment ; en ajouter."""
    actions = result.actions
    for opening in found.openings:
        kind = "ces créneaux prioritaires" if opening.priority else "ces créneaux ponctuels"
        period = _capitalized(_period(opening.starts_at, opening.ends_at))
        if _utc(opening.ends_at) > now:
            url = _with_next("administration:availability_open_edit", [opening.pk], agenda_url)
            actions.append(ActionLink("ouvertures", f"Modifier {kind}", url, f"{period}.", "edit"))
        url = _with_next("administration:availability_open_delete", [opening.pk], agenda_url)
        hint = f"{period}. Les rendez-vous déjà pris ne sont pas modifiés."
        actions.append(ActionLink("ouvertures", f"Supprimer {kind}", url, hint, "trash", danger=True))
    # Heure préremplie quand le formulaire sait la désigner (pas pendant le changement d'heure) ; sinon le libellé dit
    # « ce jour-là », sans annoncer une heure que le formulaire n'aurait pas.
    # Fin préremplie d'un créneau plus tard, à la durée des rendez-vous à cette heure-là.
    minutes = _minutes_at(found, moment, teacher)
    hours = _form_hours(moment, minutes, day)
    params = {"jour": day.isoformat(), **hours}
    if hours:
        # Durée préremplie avec celle des rendez-vous à cette heure-là (même valeur que la fin) : des créneaux posés
        # sur des horaires d'une heure ne partent pas avec la durée habituelle, refusée au premier envoi.
        params["duree"] = str(minutes)
    start_text = f" à partir de {_hm_text(moment)}" if hours else " ce jour-là"
    warning = _opening_warning(moment, found)
    url = _with_next("administration:availability_open_add", [teacher.pk], agenda_url, **params)
    hint = f"Ce jour-là seulement, en plus des horaires habituels{NBSP}: ils sont proposés à toutes les familles."
    if warning:
        hint = f"Ce jour-là seulement, en plus des horaires habituels. {warning}"
    actions.append(ActionLink("ouvertures", f"Ajouter des créneaux ponctuels{start_text}", url, hint))
    url = _with_next("administration:availability_open_add", [teacher.pk], agenda_url, prioritaire="1", **params)
    hint = (
        f"Par exemple pour les {priority.DEFAULT_REASON}{NBSP}: proposés en priorité, mais ouverts à tous les élèves. "
        f"Ils ont une autre couleur et la mention «{NBSP}Prioritaire{NBSP}»."
    )
    if warning:
        hint = f"{hint} {warning}"
    actions.append(ActionLink("ouvertures", f"Ajouter des créneaux prioritaires{start_text}", url, hint, "star"))


def _personal_action(result, teacher, day, moment, agenda_url, end=None):
    """Ajouter un créneau personnel à cette heure (une heure par défaut, ou jusqu'à `end`) ou ce jour-là."""
    minutes = PERSONAL_DEFAULT_MINUTES
    if moment is not None and end is not None and _utc(end) > _utc(moment):
        # Durée réelle (UTC) : _form_hours retrouve l'heure de fin affichée, même la nuit d'un changement d'heure.
        minutes = int((_utc(end) - _utc(moment)).total_seconds() // 60)
    hours = _form_hours(moment, minutes, day)
    params = {"prof": teacher.pk, "jour": day.isoformat(), **hours}
    label = f"Ajouter un créneau personnel à {_hm_text(moment)}" if hours else "Ajouter un créneau personnel ce jour-là"
    hint = (
        "Réunion, concert, simple note… Vu seulement des agents, jamais des familles. Il bloque les réservations, "
        "sauf si vous décochez la case."
    )
    url = _with_next("staff:personal_slot_add", [], agenda_url, **params)
    result.actions.append(ActionLink("personnel", label, url, hint, "lock"))


def weekly_link(teacher, day=None):
    """Horaires habituels du professeur sur la page Disponibilités ; avec `day`, ceux de son jour de la semaine
    (ancre « #horaires-mardi » de la page)."""
    url = f"{reverse('administration:availability')}?{urlencode({'prof': teacher.pk})}"
    if day is None:
        return f"{url}#horaires-habituels"
    return f"{url}#horaires-{timeutils.WEEKDAY_NAMES[day.weekday()].lower()}"


def _weekly_action(result, teacher, day):
    """« Modifier les horaires habituels du mardi » (le jour cliqué) : ses horaires habituels, sur la page
    Disponibilités. Proposé même pour un moment passé : ces horaires valent pour les semaines à venir."""
    name = timeutils.WEEKDAY_NAMES[day.weekday()].lower()
    result.actions.append(
        ActionLink(
            "horaires",
            f"Modifier les horaires habituels du {name}",
            weekly_link(teacher, day),
            f"Les créneaux qui reviennent chaque {name}, et la durée de leurs rendez-vous, sur la page Disponibilités.",
            "clock",
        )
    )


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
    managed = [teacher for teacher in visible_teachers(request) if teacher.pk in snapshot.organizes]
    wanted = request.GET.get("prof") or ""
    # Journal : le professeur demandé (son numéro), pour savoir quel agenda l'agent a voulu modifier. Chiffres
    # ordinaires seulement : « ² ».isdigit() est vrai, mais int(« ² ») échouerait (erreur 500 avant tout contrôle).
    asked = {"teacher": int(wanted)} if re.fullmatch(r"[0-9]{1,9}", wanted) else {}
    if not managed:
        security.log_event("staff_action_refused", request, user=user, action="agenda_actions", **asked)
        return message_page(
            request,
            403,
            "Lecture seule",
            "Votre compte permet de consulter l'agenda, pas de le modifier.",
        )
    if wanted and wanted not in {str(teacher.pk) for teacher in managed}:
        security.log_event("staff_action_refused", request, user=user, action="agenda_actions", **asked)
    now = timeutils.now()
    data = request.GET.copy()
    if not data.get("jour") and not data.get("creneau"):
        data["jour"] = timeutils.local_today(now).isoformat()
    form = AgendaActionsForm(data, teachers=managed)
    form.is_valid()
    cleaned = form.cleaned_data
    teacher = default_teacher(user, managed, wanted) if "prof" not in form.errors else None
    if teacher is None and not wanted and request.GET.get("choisir") == "1" and "prof" not in form.errors:
        # « Voir les actions » envoyé sans choisir de professeur (agent qui gère plusieurs agendas) : on le dit. À
        # l'ouverture depuis la vue « Tous les professeurs » (sans « choisir »), le choix est simplement demandé.
        form.add_error("prof", "Choisissez un professeur.")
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
        content = build_moment_actions(
            snapshot, teacher, day, moment, next_url, now, clock_message=clock_message, exact=exact is not None
        )
    error_list = form.error_list()
    if len(managed) <= 1:
        # Un seul agenda géré : la liste des professeurs n'est pas affichée ; son erreur s'écrit en texte simple (un
        # lien du résumé vers un champ absent ne mènerait nulle part).
        prof_id = form["prof"].id_for_label
        error_list = [("", "", message) if field_id == prof_id else (field_id, label, message)
                      for field_id, label, message in error_list]
    choice_intro = ""
    if content is None and len(managed) == 1:
        # Un seul agenda géré : pas de choix d'agenda, « Voir les actions » ouvre celui-là ; la page le dit.
        only = managed[0]
        where = "votre agenda" if user.teacher_id == only.pk else f"l'agenda {de(only.display_name)}"
        choice_intro = f"Vous pouvez voir les actions sur {where}{NBSP}:"
    context = {
        "nav_section": "agenda",
        "form": form,
        "error_list": error_list,
        "choice_intro": choice_intro,
        "teacher": teacher,
        "teachers": managed,
        "content": content,
        "next_url": next_url,
        "back_url": next_url or reverse("staff:agenda"),
        "agenda_name": f"Agenda {de(teacher.display_name)}" if teacher is not None else "Agenda",
    }
    fragment = request.GET.get("fragment") == "1"
    return render(request, "staff/agenda_actions_fragment.html" if fragment else "staff/agenda_actions.html", context)
