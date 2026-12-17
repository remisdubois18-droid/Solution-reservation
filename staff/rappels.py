"""Rappels de l'agent « comme Outlook » (version 0.6.2) : données de la cloche et de la fenêtre de rappel, page
« Mes rappels » et suite donnée à un rappel (ouvrir, rappeler plus tard, ignorer).

Demande du propriétaire : les rappels doivent sauter aux yeux, sur toutes les pages de l'espace agents (jamais sur
celles des familles). Règles (core/services/categories.py) :

- une cloche dans l'en-tête (balise `reminders_bell` de core/templatetags/resco.py) porte une pastille du nombre de
  rappels à traiter ; sans script, c'est un lien vers la page « Mes rappels » (`my_reminders`), qui permet tout ;
- avec le script (core/static/resco/js/rappels.js), la cloche ouvre la liste des rappels du jour et une fenêtre
  s'ouvre seule en bas à droite à l'heure du rappel, sans prendre le focus ;
- « Ouvrir » et « Ignorer » marquent le rappel traité, « Rappeler dans » le reporte de 5 min, 15 min ou 1 h : gardé
  côté serveur POUR LE COMPTE (core.models.AgendaReminderState), donc sur tous les postes de cet agent et seulement
  pour lui ;
- un agent n'agit que sur SES rappels, dans les agendas qu'il voit encore (droits relus à chaque appel) : une clé
  inconnue répond 404 en JSON, ou ramène à la page avec un message.

La liste JSON (`agenda_reminders`) est lue toutes les minutes par le script, avec l'en-tête « X-Resco-Automatique » :
elle ne prolonge pas la session (core.middleware.is_background_request). Les actions, elles, viennent d'un clic.
"""

from urllib.parse import urlencode

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

from core import permissions, timeutils
from core.models import AgendaDisplay
from core.services import categories
from staff.common import next_url_of, too_many_actions

ACTIONS = {"ouvrir": "open", "ignorer": "dismiss", "reporter": "snooze"}
GONE_MESSAGE = "Ce rappel n'est plus dans votre liste."
DISMISSED_MESSAGE = "Rappel ignoré."
SHORTCUT = "Alt + Maj + R"


def detail_url(due):
    """Page qu'ouvre « Ouvrir » : le détail d'un rendez-vous ou d'un créneau personnel, la semaine de l'agenda pour
    une ouverture ou une fermeture."""
    if due.kind == categories.BOOKING:
        return reverse("staff:booking_detail", args=[due.item_id])
    if due.kind == categories.PERSONAL:
        return reverse("staff:personal_slot_detail", args=[due.item_id])
    monday = timeutils.monday_of(timeutils.to_local(due.starts_at).date())
    return f"{reverse('staff:agenda')}?{urlencode({'semaine': monday.isoformat(), 'prof': due.teacher_id})}"


def _millis(moment):
    return int(moment.timestamp() * 1000)


def _entries(request, now):
    return categories.agent_reminders(request.user, now, visible_ids=permissions.visible_teacher_ids(request.user))


def teacher_of(request, entry):
    """Nom du professeur à écrire à côté du rappel : pas pour l'agenda du professeur lui-même."""
    return "" if entry.due.teacher_id == request.user.teacher_id else entry.due.teacher_name


def state_text(entry, now):
    """Ce que la liste dit d'un rappel : « à traiter, dans 15 minutes », « reporté à 14:05 », « ignoré ou ouvert »…"""
    due = entry.due
    when = categories.delay_text(due.starts_at, due.ends_at, now)
    if entry.state == categories.PENDING:
        return f"À traiter, {when}"
    if entry.state == categories.DONE:
        return "Vu"
    if entry.state == categories.PAST:
        return "Non traité, terminé"
    hour = timeutils.format_time(entry.alert_at)
    if entry.snoozed:
        return f"Reporté à {hour}"
    return f"Rappel prévu à {hour}"


