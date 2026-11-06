"""Choix d'un créneau libre : semaine navigable, jours avec leur nombre de créneaux, liste du jour.

Utilisé par le déplacement d'un rendez-vous et par la saisie d'un rendez-vous par un agent.
Les créneaux viennent de core.services.availability (une seule source de vérité) ;
le service de réservation les revérifie de toute façon au moment d'enregistrer.
"""

import datetime as dt
from dataclasses import dataclass

from core import timeutils
from core.services import availability
from staff.agenda import week_label

# Un agent peut déplacer un rendez-vous plus loin que l'horizon des familles, mais pas à l'infini.
MAX_DAYS_AHEAD = 730
# Recherche du premier jour avec des créneaux libres quand aucun jour n'est demandé (4 semaines).
LOOKAHEAD_DAYS = 28


@dataclass
class PickerDay:
    date: dt.date
    short_name: str  # « Lun »
    count: int
    text: str  # phrase lue par les lecteurs d'écran
    selected: bool
    today: bool
    enabled: bool
    query: str  # paramètres d'adresse pour afficher ce jour


@dataclass
class SlotPicker:
    title: str
    days: list
    selected_day: dt.date
    slots: list
    first_day: dt.date
    last_day: dt.date
    previous_query: str = ""
    next_query: str = ""

    @property
    def priority_slot(self):
        """Premier créneau prioritaire du jour choisi (sa question est posée dans le formulaire), ou None."""
        return next((slot for slot in self.slots if slot.priority), None)


def count_label(count):
    if count == 0:
        return "aucun créneau libre"
    return "1 créneau libre" if count == 1 else f"{count} créneaux libres"


def build_slot_picker(
    teacher,
    *,
    chosen_day,
    default_day,
    duration,
    now,
    settings,
    query_for,
    enforce_horizon,
    exclude_booking_id=None,
    hide_start=None,
    include_replaceable=False,
):
    """Prépare la semaine et la liste des créneaux libres d'un professeur.

    - chosen_day : le jour demandé par l'agent (ou None) ;
    - default_day : le jour affiché quand rien n'est demandé ;
    - query_for(jour) : paramètres d'adresse (sans « ? ») qui affichent ce jour ;
    - hide_start : un créneau à ne pas proposer (celui du rendez-vous qu'on déplace) ;
    - include_replaceable : proposer aussi les créneaux prioritaires réservés avec « Non » et encore remplaçables
      (un agent peut y placer un élève prioritaire, core/services/priority.py).
    """
    today = timeutils.local_today(now)
    last_day = today + dt.timedelta(days=MAX_DAYS_AHEAD)
    start_day = min(max(chosen_day or default_day, today), last_day)
    monday = timeutils.monday_of(start_day)
    # Sans jour demandé, on cherche le premier jour qui a des créneaux dans les semaines suivantes :
    # l'agent n'a pas à feuilleter des semaines vides une à une.
    last_loaded = monday + dt.timedelta(days=6 + (0 if chosen_day else LOOKAHEAD_DAYS))
    by_day = availability.free_slots_by_day(
        teacher,
        monday,
        last_loaded,
        duration=duration,
        now=now,
        exclude_booking_id=exclude_booking_id,
        enforce_horizon=enforce_horizon,
        settings=settings,
        include_replaceable=include_replaceable,
    )
    if hide_start is not None:
        by_day = {day: [s for s in slots if s.starts_at != hide_start] for day, slots in by_day.items()}

    selected_day = start_day
    if chosen_day is None:
        selected_day = next((day for day in sorted(by_day) if day >= start_day and by_day[day]), start_day)
        monday = timeutils.monday_of(selected_day)
    week = [monday + dt.timedelta(days=offset) for offset in range(7)]

    days = []
    for day in week:
        enabled = today <= day <= last_day
        count = len(by_day.get(day, []))
        text = f"{timeutils.format_day(day)}, {count_label(count)}"
        if day == today:
            text += " (aujourd'hui)"
        days.append(
            PickerDay(
                date=day,
                short_name=timeutils.WEEKDAY_NAMES[day.weekday()][:3],
                count=count,
                text=text,
                selected=day == selected_day,
                today=day == today,
                enabled=enabled,
                query=query_for(day) if enabled else "",
            )
        )

    previous_monday = monday - dt.timedelta(days=7)
    next_monday = monday + dt.timedelta(days=7)
    has_previous = previous_monday + dt.timedelta(days=6) >= today
    return SlotPicker(
        title=week_label(monday),
        days=days,
        selected_day=selected_day,
        slots=by_day.get(selected_day, []) if today <= selected_day <= last_day else [],
        first_day=today,
        last_day=last_day,
        previous_query=query_for(max(previous_monday, today)) if has_previous else "",
        next_query=query_for(next_monday) if next_monday <= last_day else "",
    )
