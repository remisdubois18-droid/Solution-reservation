"""Choix d'un créneau libre : semaine navigable, jours avec leur nombre de créneaux, liste du jour.

Utilisé par le déplacement d'un rendez-vous et par la saisie d'un rendez-vous par un agent.
Les créneaux viennent de core.services.availability (une seule source de vérité) ;
le service de réservation les revérifie de toute façon au moment d'enregistrer.
"""

import datetime as dt
from dataclasses import dataclass

from core import timeutils
from core.services import availability, priority
from staff.agenda import week_label

NBSP = "\u00a0"

# Un agent peut déplacer un rendez-vous plus loin que l'horizon des familles, mais pas à l'infini.
MAX_DAYS_AHEAD = 730
# Recherche du premier jour avec des créneaux libres quand aucun jour n'est demandé (4 semaines).
LOOKAHEAD_DAYS = 28


@dataclass
class PickerDay:
    date: dt.date
    short_name: str  # « Lun »
    count: int  # créneaux LIBRES (chiffre visible)
    text: str  # phrase lue par les lecteurs d'écran
    selected: bool
    today: bool
    enabled: bool
    query: str  # paramètres d'adresse pour afficher ce jour
    # Créneaux prioritaires « Déjà réservé » (réponse « Non », encore remplaçables) : comptés à part du chiffre visible.
    replaceable: int = 0
    # Créneaux bloqués par un créneau personnel (proposés aux agents seulement, avec confirmation) : à part aussi.
    personal: int = 0


@dataclass(frozen=True)
class SlotEntry:
    """Un créneau de la liste, avec la phrase qui dit à l'agent ce que la réponse implique sur CE créneau."""

    slot: object
    note: str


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
    now: object = None  # instant du calcul (dates limites de remplacement)

    @property
    def priority_slot(self):
        """Premier créneau prioritaire du jour choisi (sa question est posée dans le formulaire), ou None."""
        return next((slot for slot in self.slots if slot.priority), None)

    @property
    def free_priority_slot(self):
        """Premier créneau prioritaire LIBRE du jour choisi (pas déjà réservé), ou None (légende « Prioritaire »).

        Un créneau prioritaire bloqué par un créneau personnel compte aussi : il est proposé à l'agent (avec
        confirmation), porte les deux mentions « Personnel » et « Prioritaire », et la question posée plus bas le
        concerne. Sans lui, la question s'affichait sans aucun créneau marqué « Prioritaire » ni légende.
        """
        return next((slot for slot in self.slots if slot.priority and not slot.is_replaceable), None)

    @property
    def replaceable_slot(self):
        """Premier créneau « Déjà réservé » du jour choisi, ou None (sa phrase n'est écrite que s'il y en a un)."""
        return next((slot for slot in self.slots if slot.is_replaceable), None)

    @property
    def has_replaceable(self):
        """Vrai si un jour de la semaine affichée a un créneau « Déjà réservé » (légende sous la semaine)."""
        return any(day.replaceable for day in self.days)

    @property
    def personal_slot(self):
        """Premier créneau du jour choisi bloqué par un créneau personnel, ou None (case de confirmation)."""
        return next((slot for slot in self.slots if slot.personal), None)

    @property
    def has_personal(self):
        """Vrai si un jour de la semaine affichée a un créneau bloqué par un créneau personnel (légende)."""
        return any(day.personal for day in self.days)

    @property
    def durations_label(self):
        """« 30 minutes », ou « 15 minutes ou 1 heure » : durée des créneaux du jour choisi (version 0.7.0-rc2)."""
        return availability.durations_text(slot.duration for slot in self.slots)

    @property
    def mixed_durations(self):
        """Vrai si la durée des créneaux du jour choisi change selon l'heure : chaque créneau écrit alors la sienne."""
        return len({slot.duration for slot in self.slots}) > 1

    @property
    def entries(self):
        """Créneaux du jour avec leur phrase (staff/_slot_radios.html : attribut lu par staff/staff.js)."""
        return [SlotEntry(slot, slot_note(slot, self.now)) for slot in self.slots]

    def answer_note(self, chosen_iso=""):
        """Phrase sous la question d'un créneau prioritaire, avec la date limite exacte.

        Créneau déjà choisi (arrivée depuis l'agenda, formulaire réaffiché) : sa phrase, date limite comprise. Sinon,
        la règle des créneaux prioritaires libres du jour, avec la date limite du premier en exemple (« jusqu'à
        48 heures avant son début (pour 10:00, jusqu'au lundi 9 novembre 2026 à 10:00) ») : une liste
        de toutes les dates serait trop longue pour une journée de seize créneaux. Le script de la page
        (staff/staff.js) la remplace par la phrase du créneau coché.
        """
        now = self.now or timeutils.now()
        chosen = next((slot for slot in self.slots if slot.iso == chosen_iso), None) if chosen_iso else None
        if chosen is not None:
            return slot_note(chosen, now)
        if self.free_priority_slot is None and self.replaceable_slot is not None:
            # Seuls des créneaux « Déjà réservé » ce jour-là : la règle qui vaut est la leur (« Oui » exigé).
            return slot_note(self.replaceable_slot, now)
        examples = {}  # délai en heures -> premier créneau dont la date limite est encore à venir
        for slot in self.slots:
            if slot.priority and not slot.is_replaceable and slot.replace_hours is not None:
                deadline = priority.replace_deadline(slot.starts_at, slot.replace_hours)
                if now < deadline and slot.replace_hours not in examples:
                    examples[slot.replace_hours] = (slot, deadline)
        if not examples:
            return no_replacement_note()
        rules = " ; ".join(
            f"jusqu'à {priority.hours_text(hours)} avant son début (pour {slot.start_label}, jusqu'au "
            f"{priority.deadline_text(deadline)})"
            for hours, (slot, deadline) in examples.items()
        )
        first = next(iter(examples.values()))[0]
        return (
            f"Avec la réponse «{NBSP}Non{NBSP}», {priority.someone(first.priority_reason)} pourra prendre la place "
            f"du rendez-vous {rules}. La famille le lira dans son e-mail et serait prévenue par e-mail si cela "
            "arrivait."
        )


