"""Créneaux prioritaires dans l'agenda des agents (core/services/priority.py).

- Les créneaux prioritaires encore LIBRES de la semaine sont montrés dans la grille et la liste (FreeSlotRow), avec
  une présentation propre (couleur, bordure en tirets, mention « Créneau prioritaire libre ») : un agent qui gère le
  professeur y saisit un rendez-vous en un clic.
- Les ouvertures prioritaires de la semaine sont listées au-dessus de la grille, avec leur règle de remplacement et,
  pour l'agent qui gère le professeur, « Modifier » et « Supprimer » (pages de la rubrique Disponibilités, retour à
  l'agenda). « Ajouter une ouverture prioritaire » mène au même formulaire.
Rien n'est modifié ici : ce module prépare l'affichage. Les droits sont ceux de core.permissions (PermissionSnapshot).
"""

import datetime as dt
from dataclasses import dataclass
from urllib.parse import urlencode

from django.urls import reverse

from core import timeutils
from core.services import availability, priority
from staff.agenda import safe_color
from staff.display import FreeSlotRow

NBSP = " "


@dataclass(frozen=True)
class OpeningItem:
    """Une ouverture prioritaire de la semaine, telle que la liste de l'agenda la présente."""

    teacher_name: str
    period: str  # « Jeudi 12 novembre, de 14:00 à 17:00 »
    offered_to: str  # « Proposée en priorité aux élèves qui préparent un examen. »
    rule: str  # règle de remplacement en français
    edit_url: str = ""  # vides si l'agent ne gère pas ce professeur
    delete_url: str = ""


def period_text(starts_at, ends_at):
    start, end = timeutils.to_local(starts_at), timeutils.to_local(ends_at)
    day = timeutils.format_day(start.date(), with_year=False)
    if start.date() == end.date():
        return f"{day[:1].upper()}{day[1:]}, de {start:%H:%M} à {end:%H:%M}"
    last = timeutils.format_day(end.date(), with_year=False)
    return f"Du {day} à {start:%H:%M} au {last} à {end:%H:%M}"


def rule_text(opening):
    if opening.replace_hours is None:
        return f"Pas de remplacement d'un élève qui a répondu «{NBSP}Non{NBSP}»."
    return (
        f"Un élève prioritaire peut prendre la place d'un élève qui a répondu «{NBSP}Non{NBSP}» jusqu'à "
        f"{priority.hours_text(opening.replace_hours)} avant le rendez-vous."
    )


def week_priority(snapshot, teachers, teacher_id, monday, now, agenda_url):
    """(créneaux prioritaires libres de la semaine, ouvertures prioritaires de la semaine) pour l'agenda.

    `teachers` : professeurs visibles par l'agent ; `teacher_id` : professeur choisi (None : tous).
    """
    start, _ = timeutils.day_bounds(monday)
    _, end = timeutils.day_bounds(monday + dt.timedelta(days=6))
    shown = {teacher.pk: teacher for teacher in teachers if teacher_id in (None, teacher.pk)}
    openings = priority.openings_between(shown, start, end)
    if not openings:
        return [], []
    items = []
    for opening in openings:
        managed = opening.teacher_id in snapshot.managed
        items.append(
            OpeningItem(
                teacher_name=shown[opening.teacher_id].display_name,
                period=period_text(opening.starts_at, opening.ends_at),
                offered_to=f"Proposée en priorité aux {priority.reason_text(opening.priority_reason)}.",
                rule=rule_text(opening),
                edit_url=_with_next("administration:availability_open_edit", opening.pk, agenda_url) if managed else "",
                delete_url=_with_next("administration:availability_open_delete", opening.pk, agenda_url)
                if managed
                else "",
            )
        )
    free = []
    for teacher_pk in sorted({opening.teacher_id for opening in openings}):
        teacher = shown[teacher_pk]
        if not teacher.active:
            continue  # professeur qui ne propose plus de rendez-vous en ligne : aucun créneau libre à montrer
        can_create = teacher_pk in snapshot.managed
        by_day = availability.free_slots_by_day(teacher, monday, monday + dt.timedelta(days=6), now=now)
        for day, slots in sorted(by_day.items()):
            for slot in slots:
                if not slot.priority:
                    continue
                free.append(
                    FreeSlotRow(
                        teacher_id=teacher.pk,
                        teacher_name=teacher.display_name,
                        teacher_color=safe_color(teacher.color),
                        starts_at=slot.starts_at,
                        ends_at=slot.ends_at,
                        reason=slot.priority_reason,
                        create_url=create_url(teacher.pk, day, slot, agenda_url) if can_create else "",
                    )
                )
    return free, items


def _with_next(name, pk, agenda_url):
    return f"{reverse(name, args=[pk])}?{urlencode({'next': agenda_url})}"


def create_url(teacher_id, day, slot, agenda_url, answer=""):
    """Saisie d'un rendez-vous sur ce créneau (professeur, jour et créneau déjà choisis)."""
    query = {"prof": teacher_id, "jour": day.isoformat(), "creneau": slot.iso, "next": agenda_url}
    if answer:
        query["reponse"] = answer
    return f"{reverse('staff:booking_create')}?{urlencode(query)}"


def add_opening_url(snapshot, teachers, teacher_id, monday, today, agenda_url):
    """« Ajouter une ouverture prioritaire » depuis l'agenda : pour le professeur choisi (ou le seul géré)."""
    managed = [teacher for teacher in teachers if teacher.pk in snapshot.managed]
    target = next((teacher for teacher in managed if teacher.pk == teacher_id), None)
    if target is None and teacher_id is None and len(managed) == 1:
        target = managed[0]
    if target is None:
        return ""
    day = max(monday, today)
    query = {"prioritaire": "1", "jour": day.isoformat(), "next": agenda_url}
    return f"{reverse('administration:availability_open_add', args=[target.pk])}?{urlencode(query)}"
