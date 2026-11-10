"""Créneaux prioritaires dans l'agenda des agents (core/services/priority.py).

- Les créneaux prioritaires encore LIBRES de la semaine sont montrés dans la grille et la liste (FreeSlotRow), avec
  une présentation propre (couleur, bordure en tirets, mention « Prioritaire · libre ») : un agent qui gère le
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
from core.models import Booking
from core.services import availability, categories, priority
from staff.agenda import safe_color
from staff.categories import look_url
from staff.display import FreeSlotRow, look_values, opening_look
from staff.links import item_copy_url, item_move_url

NBSP = " "


@dataclass(frozen=True)
class OpeningItem:
    """Une ouverture prioritaire de la semaine, telle que la liste de l'agenda la présente."""

    teacher_name: str
    period: str  # « Jeudi 12 novembre, de 14:00 à 17:00 »
    # Même période, à placer dans une phrase après « l'ouverture prioritaire » (texte des lecteurs d'écran) :
    # « du jeudi 12 novembre, de 14:00 à 17:00 », « du jeudi 12 novembre à 14:00 au vendredi 13 novembre à 10:00 ».
    period_phrase: str
    offered_to: str  # « Proposée en priorité aux élèves qui préparent un examen. »
    rule: str  # règle de remplacement en français
    edit_url: str = ""  # vides si l'agent ne gère pas ce professeur
    delete_url: str = ""
    # Catégorie (vide : catégorie de base) et page « Catégorie, couleur et rappel » (agent qui gère cet agenda).
    category_name: str = ""
    look_url: str = ""
    # « Déplacer » et « Dupliquer » (agent qui gère cet agenda) ; ouverture répétée chaque semaine.
    move_url: str = ""
    copy_url: str = ""
    in_series: bool = False


def _period_words(starts_at, ends_at):
    """(premier jour, suite) d'une période, écrite jour par jour (heure de Paris) :
    ("jeudi 12 novembre", ", de 14:00 à 17:00"), (…, " (journée entière)"), (…, ", de 09:30 à la fin de la journée"),
    (…, ", du début de la journée à 09:00"), ("lundi 9 novembre", " au vendredi 13 novembre (journées entières)"),
    ("jeudi 12 novembre", " à 09:30 jusqu'à la fin du vendredi 13 novembre"), (…, " à 14:00 au vendredi 13 novembre
    à 10:00"). Minuit n'est jamais écrit « 00:00 » : une fermeture coupée en morceaux (« Rouvrir ce créneau
    seulement ») se lit sans calcul."""
    start, end = timeutils.to_local(starts_at), timeutils.to_local(ends_at)
    midnight = dt.time(0, 0)
    from_start, to_end = start.time() == midnight, end.time() == midnight
    last_day = end.date() - dt.timedelta(days=1) if to_end and end.date() > start.date() else end.date()
    day = timeutils.format_day(start.date(), with_year=False)
    if last_day == start.date():
        if from_start and to_end:
            return day, " (journée entière)"
        if from_start:
            return day, f", du début de la journée à {end:%H:%M}"
        if to_end:
            return day, f", de {start:%H:%M} à la fin de la journée"
        return day, f", de {start:%H:%M} à {end:%H:%M}"
    last = timeutils.format_day(last_day, with_year=False)
    if from_start and to_end:
        return day, f" au {last} (journées entières)"
    if to_end:
        return day, f" à {start:%H:%M} jusqu'à la fin du {last}"
    if from_start:
        return day, f" au {last} à {end:%H:%M}"
    return day, f" à {start:%H:%M} au {last} à {end:%H:%M}"


def period_text(starts_at, ends_at):
    """« Jeudi 12 novembre, de 14:00 à 17:00 » (en tête de ligne : majuscule) ; « Du lundi 9 novembre au vendredi
    13 novembre (journées entières) » sur plusieurs jours. Voir _period_words."""
    day, rest = _period_words(starts_at, ends_at)
    if rest.startswith(" au ") or rest.startswith(" à "):
        return f"Du {day}{rest}"
    return f"{day[:1].upper()}{day[1:]}{rest}"


def period_phrase(starts_at, ends_at):
    """« du jeudi 12 novembre, de 14:00 à 17:00 » : la période au milieu d'une phrase, sans majuscule."""
    day, rest = _period_words(starts_at, ends_at)
    return f"du {day}{rest}"


def rule_text(opening):
    if opening.replace_hours is None:
        return f"Pas de remplacement d'un élève qui a répondu «{NBSP}Non{NBSP}»."
    return (
        f"Un élève prioritaire peut prendre la place d'un élève qui a répondu «{NBSP}Non{NBSP}» jusqu'à "
        f"{priority.hours_text(opening.replace_hours)} avant le rendez-vous."
    )