def no_replacement_note():
    return (
        f"Avec la réponse «{NBSP}Non{NBSP}», ce rendez-vous ne pourra pas être remplacé (pas de remplacement prévu "
        "pour ce créneau, ou date limite passée)."
    )


def slot_note(slot, now):
    """Ce que la réponse implique sur ce créneau, pour l'agent (même règle que les familles, avec la date)."""
    if slot.is_replaceable:
        return (
            f"Créneau déjà réservé avec la réponse «{NBSP}Non{NBSP}»{NBSP}: il ne peut être pris qu'avec "
            f"«{NBSP}Oui{NBSP}». L'autre famille est alors prévenue par e-mail et peut choisir un autre créneau."
        )
    if slot.priority:
        return priority.staff_no_answer_warning(slot, now or timeutils.now()) or no_replacement_note()
    return "Créneau ordinaire\u00a0: la réponse n'est pas demandée."


def count_label(count):
    if count == 0:
        return "aucun créneau libre"
    return "1 créneau libre" if count == 1 else f"{count} créneaux libres"


def personal_label(count):
    """« 1 créneau bloqué par un créneau personnel » (compté à part des créneaux libres)."""
    noun = "1 créneau bloqué" if count == 1 else f"{count} créneaux bloqués"
    return f"{noun} par un créneau personnel"


def replaceable_label(count):
    """« 1 créneau prioritaire déjà réservé avec la réponse « Non » » (compté à part des créneaux libres)."""
    noun = "1 créneau prioritaire déjà réservé" if count == 1 else f"{count} créneaux prioritaires déjà réservés"
    return f"{noun} avec la réponse «{NBSP}Non{NBSP}»"


def build_slot_picker(
    teacher,
    *,
    chosen_day,
    default_day,
    duration=None,
    now,
    settings,
    query_for,
    enforce_horizon,
    exclude_booking_id=None,
    hide_start=None,
    include_replaceable=False,
    include_personal=False,
):
    """Prépare la semaine et la liste des créneaux libres d'un professeur.

    - chosen_day : le jour demandé par l'agent (ou None) ;
    - default_day : le jour affiché quand rien n'est demandé ;
    - duration : durée imposée (None : chaque créneau avec la durée de sa grille, comme pour les familles) ;
    - query_for(jour) : paramètres d'adresse (sans « ? ») qui affichent ce jour ;
    - hide_start : un créneau à ne pas proposer (celui du rendez-vous qu'on déplace) ;
    - include_replaceable : proposer aussi les créneaux prioritaires réservés avec « Non » et encore remplaçables
      (un agent peut y placer un élève prioritaire, core/services/priority.py) ;
    - include_personal : proposer aussi les créneaux bloqués par un créneau personnel, marqués (l'agent confirme son
      choix, core.services.booking.PersonalSlotConflict).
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
        include_personal=include_personal,
    )
    if hide_start is not None:
        by_day = {day: [s for s in slots if s.starts_at != hide_start] for day, slots in by_day.items()}

    selected_day = start_day
    if chosen_day is None:
        # Premier jour qui a un créneau vraiment libre (un créneau bloqué par un créneau personnel ne compte pas).
        selected_day = next(
            (
                day
                for day in sorted(by_day)
                if day >= start_day and any(not slot.personal for slot in by_day[day])
            ),
            start_day,
        )
        monday = timeutils.monday_of(selected_day)
    week = [monday + dt.timedelta(days=offset) for offset in range(7)]

    days = []
    for day in week:
        enabled = today <= day <= last_day
        day_slots = by_day.get(day, [])
        personal = sum(1 for slot in day_slots if slot.personal)
        replaceable = sum(1 for slot in day_slots if slot.is_replaceable and not slot.personal)
        count = len(day_slots) - replaceable - personal
        text = f"{timeutils.format_day(day)}, {count_label(count)}"
        if replaceable:
            text += f", et {replaceable_label(replaceable)}"
        if personal:
            text += f", et {personal_label(personal)}"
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
                replaceable=replaceable,
                personal=personal,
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
        now=now,
    )