def payload(request, now, entries=None):
    """Données lues par le script (instants en millisecondes UTC ; `now` : l'heure du serveur, pour corriger une
    horloge du poste mal réglée)."""
    if entries is None:
        entries = _entries(request, now)
    return {
        "now": _millis(now),
        "sound": AgendaDisplay.objects.filter(user=request.user, reminder_sound=True).exists(),
        "pending": sum(1 for entry in entries if entry.state == categories.PENDING),
        "reminders": [
            {
                "key": entry.key,
                "alert_at": _millis(entry.alert_at),
                "alert_time": timeutils.format_time(entry.alert_at),
                "starts_at": _millis(entry.due.starts_at),
                "ends_at": _millis(entry.due.ends_at or entry.due.starts_at),
                "time": timeutils.format_time(entry.due.starts_at),
                "title": entry.due.title,
                "teacher": teacher_of(request, entry),
                "text": entry.due.text,
                "state": entry.state,
                "done": entry.state == categories.DONE,
                "snoozed": entry.snoozed,
                "today": entry.today,
                "url": detail_url(entry.due),
            }
            for entry in entries
        ],
    }


@require_safe
def agenda_reminders(request):
    """Rappels de l'agent connecté (JSON) : ceux du jour, ceux à traiter et ceux des 25 prochaines heures."""
    return JsonResponse(payload(request, timeutils.now()))


@require_safe
def my_reminders(request):
    """Page « Mes rappels » : les rappels du jour avec leurs boutons. C'est là que mène la cloche sans script."""
    now = timeutils.now()
    entries = _entries(request, now)
    shown = [entry for entry in entries if entry.today]
    sound = AgendaDisplay.objects.filter(user=request.user, reminder_sound=True).exists()
    context = {
        "rows": [
            {
                "entry": entry,
                "state_text": state_text(entry, now),
                "teacher": teacher_of(request, entry),
                "pending": entry.state == categories.PENDING,
                "can_dismiss": entry.state in (categories.PENDING, categories.UPCOMING),
            }
            for entry in shown
        ],
        "pending_count": sum(1 for entry in shown if entry.state == categories.PENDING),
        "managed": bool(permissions.organized_teacher_ids(request.user)),
        "snooze_choices": categories.SNOOZE_CHOICES,
        "shortcut": SHORTCUT,
        "sound": sound,
        "today": timeutils.local_today(now),
    }
    return render(request, "staff/my_reminders.html", context)


def _wants_json(request):
    return "application/json" in request.headers.get("Accept", "")


@require_POST
def reminder_action(request):
    """Suite donnée à un rappel : `cle`, `action` (ouvrir, ignorer, reporter) et, pour reporter, `minutes` (5, 15,
    60). « Ouvrir » mène ensuite à l'élément. Réponse JSON pour le script (la liste à jour), sinon une redirection."""
    limited = too_many_actions(request)
    if limited:
        return limited
    now = timeutils.now()
    action = ACTIONS.get(request.POST.get("action", ""))
    key = request.POST.get("cle", "")[:80]
    try:
        minutes = int(request.POST.get("minutes", ""))
    except ValueError:
        minutes = None
    entries = _entries(request, now)
    entry = next((item for item in entries if item.key == key), None)
    back = next_url_of(request) or reverse("staff:my_reminders")
    valid = action is not None and (action != "snooze" or minutes in categories.SNOOZE_MINUTES)
    if entry is None or not valid:
        if _wants_json(request):
            data = payload(request, now, entries)
            data["error"] = GONE_MESSAGE if entry is None else "Choix inconnu."
            return JsonResponse(data, status=404 if entry is None else 400)
        messages.error(request, GONE_MESSAGE if entry is None else "Choix inconnu.")
        return redirect(back)
    until = categories.set_reminder_state(request.user, entry, action, minutes=minutes, now=now)
    if action == "open" and not _wants_json(request):
        return redirect(detail_url(entry.due))
    if _wants_json(request):
        return JsonResponse(payload(request, now))
    if action == "snooze":
        messages.success(request, f"Rappel reporté à {timeutils.format_time(until)}.")
    else:
        messages.success(request, DISMISSED_MESSAGE)
    return redirect(back)