def week_priority(snapshot, teachers, teacher_id, monday, now, agenda_url, with_free=True, exceptions=None):
    """(créneaux prioritaires libres de la semaine, ouvertures prioritaires de la semaine) pour l'agenda.

    `teachers` : professeurs visibles par l'agent ; `teacher_id` : professeur choisi (None : tous).
    `with_free=False` : ouvertures seulement (l'agenda d'un seul professeur dessine déjà TOUS ses créneaux libres,
    staff/agenda_edit.py). `exceptions` : ouvertures et fermetures de la semaine déjà lues (staff.agenda_edit.
    week_exceptions, une requête pour toute la page) ; None : les ouvertures prioritaires sont lues ici.
    """
    start, _ = timeutils.day_bounds(monday)
    _, end = timeutils.day_bounds(monday + dt.timedelta(days=6))
    shown = {teacher.pk: teacher for teacher in teachers if teacher_id in (None, teacher.pk)}
    if exceptions is None:
        openings = priority.openings_between(shown, start, end)
    else:
        openings = [
            item for item in exceptions if item.kind == "open" and item.priority and item.teacher_id in shown
        ]
    if not openings:
        return [], []
    items = []
    for opening in openings:
        managed = opening.teacher_id in snapshot.managed
        items.append(
            OpeningItem(
                teacher_name=shown[opening.teacher_id].display_name,
                period=period_text(opening.starts_at, opening.ends_at),
                period_phrase=period_phrase(opening.starts_at, opening.ends_at),
                offered_to=f"Proposée en priorité aux {priority.reason_text(opening.priority_reason)}.",
                rule=rule_text(opening),
                edit_url=_with_next("administration:availability_open_edit", opening.pk, agenda_url) if managed else "",
                delete_url=_with_next("administration:availability_open_delete", opening.pk, agenda_url)
                if managed
                else "",
                category_name=look_values(opening)["category_name"],
                look_url=look_url(categories.OPENING, opening.pk, agenda_url) if managed else "",
                move_url=item_move_url(categories.OPENING, opening.pk, agenda_url)
                if managed and opening.ends_at > timeutils.now()
                else "",
                copy_url=item_copy_url(categories.OPENING, opening.pk, agenda_url) if managed else "",
                in_series=opening.series is not None,
            )
        )
    free = []
    if not with_free:
        return free, items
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
                        actions_url=moment_url(teacher.pk, day, slot, agenda_url) if can_create else "",
                        **opening_look(openings, teacher.pk, slot.starts_at),
                    )
                )
    return free, items


def _with_next(name, pk, agenda_url):
    return f"{reverse(name, args=[pk])}?{urlencode({'next': agenda_url})}"


def moment_url(teacher_id, day, slot, agenda_url):
    """Fenêtre « Que voulez-vous faire ? » sur ce créneau (staff/agenda_edit.py, adresse staff:agenda_actions)."""
    query = {"prof": teacher_id, "jour": day.isoformat(), "creneau": slot.iso, "next": agenda_url}
    return f"{reverse('staff:agenda_actions')}?{urlencode(query)}"


def create_url(teacher_id, day, slot, agenda_url, answer=""):
    """Saisie d'un rendez-vous sur ce créneau (professeur, jour et créneau déjà choisis)."""
    query = {"prof": teacher_id, "jour": day.isoformat(), "creneau": slot.iso, "next": agenda_url}
    if answer:
        query["reponse"] = answer
    return f"{reverse('staff:booking_create')}?{urlencode(query)}"


def add_opening_url(snapshot, teachers, teacher_id, monday, today, agenda_url):
    """« Ajouter une ouverture prioritaire » depuis l'agenda : pour le professeur choisi (ou le seul géré).

    Vue « Tous les professeurs » d'un agent qui en gère plusieurs : le bouton mène d'abord au choix du professeur
    (administration:availability_open_add_choose). Professeur choisi que l'agent ne gère pas : pas de bouton.
    """
    managed = [teacher for teacher in teachers if teacher.pk in snapshot.managed]
    target = next((teacher for teacher in managed if teacher.pk == teacher_id), None)
    if target is None and teacher_id is None and len(managed) == 1:
        target = managed[0]
    day = max(monday, today)
    query = {"prioritaire": "1", "jour": day.isoformat(), "next": agenda_url}
    if target is None:
        if teacher_id is None and managed:
            return f"{reverse('administration:availability_open_add_choose')}?{urlencode(query)}"
        return ""
    return f"{reverse('administration:availability_open_add', args=[target.pk])}?{urlencode(query)}"


def edit_answer_note(booking, now):
    """Phrase sous la réponse, dans « Modifier » : ce que « Non » et « Oui » impliquent pour CE rendez-vous.

    Avec la date limite exacte, et ce que reçoit la famille si l'agent passe la réponse à « Non » (e-mail envoyé par
    core.services.booking.warn_answer_no pour un rendez-vous confirmé ; pour une réservation en attente, l'e-mail de
    confirmation le dira quand la famille confirmera).
    """
    deadline = priority.deadline_if_no(booking, now)
    someone = priority.someone(booking.priority_reason)
    never = f"Avec «{NBSP}Oui{NBSP}», il n'est jamais remplacé."
    if deadline is None:
        return (
            f"Quelle que soit la réponse, ce rendez-vous ne peut plus être remplacé par {someone} (pas de "
            "remplacement prévu pour ce créneau, ou date limite passée)."
        )
    rule = f"Avec «{NBSP}Non{NBSP}», {someone} peut prendre la place de ce rendez-vous jusqu'au " + (
        f"{priority.deadline_text(deadline)}."
    )
    if booking.priority_answer == priority.NO:
        return f"{rule} {never}"
    if booking.status == Booking.Status.CONFIRMED:
        told = f"Si vous passez la réponse à «{NBSP}Non{NBSP}», la famille en est prévenue par e-mail, avec cette date."
    else:
        told = (
            f"Si vous passez la réponse à «{NBSP}Non{NBSP}», la famille le lira dans l'e-mail envoyé quand elle "
            "confirmera sa réservation, et sur la page de son lien personnel."
        )
    return f"{rule} {told} {never}"
