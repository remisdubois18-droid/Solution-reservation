"""Vues de la page « Disponibilités » : durée d'un rendez-vous, horaires habituels, créneaux ponctuels et prioritaires,
fermetures (EF-14, EF-15).

Dans le code, une « ouverture » (AvailabilityException de sorte OPEN) est ce que les écrans appellent des « créneaux
ponctuels » (ou « créneaux prioritaires » quand la case est cochée), et un « horaire hebdomadaire »
(WeeklyAvailability) des « horaires habituels » (version 0.7.0-rc2 : un seul nom par fonction, partout).

Règles communes à toutes les vues de ce fichier :
- les pages sont réservées aux agents qui GÈRENT le planning du professeur concerné
  (`core.permissions.can_manage_availability`). Le contrôle est fait ICI, côté serveur, à chaque
  requête : un lien masqué dans un menu ne protège rien. Un professeur hors du périmètre de l'agent est
  « introuvable » (404) ; un professeur visible mais en lecture seule répond « 403 Interdit » ;
- une action qui modifie des données n'accepte QUE la méthode POST (jamais GET), protégée par le jeton
  CSRF de Django. Les suppressions et les fermetures passent d'abord par une page de confirmation
  (un GET n'affiche que cette page, il ne change rien) ;
- après une action réussie, on redirige vers la page principale (modèle « POST puis redirection »),
  avec un message de réussite ;
- chaque modification est écrite dans le journal de sécurité (`core.security.log_event`) ;
- la fermeture se fait en DEUX TEMPS : un aperçu des rendez-vous concernés, puis la confirmation avec un
  choix explicite (ne pas toucher aux rendez-vous existants, ou les annuler en prévenant les familles) ;
- les coordonnées des familles (e-mail, téléphone) ne sont JAMAIS envoyées aux gabarits de ce module : l'aperçu
  ne montre que le nom de l'élève, la date et l'heure.
"""

import datetime as dt
from dataclasses import dataclass
from functools import wraps
from urllib.parse import urlencode

from django.contrib import messages
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_safe

from administration.forms_availability import (
    MAX_DURATION,
    MIN_DURATION,
    ClosureForm,
    DurationForm,
    OpeningForm,
    TeacherChoiceForm,
    WeeklyAvailabilityForm,
    clash_warning,
    duration_change_warning,
    grid_warning,
    minutes_between,
    plural,
    range_warning,
    to_utc,
)
from core import permissions, security, timeutils
from core.models import AvailabilityException, Booking, Profile, SiteSettings, StaffUser, Teacher, WeeklyAvailability
from core.services import availability, categories, openings, priority, series
from core.services.booking import (
    Actor,
    BookingError,
    bookings_in_period,
    create_closure,
    current_deadlines,
    notify_postponed_deadlines,
)

Kind = AvailabilityException.Kind
Role = StaffUser.Role


def schedule_annotations(now=None):
    """Annotations d'une requête sur les professeurs : `has_weekly` (horaire hebdomadaire en cours ou à venir) et
    `has_opening` (ouverture ponctuelle à venir). Sans l'un ni l'autre, aucun créneau n'est proposé aux familles
    (audit ux-agents#13 : un professeur sans horaire n'était signalé nulle part)."""
    now = now or timeutils.now()
    today = timeutils.local_today(now)
    weekly = WeeklyAvailability.objects.filter(teacher=OuterRef("pk")).filter(
        Q(valid_until__isnull=True) | Q(valid_until__gte=today)
    )
    opening = AvailabilityException.objects.filter(teacher=OuterRef("pk"), kind=Kind.OPEN, ends_at__gt=now)
    return {"has_weekly": Exists(weekly), "has_opening": Exists(opening)}


def has_schedule(teacher, now=None):
    """Vrai si ce professeur a au moins un horaire en cours ou à venir (voir schedule_annotations)."""
    rows = Teacher.objects.filter(pk=teacher.pk).annotate(**schedule_annotations(now))
    row = rows.values("has_weekly", "has_opening").first()
    return bool(row and (row["has_weekly"] or row["has_opening"]))


def own_durations(teacher, now=None):
    """Durées propres d'un professeur, différentes de sa durée habituelle (version 0.7.0-rc2) : celles de ses horaires
    habituels en cours ou à venir et de ses créneaux ponctuels ou prioritaires à venir, en minutes, triées et sans
    doublon ; liste vide si toutes ses plages suivent la durée habituelle. La fiche du professeur le dit sous « Durée
    habituelle », pour ne pas laisser croire que tous ses rendez-vous durent ce temps."""
    now = now or timeutils.now()
    today = timeutils.local_today(now)
    weekly = WeeklyAvailability.objects.filter(teacher=teacher, duration__isnull=False).filter(
        Q(valid_until__isnull=True) | Q(valid_until__gte=today)
    )
    opening = AvailabilityException.objects.filter(
        teacher=teacher, kind=Kind.OPEN, ends_at__gt=now, duration__isnull=False
    )
    found = set(weekly.values_list("duration", flat=True)) | set(opening.values_list("duration", flat=True))
    return sorted(minutes for minutes in found if minutes != teacher.default_duration)

NBSP = "\u00a0"

# Limitation de débit des actions, par agent et par fenêtre de 10 minutes : un compte détourné ne peut pas
# annuler des rendez-vous en masse ni faire envoyer des milliers d'e-mails.
RATE_LIMIT = 60
RATE_WINDOW_SECONDS = 600

# Aperçu des créneaux libres : 4 semaines à partir d'aujourd'hui.
PREVIEW_DAYS = 28

ALLOWED_METHODS = ["GET", "HEAD", "POST"]


# ---------------------------------------------------------------------------
# Refus d'accès, limitation de débit, journal
# ---------------------------------------------------------------------------


class Refused(Exception):
    """Une règle interdit la demande : la page d'explication est affichée avec le code HTTP `status`."""

    def __init__(self, status, title, text, retry_after=None):
        super().__init__(title)
        self.status = status
        self.title = title
        self.text = text
        self.retry_after = retry_after


def guarded(view):
    """Transforme un `Refused` levé par la vue en une page d'explication (403, 429)."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except Refused as refusal:
            response = page(
                request,
                "administration/availability_message.html",
                refusal.title,
                status=refusal.status,
                text=refusal.text,
            )
            if refusal.retry_after:
                response["Retry-After"] = str(refusal.retry_after)
            return response

    return wrapper


def log(request, event, **detail):
    """Événement du journal de sécurité dont l'auteur est l'agent connecté."""
    security.log_event(event, request, user=request.user, **detail)


def refuse(request, text, **detail):
    """Enregistre la tentative (sans remplir le journal si elle se répète) puis lève un refus 403."""
    if security.allow(f"availability-denied:{request.user.pk}", 20, 900):
        log(request, "availability_refused", path=request.path[:200], **detail)
    raise Refused(403, "Accès refusé", text)


def check_rate(request):
    """À appeler avant toute modification : refuse (429) l'agent qui agit beaucoup trop souvent."""
    count = security.hit(f"availability:{request.user.pk}", RATE_WINDOW_SECONDS)
    if count > RATE_LIMIT:
        if count == RATE_LIMIT + 1:
            log(request, "availability_rate_limited")
        raise Refused(
            429,
            "Trop d'actions en peu de temps",
            "Par sécurité, le nombre de modifications est limité. Patientez quelques minutes avant de recommencer.",
            retry_after=RATE_WINDOW_SECONDS,
        )


# ---------------------------------------------------------------------------
# Droits et recherche des objets
# ---------------------------------------------------------------------------


def can_close_school(user):
    """Fermeture de l'établissement (MET-02, administration/views_school_closure.py) : l'agent modifie-t-il les
    disponibilités de TOUS les professeurs (et y en a-t-il au moins un) ?"""
    teacher_ids = set(Teacher.objects.values_list("pk", flat=True))
    return (
        bool(teacher_ids)
        and teacher_ids <= permissions.availability_teacher_ids(user)
        and teacher_ids <= permissions.visible_teacher_ids(user)
    )


def get_managed_teacher(request, teacher_id):
    """Le professeur demandé, si l'agent peut gérer son planning.

    - professeur inconnu ou hors du périmètre de l'agent : 404 (on ne révèle pas son existence) ;
    - professeur visible mais que l'agent ne gère pas (lecteur, collègue sans habilitation) : 403.
    """
    teacher = Teacher.objects.filter(pk=teacher_id).first()
    if teacher is None or not permissions.can_view_teacher(request.user, teacher.pk):
        raise Http404("Professeur introuvable.")
    if not permissions.can_manage_availability(request.user, teacher.pk):
        refuse(
            request,
            "Vous n'avez pas le droit de modifier les disponibilités de ce professeur. Un professeur gère ses "
            "propres disponibilités\u00a0; pour en gérer d'autres, demandez ce droit à un administrateur.",
            teacher=teacher.pk,
        )
    return teacher


def get_managed_object(request, model, pk, **filters):
    """Horaire ou exception demandé, si l'agent gère le planning du professeur concerné ; sinon 404 / 403."""
    obj = model.objects.select_related("teacher").filter(pk=pk, **filters).first()
    if obj is None:
        raise Http404("Introuvable.")
    get_managed_teacher(request, obj.teacher_id)
    return obj


def lock_teacher(teacher):
    """Verrouille la ligne du professeur jusqu'à la fin de la transaction.

    Deux agents qui modifient en même temps le planning d'un même professeur passent l'un après l'autre
    (on évite ainsi deux plages qui se chevauchent). La création d'un rendez-vous par une famille verrouille
    la même ligne : une fermeture et une réservation ne peuvent donc pas se croiser.
    """
    locked = Teacher.objects.select_for_update().filter(pk=teacher.pk).first()
    if locked is None:
        raise Http404("Professeur introuvable.")
    return locked


# ---------------------------------------------------------------------------
# Outils d'affichage
# ---------------------------------------------------------------------------


def page(request, template, title, intro="", status=200, **context):
    """Affiche une page de la rubrique « Disponibilités » (menu surligné, titre unique de la page)."""
    context.update(nav_section="availability", page_title=title, page_intro=intro)
    context["has_errors"] = any(
        getattr(context.get(name), "errors", None) for name in ("form", "duration_form")
    )
    return render(request, template, context, status=status)


def main_url(teacher_id, **params):
    """Page principale pour un professeur : /gestion/administration/disponibilites?prof=3."""
    query = urlencode({"prof": teacher_id, **params})
    return f"{reverse('administration:availability')}?{query}"


def parse_int(value):
    """Entier lu dans une adresse ; None si ce n'est pas un entier."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse_hour(value):
    """Heure « HH:MM » lue dans une adresse (pré-remplissage depuis l'agenda) ; None si elle n'est pas valable."""
    value = (value or "")[:5]
    if len(value) != 5 or value[2] != ":" or not value.replace(":", "").isdigit():
        return None
    try:
        return dt.time(int(value[:2]), int(value[3:]))
    except ValueError:
        return None


def parse_minutes(value):
    """Durée d'un rendez-vous en minutes lue dans une adresse (pré-remplissage depuis l'agenda) ; None si elle n'est
    pas un nombre entier entre MIN_DURATION et MAX_DURATION."""
    value = (value or "")[:3]
    if not value.isdigit():
        return None
    minutes = int(value)
    return minutes if MIN_DURATION <= minutes <= MAX_DURATION else None


def capitalize(text):
    return text[:1].upper() + text[1:]


def day_label(day):
    """« Jeudi 15 octobre 2026 »."""
    return capitalize(timeutils.format_day(day))


def describe_period(starts_at, ends_at):
    """Période en français, en heure de Paris : journée(s) entière(s), quelques heures, ou plusieurs jours.

    Écrite jour par jour, sans « 00:00 » : « Jeudi 12 novembre 2026, de 09:30 à la fin de la journée » plutôt que
    « Du jeudi 12 novembre 2026 à 09:30 au vendredi 13 novembre 2026 à 00:00 » (morceau d'une fermeture coupée par
    « Rouvrir ce créneau seulement » dans l'agenda).
    """
    start, end = timeutils.to_local(starts_at), timeutils.to_local(ends_at)
    midnight = dt.time(0, 0)
    from_start, to_end = start.time() == midnight, end.time() == midnight
    last_day = end.date() - dt.timedelta(days=1) if to_end and end.date() > start.date() else end.date()
    if from_start and to_end:
        if last_day <= start.date():
            return f"{day_label(start.date())} (journée entière)"
        return f"Du {timeutils.format_day(start.date())} au {timeutils.format_day(last_day)} (journées entières)"
    if last_day == start.date():
        if from_start:
            return f"{day_label(start.date())}, du début de la journée à {end:%H:%M}"
        if to_end:
            return f"{day_label(start.date())}, de {start:%H:%M} à la fin de la journée"
        return f"{day_label(start.date())}, de {start:%H:%M} à {end:%H:%M}"
    if to_end:
        return (
            f"Du {timeutils.format_day(start.date())} à {start:%H:%M} jusqu'à la fin du "
            f"{timeutils.format_day(last_day)}"
        )
    if from_start:
        return f"Du {timeutils.format_day(start.date())} au {timeutils.format_day(last_day)} à {end:%H:%M}"
    return (
        f"Du {timeutils.format_day(start.date())} à {start:%H:%M} "
        f"au {timeutils.format_day(end.date())} à {end:%H:%M}"
    )


def period_in_sentence(starts_at, ends_at):
    """describe_period au milieu d'une phrase : sans majuscule (« jeudi 12 novembre 2026 (journée entière) »,
    « du lundi … au vendredi … (journées entières) »)."""
    text = describe_period(starts_at, ends_at)
    return text[:1].lower() + text[1:]


def minutes_of(starts_at, ends_at):
    """Durée réelle, en minutes (calculée en UTC : exacte même un jour de changement d'heure)."""
    return int((to_utc(ends_at) - to_utc(starts_at)).total_seconds() // 60)


def validity_text(rule):
    """« Chaque semaine », « À partir du … », « Jusqu'au … » ou « Du … au … »."""
    if rule.valid_from and rule.valid_until:
        return f"Chaque semaine, du {timeutils.format_day(rule.valid_from)} au {timeutils.format_day(rule.valid_until)}"
    if rule.valid_from:
        return f"Chaque semaine, à partir du {timeutils.format_day(rule.valid_from)}"
    if rule.valid_until:
        return f"Chaque semaine, jusqu'au {timeutils.format_day(rule.valid_until)}"
    return "Chaque semaine, sans date limite"


def rule_state(rule, today):
    """Mention affichée quand une plage n'est pas en vigueur aujourd'hui (le texte, pas seulement la couleur)."""
    if rule.valid_until and rule.valid_until < today:
        return "Terminé"
    if rule.valid_from and rule.valid_from > today:
        return "Pas encore en vigueur"
    return ""


def future_affected(teacher_id, starts_at, ends_at, now):
    """Rendez-vous confirmés À VENIR qui tombent dans la période (ceux qu'une annulation groupée toucherait).

    Un rendez-vous déjà commencé n'est jamais annulé par une fermeture (voir core.services.booking).
    """
    return [booking for booking in bookings_in_period(teacher_id, starts_at, ends_at) if booking.starts_at > now]


# ---------------------------------------------------------------------------
# Page principale
# ---------------------------------------------------------------------------


@dataclass
class WeeklyRow:
    label: str  # « 14:00 – 17:00 »
    description: str  # « mardi de 14:00 à 17:00 » (pour les lecteurs d'écran)
    validity: str
    state: str
    warning: str
    edit_url: str
    delete_url: str
    # « Rendez-vous de 15 minutes » ; « (durée habituelle) » quand la plage suit la durée du professeur.
    duration_text: str = ""
    # Chevauchement avec d'autres horaires habituels d'une autre durée (données anciennes) : quoi faire.
    conflict: str = ""


@dataclass
class WeekdayGroup:
    weekday: int
    name: str
    rows: list
    add_url: str


@dataclass
class ExceptionRow:
    period: str
    reason: str
    warning: str  # plage trop courte ou non multiple de la durée, découpage, durée qui en chevauche une autre
    remaining: int  # rendez-vous confirmés encore prévus pendant une fermeture
    delete_url: str
    edit_url: str = ""  # créneaux ponctuels ou prioritaires seulement
    # Créneaux prioritaires : « Proposés en priorité aux … » et règle de remplacement (texte), sinon "".
    priority_text: str = ""
    replace_text: str = ""
    duration_text: str = ""  # « Rendez-vous de 15 minutes » (créneaux ponctuels ou prioritaires)
    # Conflit de durée avec des horaires habituels : lien vers ceux du jour (« #horaires-mardi ») et son texte.
    weekly_anchor: str = ""
    weekly_link_text: str = ""


@dataclass
class CalendarDay:
    day: dt.date
    weekday_name: str  # « mardi »
    month_name: str  # « octobre »
    number: int
    count: int
    count_label: str
    closed: str  # "" | "all" (fermé toute la journée) | "part" (fermé en partie)
    is_today: bool
    is_selected: bool
    url: str
    # Un créneau personnel de l'agenda bloque des heures ce jour-là (détail sous le calendrier, jour choisi).
    personal: bool = False
    # Créneaux libres de ce jour proposés en priorité (ouverture prioritaire) : « Prioritaire » écrit, comme chez les
    # familles.
    priority: int = 0


@dataclass(frozen=True)
class PersonalBlockRow:
    """Créneau personnel qui bloque des heures du jour choisi : il explique les heures absentes de l'aperçu."""

    period: str  # « 10:00 – 11:00 »
    title: str
    url: str  # détail du créneau personnel (espace agents), avec retour à cette page


@dataclass
class CalendarWeek:
    title: str  # « Semaine du 19 octobre »
    days: list  # 7 éléments : un CalendarDay, ou None pour un jour hors de la période


def duration_line(minutes, own):
    """« Rendez-vous de 15 minutes », ou « Rendez-vous de 30 minutes (durée habituelle) » pour une plage qui suit la
    durée du professeur (`own` faux)."""
    text = f"Rendez-vous {availability.of_duration(minutes)}"
    return text if own else f"{text} (durée habituelle)"


def weekly_conflict_text(rule, clashes, teacher):
    """Horaires habituels qui en chevauchent d'autres avec une autre durée (données anciennes) : ce qui se passe et quoi
    faire. "" sans chevauchement."""
    if not clashes:
        return ""
    others = []
    winners = []
    for clash in clashes:
        other = clash.cut if clash.kept.pk == rule.pk else clash.kept
        label = (
            f"ceux de {other.start_time:%H:%M} à {other.end_time:%H:%M} "
            f"({availability.duration_text(other.slot_minutes(teacher))})"
        )
        others.append(label)
        # Celui qui garde ses heures (WeeklyClash.kept, même règle que les créneaux proposés) : nommé, car « ceux qui
        # commencent les premiers » ne dit rien quand les deux commencent à la même heure.
        winners.append("ces horaires-ci" if clash.kept.pk == rule.pk else label.split(" (")[0])
    joined = others[0] if len(others) == 1 else f"{', '.join(others[:-1])} et {others[-1]}"
    winners = list(dict.fromkeys(winners))
    shown = winners[0] if len(winners) == 1 else f"{', '.join(winners[:-1])} et {winners[-1]}"
    return (
        f"Ces horaires chevauchent {joined}, avec une autre durée{NBSP}: sur les heures communes, ce sont {shown} qui "
        "sont proposés aux familles. Modifiez les uns ou les autres pour qu'ils ne se chevauchent plus."
    )


def weekly_groups(teacher, today, conflicts=None):
    """Les horaires habituels du professeur, regroupés par jour de la semaine (lundi → dimanche), chacun avec sa durée
    d'un rendez-vous. `conflicts` : availability.DurationConflicts déjà calculés (chevauchements signalés)."""
    weekly_clashes = conflicts.weekly if conflicts is not None else {}
    groups = [
        WeekdayGroup(
            weekday=number,
            name=name,
            rows=[],
            add_url=f"{reverse('administration:availability_weekly_add', args=[teacher.pk])}?jour={number}",
        )
        for number, name in enumerate(timeutils.WEEKDAY_NAMES)
    ]
    rules = WeeklyAvailability.objects.filter(teacher=teacher).order_by("weekday", "start_time", "valid_from")
    for rule in rules:
        group = groups[rule.weekday]
        minutes = rule.slot_minutes(teacher)
        group.rows.append(
            WeeklyRow(
                label=f"{rule.start_time:%H:%M}{NBSP}–{NBSP}{rule.end_time:%H:%M}",
                description=f"{group.name.lower()} de {rule.start_time:%H:%M} à {rule.end_time:%H:%M}",
                validity=validity_text(rule),
                state=rule_state(rule, today),
                warning=range_warning(minutes_between(rule.start_time, rule.end_time), minutes),
                edit_url=reverse("administration:availability_weekly_edit", args=[rule.pk]),
                delete_url=reverse("administration:availability_weekly_delete", args=[rule.pk]),
                duration_text=duration_line(minutes, rule.duration is not None),
                conflict=weekly_conflict_text(rule, weekly_clashes.get(rule.pk), teacher),
            )
        )
    return groups


def replace_rule_text(opening):
    """Règle de remplacement de créneaux prioritaires, en français (liste, confirmation, journal lisible)."""
    if opening.replace_hours is None:
        return "Pas de remplacement d'un élève qui a répondu «\u00a0Non\u00a0»."
    return (
        "Un élève prioritaire peut prendre la place d'un élève qui a répondu «\u00a0Non\u00a0» jusqu'à "
        f"{priority.hours_text(opening.replace_hours)} avant le rendez-vous."
    )


def opening_rows(teacher, now, conflicts=None):
    """Créneaux ponctuels et prioritaires à venir (ceux qui ne sont pas terminés), dans l'ordre.

    Avertissement d'une ligne, du plus grave au plus léger : heures qui chevauchent des heures d'une autre durée
    (clash_warning, données anciennes ou durée habituelle changée depuis), heures qui ne tombent pas sur le découpage
    de la journée (grid_warning, avec des heures proposées), plage qui ne se découpe pas en rendez-vous entiers
    (range_warning). `conflicts` : availability.DurationConflicts déjà calculés.
    """
    conflicts = conflicts if conflicts is not None else availability.duration_conflicts(teacher, now)
    openings = AvailabilityException.objects.filter(teacher=teacher, kind=Kind.OPEN, ends_at__gt=now)
    shifted = {item.pk: problem for item, problem in availability.misaligned_openings(teacher, now)}
    rows = []
    for item in openings.order_by("starts_at"):
        minutes = item.slot_minutes(teacher)
        weekly_anchor = weekly_link_text = ""
        if item.pk in conflicts.openings:
            clash = conflicts.openings[item.pk]
            warning = clash_warning(clash)
            if clash.weekly:
                weekday = timeutils.WEEKDAY_NAMES[clash.day.weekday()].lower()
                weekly_anchor, weekly_link_text = f"#horaires-{weekday}", f"Horaires habituels du {weekday}"
        elif item.pk in shifted:
            warning = grid_warning(shifted[item.pk])
        else:
            warning = range_warning(minutes_of(item.starts_at, item.ends_at), minutes)
        rows.append(
            ExceptionRow(
                period=describe_period(item.starts_at, item.ends_at),
                reason=item.reason,
                warning=warning,
                remaining=0,
                delete_url=reverse("administration:availability_open_delete", args=[item.pk]),
                edit_url=reverse("administration:availability_open_edit", args=[item.pk]),
                priority_text=f"Proposés en priorité aux {priority.reason_text(item.priority_reason)}."
                if item.priority
                else "",
                replace_text=replace_rule_text(item) if item.priority else "",
                duration_text=duration_line(minutes, item.duration is not None),
                weekly_anchor=weekly_anchor,
                weekly_link_text=weekly_link_text,
            )
        )
    return rows


def closure_rows(teacher, closures, now):
    """Fermetures en cours ou à venir, avec le nombre de rendez-vous qui y restent (confirmés ou en attente).
    « Rouvrir » mène à la confirmation (closure_delete)."""
    upcoming = list(
        Booking.objects.filter(teacher=teacher, status__in=Booking.UPCOMING_STATUSES, starts_at__gt=now).values_list(
            "starts_at", "ends_at"
        )
    )
    rows = []
    for item in closures:
        remaining = sum(1 for start, end in upcoming if start < item.ends_at and end > item.starts_at)
        rows.append(
            ExceptionRow(
                period=describe_period(item.starts_at, item.ends_at),
                reason=item.reason,
                warning="",
                remaining=remaining,
                delete_url=reverse("administration:availability_closure_delete", args=[item.pk]),
            )
        )
    return rows


def closure_state(day, closures):
    """"all" si une fermeture couvre toute la journée locale, "part" si elle en couvre une partie, sinon ""."""
    day_start, day_end = timeutils.day_bounds(day)
    state = ""
    for item in closures:
        if item.starts_at < day_end and item.ends_at > day_start:
            if item.starts_at <= day_start and item.ends_at >= day_end:
                return "all"
            state = "part"
    return state


def days_touched(blocks):
    """Jours (heure de Paris) touchés par des créneaux personnels bloquants (début, fin, bloc)."""
    days = set()
    for start, end, _block in blocks:
        day, last = timeutils.to_local(start).date(), timeutils.to_local(end - dt.timedelta(microseconds=1)).date()
        while day <= last:
            days.add(day)
            day += dt.timedelta(days=1)
    return days


def personal_block_rows(teacher, day, blocks):
    """Créneaux personnels qui bloquent des heures du jour `day` (PersonalBlockRow), dans l'ordre.

    Seuls les agents qui gèrent ces disponibilités ouvrent cette page : ils voient aussi l'agenda de ce professeur,
    donc ses créneaux personnels (core.permissions : les agendas gérés font partie des agendas vus).
    """
    day_start, day_end = timeutils.day_bounds(day)
    back = urlencode({"next": main_url(teacher.pk, jour=day.isoformat())})
    rows = []
    for start, end, block in blocks:
        if not (start < day_end and end > day_start):
            continue
        local_start, local_end = timeutils.to_local(start), timeutils.to_local(end)
        if local_start.date() == local_end.date() == day:
            period = f"{local_start:%H:%M}{NBSP}–{NBSP}{local_end:%H:%M}"
        else:
            period = f"du {describe_moment(local_start)} au {describe_moment(local_end)}"
        url = f"{reverse('staff:personal_slot_detail', args=[block.pk])}?{back}"
        rows.append(PersonalBlockRow(period=period, title=block.title, url=url))
    return rows


def describe_moment(moment):
    """« lundi 9 novembre à 18:00 » (heure de Paris)."""
    return f"{timeutils.format_day(moment.date(), with_year=False)} à {moment:%H:%M}"


def build_calendar(teacher, today, selected_day, closures, blocks):
    """Petit calendrier des 4 prochaines semaines : nombre de créneaux libres par jour.

    Les créneaux sont ceux que les FAMILLES pourraient réserver (même calcul que le parcours public :
    core.services.availability), donc l'agent voit l'effet réel de ses réglages. `blocks` : créneaux personnels
    bloquants de la période (availability.blocking_personal_slots), signalés sur leurs jours.
    """
    first_day = today
    last_day = today + dt.timedelta(days=PREVIEW_DAYS - 1)
    free = availability.free_slots_by_day(teacher, first_day, last_day, personal_blocks=list(blocks))
    personal_days = days_touched(blocks)
    weeks = []
    monday = timeutils.monday_of(first_day)
    while monday <= last_day:
        days = []
        for offset in range(7):
            day = monday + dt.timedelta(days=offset)
            if day < first_day or day > last_day:
                days.append(None)
                continue
            count = len(free[day])
            days.append(
                CalendarDay(
                    day=day,
                    weekday_name=timeutils.WEEKDAY_NAMES[day.weekday()].lower(),
                    month_name=timeutils.MONTH_NAMES[day.month - 1],
                    number=day.day,
                    count=count,
                    count_label=("Aucun créneau" if not count else plural(count, "créneau", "créneaux")),
                    closed=closure_state(day, closures),
                    is_today=day == today,
                    is_selected=day == selected_day,
                    url=main_url(teacher.pk, jour=day.isoformat()) + "#creneaux-du-jour",
                    personal=day in personal_days,
                    priority=sum(1 for slot in free[day] if slot.priority),
                )
            )
        weeks.append(CalendarWeek(title=f"Semaine du {timeutils.format_day(monday, with_year=False)}", days=days))
        monday += dt.timedelta(days=7)
    return weeks, free


def add_links(teacher):
    """Rangée de boutons en haut de la page Disponibilités : (libellé, aide, adresse, icône)."""
    open_add = reverse("administration:availability_open_add", args=[teacher.pk])
    return [
        ("Ajouter des horaires habituels", "Des heures qui reviennent chaque semaine.",
         reverse("administration:availability_weekly_add", args=[teacher.pk]), "calendar"),
        ("Ajouter des créneaux ponctuels", "Un jour précis, en plus des horaires habituels.", open_add, "plus"),
        ("Ajouter des créneaux prioritaires", "Par exemple pour les élèves qui préparent un examen.",
         f"{open_add}?prioritaire=1", "star"),
        ("Fermer une période", "Absence, vacances, jour férié.",
         reverse("administration:availability_closure_add", args=[teacher.pk]), "block"),
    ]


def render_main(request, teacher, teachers, duration_form=None, status=200):
    """Construit et affiche la page principale pour `teacher`."""
    now = timeutils.now()
    today = timeutils.local_today(now)

    selected_day = timeutils.parse_iso_date(request.GET.get("jour"))
    last_day = today + dt.timedelta(days=PREVIEW_DAYS - 1)
    if selected_day is not None and not today <= selected_day <= last_day:
        selected_day = None

    range_start = timeutils.day_bounds(today)[0]
    range_end = timeutils.day_bounds(last_day)[1]
    closures = list(
        AvailabilityException.objects.filter(
            teacher=teacher, kind=Kind.CLOSED, starts_at__lt=range_end, ends_at__gt=range_start
        )
    )
    blocks = availability.blocking_personal_slots([teacher.pk], range_start, range_end).get(teacher.pk, [])
    weeks, free = build_calendar(teacher, today, selected_day, closures, blocks)

    current_closures = AvailabilityException.objects.filter(teacher=teacher, kind=Kind.CLOSED, ends_at__gt=now)
    conflicts = availability.duration_conflicts(teacher, now)
    openings = opening_rows(teacher, now, conflicts)
    context = {
        "teachers": teachers,
        "teacher": teacher,
        "usual_duration": availability.duration_text(teacher.default_duration),
        "duration_form": duration_form or DurationForm(initial={"default_duration": teacher.default_duration}),
        # Formulaire de la durée ouvert : erreur à corriger, ou arrivée par « Changer » (?changer=duree).
        "duration_open": duration_form is not None or request.GET.get("changer") == "duree",
        "weekly_groups": weekly_groups(teacher, today, conflicts),
        "openings": [row for row in openings if not row.priority_text],
        "priority_openings": [row for row in openings if row.priority_text],
        "conflict_count": conflicts.count,
        "closures": closure_rows(teacher, list(current_closures.order_by("starts_at")), now),
        "weeks": weeks,
        "weekday_heads": [f"{name[:3]}." for name in timeutils.WEEKDAY_NAMES],
        "preview_last_day": last_day,
        "selected_day": selected_day,
        "selected_day_label": timeutils.format_day(selected_day) if selected_day else "",
        "selected_slots": free[selected_day] if selected_day else [],
        "selected_blocks": personal_block_rows(teacher, selected_day, blocks) if selected_day else [],
        "add_links": add_links(teacher),
        "add_weekly_url": reverse("administration:availability_weekly_add", args=[teacher.pk]),
        "add_opening_url": reverse("administration:availability_open_add", args=[teacher.pk]),
        "add_closure_url": reverse("administration:availability_closure_add", args=[teacher.pk]),
        # Fermetures de l'établissement (MET-02) : lien montré seulement à qui gère tous les professeurs.
        "school_closures_url": reverse("administration:availability_school") if can_close_school(request.user) else "",
        "duration_url": reverse("administration:availability_duration", args=[teacher.pk]),
        # Audit ux-agents#13 : aucun horaire = aucun créneau pour les familles ; dit en haut de la page.
        "has_schedule": has_schedule(teacher, now),
        "can_publish": permissions.admin_level(request.user, "teachers_admin") == permissions.Level.WRITE,
        "publish_url": reverse("administration:teacher_toggle", args=[teacher.pk]),
        "main_url": main_url(teacher.pk),
    }
    return page(
        request,
        "administration/availability_page.html",
        "Disponibilités",
        "Horaires habituels, créneaux ponctuels et prioritaires, fermetures et durée d'un rendez-vous.",
        status=status,
        **context,
    )


@require_safe
@guarded
def index(request):
    """Page principale : /gestion/administration/disponibilites?prof=<identifiant>."""
    user = request.user
    managed_ids = permissions.availability_teacher_ids(user)
    if not managed_ids:
        if permissions.profile_of(user).availability != Profile.Level.WRITE:
            refuse(request, "Votre compte permet de consulter l'agenda, pas de modifier les disponibilités.")
        # Professeur sans agenda associé, gestionnaire sans professeur dans son périmètre : rien à gérer.
        return page(request, "administration/availability_page.html", "Disponibilités", teacher=None, teachers=[])

    # Le sélecteur n'affiche QUE les professeurs gérés par l'agent.
    teachers = list(Teacher.objects.filter(pk__in=managed_ids))
    requested = parse_int(request.GET.get("prof"))
    if requested is not None:
        teacher = get_managed_teacher(request, requested)  # 404 ou 403 si hors droits
    else:
        own = [item for item in teachers if item.pk == user.teacher_id]
        teacher = own[0] if own else teachers[0]
    return render_main(request, teacher, teachers)


def shifted_opening_ids(teacher, now):
    """Créneaux ponctuels à venir déjà signalés avant un changement (découpage ou durée) : {pk}."""
    shifted = {item.pk for item, _problem in availability.misaligned_openings(teacher, now)}
    return shifted | set(availability.duration_conflicts(teacher, now).openings)


def _periods_text(items):
    periods = " ; ".join(period_in_sentence(item.starts_at, item.ends_at) for item in items[:3])
    if len(items) > 3:
        periods += f" et {plural(len(items) - 3, 'autre', 'autres')}"
    return periods


def openings_noun(items):
    """« créneaux prioritaires », « créneaux ponctuels », ou « créneaux ponctuels ou prioritaires » (noms retenus :
    des créneaux prioritaires ne s'appellent jamais « créneaux ponctuels »)."""
    kinds = {bool(item.priority) for item in items}
    if kinds == {True}:
        return "créneaux prioritaires"
    if kinds == {False}:
        return "créneaux ponctuels"
    return "créneaux ponctuels ou prioritaires"


def warn_shifted_openings(request, teacher, before, now):
    """Après un changement d'horaires habituels ou de durée : avertit si des créneaux ponctuels à venir ne tombent PLUS
    sur le découpage de leur journée, ou chevauchent maintenant des heures d'une autre durée (ceux de `before` étaient
    déjà signalés : la liste de la page les signale toujours). Rien ne se chevauche pour les familles (règle de
    core.services.availability) ; l'agent ajuste ces créneaux depuis la liste."""
    clashing = availability.duration_conflicts(teacher, now).openings
    found = [item for item, _problem in availability.misaligned_openings(teacher, now) if item.pk not in before]
    if clashing:
        items = list(
            AvailabilityException.objects.filter(pk__in=[pk for pk in clashing if pk not in before]).order_by(
                "starts_at", "pk"
            )
        )
        if len(items) == 1:
            messages.warning(
                request,
                f"Attention : les {openings_noun(items)} du "
                f"{period_in_sentence(items[0].starts_at, items[0].ends_at)}, chevauchent maintenant des heures d'une "
                "autre durée. Ils sont signalés dans la liste ci-dessous, "
                "avec quoi faire : modifiez-les.",
            )
        elif items:
            messages.warning(
                request,
                f"Attention : {len(items)} dates de {openings_noun(items)} chevauchent maintenant des heures "
                f"d'une autre durée ({_periods_text(items)}). Elles sont signalées dans la liste ci-dessous, avec "
                "quoi faire : modifiez-les.",
            )
    if not found:
        return
    if len(found) == 1:
        item = found[0]
        messages.warning(
            request,
            f"Attention : les {openings_noun(found)} du {period_in_sentence(item.starts_at, item.ends_at)}, ne "
            "tombent plus sur le découpage des rendez-vous de ce jour-là. Ils sont signalés dans la liste ci-dessous, "
            "avec des heures proposées : modifiez-les.",
        )
        return
    messages.warning(
        request,
        f"Attention : {len(found)} dates de {openings_noun(found)} ne tombent plus sur le découpage des "
        f"rendez-vous de leur journée ({_periods_text(found)}). Elles sont signalées dans la liste ci-dessous, avec "
        "des heures proposées : modifiez-les.",
    )


# ---------------------------------------------------------------------------
# Durée d'un rendez-vous
# ---------------------------------------------------------------------------


@require_http_methods(["POST"])
@guarded
def duration_update(request, teacher_id):
    """Change la durée habituelle d'un rendez-vous (les rendez-vous déjà pris ne changent pas). Les horaires et les
    créneaux qui ont leur propre durée la gardent ; les autres suivent la nouvelle durée habituelle."""
    teacher = get_managed_teacher(request, teacher_id)
    check_rate(request)
    form = DurationForm(request.POST)
    if not form.is_valid():
        teachers = list(Teacher.objects.filter(pk__in=permissions.availability_teacher_ids(request.user)))
        return render_main(request, teacher, teachers, duration_form=form)

    before = teacher.default_duration
    now = timeutils.now()
    shifted_before = shifted_opening_ids(teacher, now)
    conflicts_before = availability.duration_conflicts(teacher, now).weekly
    teacher.default_duration = form.cleaned_data["default_duration"]
    # update_fields : on ne touche à rien d'autre (un administrateur peut modifier la fiche au même moment).
    teacher.save(update_fields=["default_duration"])
    log(
        request,
        "availability_duration_changed",
        teacher=teacher.pk,
        before=before,
        after=teacher.default_duration,
    )
    messages.success(
        request,
        f"La durée habituelle d'un rendez-vous est maintenant de {teacher.default_duration}{NBSP}minutes. Les "
        "horaires et les créneaux qui ont leur propre durée la gardent.",
    )
    uneven = sum(
        1
        for rule in WeeklyAvailability.objects.filter(teacher=teacher, duration__isnull=True)
        if range_warning(minutes_between(rule.start_time, rule.end_time), teacher.default_duration)
    )
    if uneven:
        messages.warning(
            request,
            f"Attention\u00a0: {plural(uneven, 'horaire habituel ne se découpe', 'horaires habituels ne se découpent')}"
            " plus en rendez-vous entiers. Ils sont signalés dans la liste ci-dessous.",
        )
    clashing = set(availability.duration_conflicts(teacher, now).weekly) - set(conflicts_before)
    if clashing:
        messages.warning(
            request,
            f"Attention\u00a0: {plural(len(clashing), 'horaire habituel chevauche', 'horaires habituels chevauchent')}"
            " maintenant des horaires d'une autre durée. Ils sont signalés dans la liste ci-dessous, avec quoi faire.",
        )
    warn_shifted_openings(request, teacher, shifted_before, now)
    return redirect(main_url(teacher.pk))


# ---------------------------------------------------------------------------
# Horaires hebdomadaires
# ---------------------------------------------------------------------------


def weekly_snapshot(rule):
    """Valeurs d'horaires habituels pour le journal de sécurité (durée vide : durée habituelle du professeur)."""
    return {
        "weekday": rule.weekday,
        "start": f"{rule.start_time:%H:%M}",
        "end": f"{rule.end_time:%H:%M}",
        "valid_from": rule.valid_from.isoformat() if rule.valid_from else None,
        "valid_until": rule.valid_until.isoformat() if rule.valid_until else None,
        "duration": rule.duration,
    }


# Champ envoyé par le bouton « Enregistrer quand même » du formulaire des horaires habituels : l'empreinte de la liste
# des créneaux qui changeraient de durée, telle que l'agent l'a lue (forms_availability.duration_change_warning).
CONFIRM_FIELD = "confirmer"


def weekly_duration_warning(request, teacher, form, instance, now):
    """Avertissement à montrer avant d'enregistrer des horaires habituels (formulaire valide), ou None pour enregistrer.

    None quand le professeur est hors réservation (`teacher.active` faux : les familles ne voient aucun de ses
    créneaux, rien ne change pour elles), quand ces horaires ne changent la durée d'aucun créneau libre à venir, ou
    quand l'agent a cliqué sur « Enregistrer quand même » en lisant exactement la liste recalculée ici (même
    empreinte). Sinon DurationChangeWarning, `changed` vrai si l'agent avait confirmé une autre liste (heures
    corrigées, ou planning changé entre-temps : réservation, fermeture, créneaux ajoutés…). `teacher` : la ligne relue
    sous le verrou (lock_teacher), pour son état du moment."""
    if not teacher.active:
        return None
    changes = availability.weekly_duration_changes(
        teacher, form.proposed_rule(), replaced=instance.pk if instance is not None else None, now=now
    )
    accepted = request.POST.get(CONFIRM_FIELD, "")
    if not changes or accepted == availability.duration_changes_key(changes):
        return None
    return duration_change_warning(changes, changed=bool(accepted))


def weekly_form_page(request, teacher, instance=None):
    """Formulaire d'horaires habituels : ajout (instance=None) ou modification. Depuis l'agenda (`next`), l'agent y
    revient après l'enregistrement (agenda_return).

    Avant d'enregistrer (choix du propriétaire du 1er décembre 2026) : si ces horaires changeraient la durée de
    créneaux libres à venir que les familles voient (horizon de réservation ; aucun pour un professeur hors
    réservation, enregistré directement), rien n'est enregistré au premier envoi.
    Le formulaire revient avec les valeurs saisies, la liste des dates et heures concernées (ancienne et nouvelle
    durée) et le bouton « Enregistrer quand même », qui renvoie l'empreinte de cette liste. Au second envoi, la liste
    est recalculée sous le verrou du professeur : enregistrée seulement si elle est restée la même (sinon elle est
    montrée de nouveau, à jour). Sans changement de durée : enregistrement direct. Le message après l'enregistrement
    et les signalements de la page Disponibilités restent (warn_shifted_openings).
    """
    adding = instance is None
    before = None if adding else weekly_snapshot(instance)
    next_url = agenda_return(request)
    duration_warning = None
    if request.method == "POST":
        check_rate(request)
        now = timeutils.now()
        shifted_before = shifted_opening_ids(teacher, now)
        with transaction.atomic():
            locked = lock_teacher(teacher)
            if not adding:
                # Relue après le verrou : si un collègue l'a supprimée entre-temps, on ne la ressuscite pas.
                instance = WeeklyAvailability.objects.filter(pk=instance.pk).first()
                if instance is None:
                    raise Http404("Horaire introuvable.")
            form = WeeklyAvailabilityForm(request.POST, instance=instance, teacher=teacher)
            if form.is_valid() and form.duplicate is not None:
                # Même formulaire envoyé deux fois (double appui sur « Enregistrer quand même », retour arrière puis
                # renvoi) : rien de plus, et l'agent lit pourquoi au lieu d'une erreur de chevauchement.
                same = form.duplicate
                messages.info(
                    request,
                    f"Ces horaires habituels sont déjà enregistrés ({same.get_weekday_display().lower()} de "
                    f"{same.start_time:%H:%M} à {same.end_time:%H:%M}){NBSP}: rien n'a été ajouté une seconde fois.",
                )
                return redirect(next_url or main_url(teacher.pk))
            if form.is_valid():
                duration_warning = weekly_duration_warning(request, locked, form, instance, now)
            if form.is_valid() and duration_warning is None:
                rule = form.save()
                log(
                    request,
                    "availability_weekly_added" if adding else "availability_weekly_updated",
                    teacher=teacher.pk,
                    rule=rule.pk,
                    before=before,
                    after=weekly_snapshot(rule),
                )
                minutes = rule.slot_minutes(teacher)
                messages.success(
                    request,
                    f"Horaires habituels {'ajoutés' if adding else 'modifiés'}\u00a0: "
                    f"{rule.get_weekday_display().lower()} de {rule.start_time:%H:%M} à {rule.end_time:%H:%M}, "
                    f"rendez-vous {availability.of_duration(minutes)}.",
                )
                warning = range_warning(minutes_between(rule.start_time, rule.end_time), minutes)
                if warning:
                    messages.warning(request, warning)
                warn_shifted_openings(request, teacher, shifted_before, now)
                return redirect(next_url or main_url(teacher.pk))
    else:
        initial = {}
        weekday = parse_int(request.GET.get("jour"))
        if adding and weekday is not None and 0 <= weekday <= 6:
            initial["weekday"] = weekday
        form = WeeklyAvailabilityForm(instance=instance, teacher=teacher, initial=initial)
    return page(
        request,
        "administration/availability_weekly_form.html",
        "Ajouter des horaires habituels" if adding else "Modifier ces horaires habituels",
        form=form,
        teacher=teacher,
        next_url=next_url,
        back_url=next_url or main_url(teacher.pk) + "#horaires-habituels",
        adding=adding,
        duration_warning=duration_warning,
        confirm_field=CONFIRM_FIELD,
    )


@require_http_methods(ALLOWED_METHODS)
@guarded
def weekly_add(request, teacher_id):
    return weekly_form_page(request, get_managed_teacher(request, teacher_id))


@require_http_methods(ALLOWED_METHODS)
@guarded
def weekly_edit(request, pk):
    rule = get_managed_object(request, WeeklyAvailability, pk)
    return weekly_form_page(request, rule.teacher, rule)


def bookings_under_rule(rule, now):
    """Nombre de rendez-vous à venir (confirmés ou en attente de confirmation) qui tombent dans cette plage."""
    count = 0
    upcoming = Booking.objects.filter(
        teacher_id=rule.teacher_id, status__in=Booking.UPCOMING_STATUSES, starts_at__gt=now
    ).values_list("starts_at", flat=True)
    for starts_at in upcoming:
        local = timeutils.to_local(starts_at)
        if local.weekday() != rule.weekday or not rule.start_time <= local.time() < rule.end_time:
            continue
        if rule.valid_from and local.date() < rule.valid_from:
            continue
        if rule.valid_until and local.date() > rule.valid_until:
            continue
        count += 1
    return count


@require_http_methods(ALLOWED_METHODS)
@guarded
def weekly_delete(request, pk):
    rule = get_managed_object(request, WeeklyAvailability, pk)
    teacher = rule.teacher
    if request.method == "POST":
        check_rate(request)
        now = timeutils.now()
        shifted_before = shifted_opening_ids(teacher, now)
        snapshot = weekly_snapshot(rule)
        description = f"{rule.get_weekday_display().lower()} de {rule.start_time:%H:%M} à {rule.end_time:%H:%M}"
        rule.delete()
        log(request, "availability_weekly_deleted", teacher=teacher.pk, rule=pk, before=snapshot)
        messages.success(
            request,
            f"Horaires habituels supprimés\u00a0: {description}. Les rendez-vous déjà pris ne sont pas modifiés.",
        )
        warn_shifted_openings(request, teacher, shifted_before, now)
        return redirect(agenda_return(request) or main_url(teacher.pk))

    booked = bookings_under_rule(rule, timeutils.now())
    points = ["Ces horaires ne proposeront plus de nouveaux créneaux aux familles."]
    if booked:
        points.append(
            f"{plural(booked, 'rendez-vous confirmé tombe', 'rendez-vous confirmés tombent')} dans ces horaires"
            "\u00a0: ils sont conservés, personne n'est prévenu."
        )
    else:
        points.append("Aucun rendez-vous à venir ne tombe dans ces horaires.")
    next_url = agenda_return(request)
    return page(
        request,
        "administration/availability_delete.html",
        "Supprimer ces horaires habituels\u00a0?",
        teacher=teacher,
        lead=f"Horaires habituels du {rule.get_weekday_display().lower()} de {rule.start_time:%H:%M} à "
        f"{rule.end_time:%H:%M}, pour {teacher.display_name}.",
        points=points,
        submit_label="Supprimer ces horaires",
        cancel_url=next_url or main_url(teacher.pk) + "#horaires-habituels",
        next_url=next_url,
    )


# ---------------------------------------------------------------------------
# Ouvertures ponctuelles
# ---------------------------------------------------------------------------


def agenda_return(request):
    """Adresse de l'agenda d'où vient l'agent (champ ou paramètre « next »), si elle est sûre ; sinon "".

    Une ouverture se crée, se modifie et se supprime aussi depuis l'agenda : après l'action, l'agent y revient. Seule
    une adresse de l'agenda de CE site est acceptée (pas de redirection ouverte).
    """
    target = (request.POST.get("next") if request.method == "POST" else request.GET.get("next")) or ""
    if len(target) > 500 or "\\" in target or any(ord(char) < 32 or ord(char) == 127 for char in target):
        return ""
    if ".." in target or "//" in target:
        return ""
    allowed = url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    return target if allowed and target.startswith(reverse("staff:agenda")) else ""


def journal_moment(moment):
    """Instant écrit dans le journal de sécurité : ISO 8601 en heure de Paris (« 2026-11-11T10:00:00+01:00 »).

    Relue en base, une date est en UTC ; venue du formulaire, en heure de Paris. Écrites telles quelles, les valeurs
    « Avant » et « Après » d'une ouverture semblaient changer d'heure alors qu'elles étaient identiques. La page du
    journal l'affiche « 11/11/2026 10:00 » (views_journal.detail_value, qui convertit aussi les anciennes valeurs).
    """
    return timeutils.to_local(moment).isoformat()


def opening_snapshot(item):
    """Valeurs d'une ouverture pour le journal de sécurité (heures de Paris ; libellés : views_journal).

    Motif et délai de remplacement seulement pour une ouverture prioritaire (sans objet sinon). Durée vide : durée
    habituelle du professeur.
    """
    snapshot = {
        "starts_at": journal_moment(item.starts_at),
        "ends_at": journal_moment(item.ends_at),
        "priority": item.priority,
        "duration": item.duration,
    }
    if item.priority:
        snapshot["priority_reason"] = item.priority_reason
        snapshot["replace_hours"] = item.replace_hours
    return snapshot


def opening_warnings(request, teacher, item):
    """Avertissements après l'enregistrement de créneaux ponctuels : heures mal découpées, fermeture qui les
    recouvre."""
    warning = range_warning(minutes_of(item.starts_at, item.ends_at), item.slot_minutes(teacher))
    if warning:
        messages.warning(request, warning)
    covered = AvailabilityException.objects.filter(
        teacher=teacher, kind=Kind.CLOSED, starts_at__lt=item.ends_at, ends_at__gt=item.starts_at
    ).exists()
    if covered:
        messages.warning(
            request,
            "Attention\u00a0: une fermeture recouvre ces créneaux, au moins en partie. Les fermetures sont "
            "prioritaires\u00a0: les créneaux concernés ne seront pas proposés.",
        )


def opening_section(item):
    """Ancre de la section de la page Disponibilités qui liste ces créneaux."""
    return "#creneaux-prioritaires" if item is not None and item.priority else "#creneaux-ponctuels"


def opening_title(adding, form, instance):
    """Titre de la page : « Ajouter des créneaux prioritaires », « Modifier des créneaux ponctuels »…"""
    if form.is_bound:
        prioritized = bool(form.data.get("priority"))
    elif instance is not None:
        prioritized = instance.priority
    else:
        prioritized = bool(form.initial.get("priority"))
    noun = "des créneaux prioritaires" if prioritized else "des créneaux ponctuels"
    return f"{'Ajouter' if adding else 'Modifier'} {noun}"


def opening_form_page(request, teacher, form, instance=None):
    adding = instance is None
    next_url = agenda_return(request)
    return page(
        request,
        "administration/availability_open_form.html",
        opening_title(adding, form, instance),
        form=form,
        teacher=teacher,
        adding=adding,
        next_url=next_url,
        back_url=next_url or main_url(teacher.pk) + opening_section(instance),
    )


@require_http_methods(ALLOWED_METHODS)
@guarded
def open_add(request, teacher_id):
    """Ajouter des créneaux ponctuels, prioritaires ou non (depuis la page Disponibilités ou depuis l'agenda)."""
    teacher = get_managed_teacher(request, teacher_id)
    if request.method != "POST":
        initial = OpeningForm.initial_for(SiteSettings.load())
        day = timeutils.parse_iso_date(request.GET.get("jour"))
        if day is not None:
            initial["date"] = day
        if request.GET.get("prioritaire") == "1":
            initial["priority"] = True
        # Depuis une heure de l'agenda : début (et fin) déjà remplis.
        for name, key in (("start_time", "debut"), ("end_time", "fin")):
            hour = parse_hour(request.GET.get(key))
            if hour is not None:
                initial[name] = hour
        # … et la durée des rendez-vous à cette heure-là (« duree », en minutes) : sans elle, des créneaux posés sur
        # des horaires d'une heure partaient avec la durée habituelle et le premier envoi était refusé. Valeur hors
        # bornes ou illisible : ignorée (le formulaire revérifie tout à l'envoi).
        minutes = parse_minutes(request.GET.get("duree"))
        if minutes is not None:
            initial.update(OpeningForm.duration_initial(None if minutes == teacher.default_duration else minutes))
        return opening_form_page(request, teacher, OpeningForm(initial=initial, teacher=teacher, adding=True))
    check_rate(request)
    form = OpeningForm(request.POST, teacher=teacher, adding=True)
    if not form.is_valid():
        return opening_form_page(request, teacher, form)
    is_priority, reason, hours = form.priority_values()
    category_id, color, reminder = form.look_values()
    now = timeutils.now()
    # Une plage, ou une plage chaque semaine jusqu'à la date choisie (« Répéter chaque semaine », version 0.6.0 : mêmes
    # heures de Paris ; une date dont l'heure tombe dans le changement d'heure est sautée et l'agent en est prévenu).
    until = form.repeat_until()
    skipped = []
    ranges = [(form.starts_at, form.ends_at)]
    if until is not None:
        ranges, skipped = series.weekly_ranges(form.starts_at, form.ends_at, until)
    # Sous le verrou du professeur (core.services.openings) : une réservation ne voit jamais une ouverture à moitié
    # enregistrée. Rendez-vous « Non » déjà pris sur ces plages : ils redeviennent remplaçables, ou leur date limite
    # change. Repoussée : leur famille est prévenue. Catégorie revérifiée (commune ou propre à cet agenda).
    try:
        outcome = openings.create_openings(
            teacher.pk,
            ranges,
            reason=form.cleaned_data["reason"],
            priority=is_priority,
            priority_reason=reason,
            replace_hours=hours,
            category_id=category_id,
            color=color,
            user=request.user,
            series_id=series.new_id() if len(ranges) > 1 else None,
            duration=form.chosen_duration(),
            now=now,
            skip_existing=True,
        )
    except categories.CategoryError as error:
        form.add_error("category", error.message)
        return opening_form_page(request, teacher, form)
    items, notified = outcome.items, outcome.notified
    noun = "créneaux prioritaires" if is_priority else "créneaux ponctuels"
    if not items:
        # Second envoi du même formulaire (double appui sur une tablette lente, retour arrière) ou créneaux déjà
        # ajoutés : rien n'est enregistré une seconde fois, et l'agent le lit au lieu d'une erreur.
        first = outcome.already[0]
        others = len(outcome.already) - 1
        more = f", et {plural(others, 'autre date', 'autres dates')}" if others else ""
        messages.info(
            request,
            f"Ces {noun} sont déjà enregistrés ({period_in_sentence(*first)}{more}) : rien n'a été ajouté une "
            "seconde fois.",
        )
        return redirect(agenda_return(request) or main_url(teacher.pk))
    item = items[0]
    # Rappel propre à l'agent qui ajoute l'ouverture (dans son navigateur, quand son agenda est ouvert).
    for each in items:
        categories.set_reminder(request.user, categories.OPENING, each.pk, reminder)
    detail = opening_snapshot(item)
    if item.priority:
        # Familles « Non » prévenues d'une date limite (une ouverture ordinaire ne change aucune date limite).
        detail["families_notified"] = notified
    if len(items) > 1:
        detail["series_count"] = len(items)
    log(request, "availability_open_added", teacher=teacher.pk, opening=item.pk, **detail)
    kind = "Créneaux prioritaires ajoutés" if item.priority else "Créneaux ponctuels ajoutés"
    length = f"rendez-vous {availability.of_duration(item.slot_minutes(teacher))}"
    if len(items) > 1:
        last = timeutils.to_local(items[-1].starts_at).date()
        messages.success(
            request,
            f"{kind} chaque semaine\u00a0: {describe_period(item.starts_at, item.ends_at)}, puis chaque semaine "
            f"jusqu'au {timeutils.format_day(last)} ({len(items)}\u00a0dates), {length}.",
        )
    else:
        messages.success(request, f"{kind}\u00a0: {describe_period(item.starts_at, item.ends_at)}, {length}.")
    if skipped:
        days = ", ".join(timeutils.format_day(day) for day in skipped)
        messages.warning(
            request,
            f"Rien n'a été ajouté le {days}\u00a0: cette nuit-là, l'heure change et l'heure choisie n'existe pas ou "
            "existe deux fois. Ajoutez cette date à la main avec une autre heure si besoin.",
        )
    if outcome.already:
        days = ", ".join(timeutils.format_day(timeutils.to_local(start).date()) for start, _end in outcome.already)
        messages.info(
            request,
            f"Déjà enregistrés avec les mêmes heures et la même durée, ces {noun} n'ont pas été ajoutés une seconde "
            f"fois le {days}.",
        )
    if notified:
        messages.info(
            request,
            "Des rendez-vous déjà pris sur ces heures avec la réponse «\u00a0Non\u00a0» peuvent maintenant être "
            "remplacés par un élève prioritaire\u00a0: "
            f"{plural(notified, 'famille concernée est prévenue', 'familles concernées sont prévenues')} par "
            "e-mail, avec la date limite.",
        )
    opening_warnings(request, teacher, item)
    return redirect(agenda_return(request) or main_url(teacher.pk))


@dataclass(frozen=True)
class Target:
    """Ce que l'agent veut faire après avoir choisi le professeur (page « Pour quel professeur ? »).

    `route` : page d'arrivée ; `section` : ancre de la page Disponibilités (« Modifier… ») ; `keeps_next` : la page
    d'arrivée sait revenir à l'agenda (`next`) ; `day` : comment elle lit le jour choisi dans l'agenda (« date » :
    AAAA-MM-JJ, « weekday » : numéro du jour de la semaine, 0 = lundi).
    """

    title: str
    route: str
    section: str = ""
    keeps_next: bool = True
    day: str = "date"
    extra: tuple = ()


# Valeurs du paramètre « cible » (agenda : menus « Ajouter » et « Modifier » ; administration : « Que voulez-vous
# faire ? »). Sans « cible », la page garde son fonctionnement d'avant : ajouter des créneaux ponctuels, prioritaires
# avec « prioritaire=1 ».
CHOOSE_TARGETS = {
    "ajouter-creneaux-ponctuels": Target("Ajouter des créneaux ponctuels", "administration:availability_open_add"),
    "ajouter-creneaux-prioritaires": Target(
        "Ajouter des créneaux prioritaires", "administration:availability_open_add", extra=(("prioritaire", "1"),)
    ),
    "ajouter-horaires-habituels": Target(
        "Ajouter des horaires habituels", "administration:availability_weekly_add", day="weekday"
    ),
    "fermer-une-periode": Target("Fermer une période", "administration:availability_closure_add"),
    "horaires-habituels": Target(
        "Modifier les horaires habituels", "administration:availability", "horaires-habituels", False, ""
    ),
    "creneaux-ponctuels": Target(
        "Modifier les créneaux ponctuels", "administration:availability", "creneaux-ponctuels", False, ""
    ),
    "creneaux-prioritaires": Target(
        "Modifier les créneaux prioritaires", "administration:availability", "creneaux-prioritaires", False, ""
    ),
    "fermetures": Target("Rouvrir une période fermée", "administration:availability", "fermetures", False, ""),
    "duree": Target("Changer la durée d'un rendez-vous", "administration:availability", "duree", False, ""),
}


def choose_target(request):
    """(clé, Target) demandés par « cible » ; sans cible (ou cible inconnue), l'ajout de créneaux ponctuels ou, avec
    « prioritaire=1 », prioritaires (fonctionnement d'avant)."""
    key = request.GET.get("cible", "")
    if key not in CHOOSE_TARGETS:
        key = "ajouter-creneaux-prioritaires" if request.GET.get("prioritaire") == "1" else "ajouter-creneaux-ponctuels"
    return key, CHOOSE_TARGETS[key]


def target_url(target, teacher, day, next_url):
    """Adresse de la page d'arrivée pour ce professeur : formulaire d'ajout (jour et retour à l'agenda gardés) ou
    section de la page Disponibilités."""
    if target.route == "administration:availability":
        params = {"prof": teacher.pk}
        if target.section == "duree":
            params["changer"] = "duree"  # formulaire de la durée ouvert
        return f"{reverse(target.route)}?{urlencode(params)}#{target.section}"
    params = dict(target.extra)
    if day is not None and target.day == "date":
        params["jour"] = day.isoformat()
    elif day is not None and target.day == "weekday":
        params["jour"] = str(day.weekday())
    if next_url and target.keeps_next:
        params["next"] = next_url
    url = reverse(target.route, args=[teacher.pk])
    return f"{url}?{urlencode(params)}" if params else url


@require_safe
@guarded
def open_add_choose(request):
    """« Pour quel professeur ? » : choisir le professeur avant d'ajouter ou de modifier ses disponibilités, quand
    l'agent en gère plusieurs et n'en a choisi aucun (agenda en vue « Tous les professeurs », administration).

    Adresse et fonctionnement d'avant gardés (ajouter des créneaux ponctuels, prioritaires avec « prioritaire=1 ») ;
    « cible » choisit une autre page d'arrivée (CHOOSE_TARGETS) : ajouter des horaires habituels, fermer une période, ou
    une section de la page Disponibilités (« Modifier… »). Formulaire GET (rien n'est modifié ici) : le jour choisi
    dans l'agenda et le retour à l'agenda (`next`) sont transmis à la page d'arrivée quand elle sait s'en servir.
    Seuls les professeurs dont l'agent gère les disponibilités sont proposés ; un professeur demandé hors de ses
    droits donne 404 ou 403 (get_managed_teacher). Un agent qui ne gère qu'un professeur va directement à la page.
    """
    managed_ids = permissions.availability_teacher_ids(request.user)
    if not managed_ids:
        refuse(request, "Votre compte permet de consulter l'agenda, pas de modifier les disponibilités.")
    teachers = list(Teacher.objects.filter(pk__in=managed_ids))
    next_url = agenda_return(request)
    key, target = choose_target(request)
    day = timeutils.parse_iso_date(request.GET.get("jour"))
    # Valeurs renvoyées avec le choix du professeur (champs cachés du formulaire GET).
    params = {}
    if "cible" in request.GET:
        params["cible"] = key
    elif key == "ajouter-creneaux-prioritaires":
        params["prioritaire"] = "1"
    if day is not None:
        params["jour"] = day.isoformat()
    if next_url:
        params["next"] = next_url

    form = TeacherChoiceForm(request.GET if "prof" in request.GET else None, teachers=teachers)
    if form.is_bound and form.is_valid():
        return redirect(target_url(target, get_managed_teacher(request, form.cleaned_data["prof"]), day, next_url))
    if len(teachers) == 1 and not form.is_bound:
        return redirect(target_url(target, teachers[0], day, next_url))
    return page(
        request,
        "administration/availability_open_choose.html",
        target.title,
        "Choisissez d'abord le professeur.",
        form=form,
        params=params,
        next_url=next_url,
        back_url=next_url or reverse("administration:availability"),
    )


def series_edited(request, item, form, now):
    """« Toute la série » : cette ouverture et toutes les dates à venir de sa série (core.services.openings)."""
    teacher = item.teacher
    is_priority, reason, hours = form.priority_values()
    category_id, color, reminder = form.look_values()
    try:
        outcome = openings.update_series(
            item.pk,
            starts_at=form.starts_at,
            ends_at=form.ends_at,
            reason=form.cleaned_data["reason"],
            priority=is_priority,
            priority_reason=reason,
            replace_hours=hours,
            category_id=category_id,
            color=color,
            duration=form.chosen_duration(),
            now=now,
        )
    except openings.ItemGone as error:
        raise Http404("Créneaux introuvables.") from error
    except categories.CategoryError as error:
        form.add_error("category", error.message)
        return opening_form_page(request, teacher, form, item)
    categories.set_reminder(request.user, categories.OPENING, item.pk, reminder)
    saved = next(member for member in outcome.items if member.pk == item.pk)
    log(
        request,
        "availability_open_updated",
        teacher=teacher.pk,
        opening=item.pk,
        before=outcome.before,
        after=opening_snapshot(saved),
        families_notified=outcome.notified,
        series_count=len(outcome.items),
    )
    messages.success(
        request,
        f"Série modifiée ({len(outcome.items)}\u00a0dates à venir)\u00a0: "
        f"{describe_period(saved.starts_at, saved.ends_at)} pour la date choisie.",
    )
    if outcome.unchanged:
        days = ", ".join(timeutils.format_day(timeutils.to_local(m.starts_at).date()) for m in outcome.unchanged)
        messages.warning(
            request,
            f"Heures non changées le {days}\u00a0: la nouvelle heure tombe pendant le changement d'heure ou serait "
            "déjà passée. Modifiez cette date seule si besoin.",
        )
    if outcome.notified:
        messages.info(
            request,
            f"La date limite de remplacement est repoussée\u00a0: "
            f"{plural(outcome.notified, 'famille concernée est prévenue', 'familles concernées sont prévenues')} "
            "par e-mail.",
        )
    opening_warnings(request, teacher, saved)
    return redirect(agenda_return(request) or main_url(teacher.pk))


@require_http_methods(ALLOWED_METHODS)
@guarded
def open_edit(request, pk):
    """Modifier des créneaux ponctuels : horaire, durée, motif, créneaux prioritaires, date limite de remplacement.

    La nouvelle date limite vaut aussi pour les rendez-vous « Non » déjà pris sur cette tranche : leur famille la voit
    sur la page de son lien personnel. Si elle est repoussée (ou si le remplacement devient possible), chaque famille
    concernée reçoit un e-mail ; avancée ou supprimée, aucun e-mail.
    """
    item = get_managed_object(request, AvailabilityException, pk, kind=Kind.OPEN)
    teacher = item.teacher
    count = len(openings.series_members(item)) if item.series is not None else 0
    if request.method != "POST":
        initial = OpeningForm.initial_for(SiteSettings.load(), item)
        initial["reminder"] = categories.reminder_of(request.user, categories.OPENING, item.pk)
        form = OpeningForm(initial=initial, teacher=teacher, series_count=count, instance=item)
        return opening_form_page(request, teacher, form, item)
    check_rate(request)
    form = OpeningForm(request.POST, teacher=teacher, series_count=count, instance=item)
    if not form.is_valid():
        return opening_form_page(request, teacher, form, item)
    is_priority, reason, hours = form.priority_values()
    category_id, color, reminder = form.look_values()
    now = timeutils.now()
    if "scope" in form.fields and form.applies_to_series():
        return series_edited(request, item, form, now)
    with transaction.atomic():
        lock_teacher(teacher)
        # Relue après le verrou : si un collègue l'a supprimée entre-temps, on ne la ressuscite pas.
        item = AvailabilityException.objects.filter(pk=item.pk, kind=Kind.OPEN).first()
        if item is None:
            raise Http404("Créneaux introuvables.")
        before = opening_snapshot(item)
        # Ancienne et nouvelle plage : un rendez-vous « Non » peut sortir de l'une et entrer dans l'autre. Les dates
        # limites sont celles qui s'appliquent vraiment (ouvertures qui se chevauchent comprises).
        ranges = [(item.starts_at, item.ends_at), (form.starts_at, form.ends_at)]
        deadlines_before = current_deadlines(teacher.pk, ranges, now)
        item.starts_at, item.ends_at = form.starts_at, form.ends_at
        item.reason = form.cleaned_data["reason"]
        item.priority, item.priority_reason, item.replace_hours = is_priority, reason, hours
        item.category_id, item.color = category_id, color
        item.duration = form.chosen_duration()
        item.save(
            update_fields=[
                "starts_at", "ends_at", "reason", "priority", "priority_reason", "replace_hours", "category", "color",
                "duration",
            ]
        )
        notified = notify_postponed_deadlines(deadlines_before, current_deadlines(teacher.pk, ranges, now))
    categories.set_reminder(request.user, categories.OPENING, item.pk, reminder)
    log(
        request,
        "availability_open_updated",
        teacher=teacher.pk,
        opening=item.pk,
        before=before,
        after=opening_snapshot(item),
        families_notified=notified,
    )
    noun = "Créneaux prioritaires modifiés" if item.priority else "Créneaux ponctuels modifiés"
    messages.success(
        request,
        f"{noun}\u00a0: {describe_period(item.starts_at, item.ends_at)}, rendez-vous "
        f"{availability.of_duration(item.slot_minutes(teacher))}.",
    )
    if notified:
        messages.info(
            request,
            f"La date limite de remplacement est repoussée\u00a0: "
            f"{plural(notified, 'famille concernée est prévenue', 'familles concernées sont prévenues')} par e-mail.",
        )
    opening_warnings(request, teacher, item)
    return redirect(agenda_return(request) or main_url(teacher.pk))


@require_http_methods(ALLOWED_METHODS)
@guarded
def open_delete(request, pk):
    item = get_managed_object(request, AvailabilityException, pk, kind=Kind.OPEN)
    teacher = item.teacher
    description = describe_period(item.starts_at, item.ends_at)
    next_url = agenda_return(request)
    count = len(openings.series_members(item)) if item.series is not None else 0
    if request.method == "POST":
        check_rate(request)
        now = timeutils.now()
        if count and request.POST.get("scope") == "series":
            return series_deleted(request, item, now)
        with transaction.atomic():
            lock_teacher(teacher)
            detail = opening_snapshot(item)
            # Une autre ouverture prioritaire qui couvre les mêmes horaires s'applique ensuite : si sa date limite est
            # plus tardive, les familles « Non » concernées sont prévenues (comme pour une modification).
            ranges = [(item.starts_at, item.ends_at)]
            deadlines_before = current_deadlines(teacher.pk, ranges, now)
            AvailabilityException.objects.filter(pk=item.pk).delete()
            notified = notify_postponed_deadlines(deadlines_before, current_deadlines(teacher.pk, ranges, now))
        if notified:
            detail["families_notified"] = notified
        log(request, "availability_open_deleted", teacher=teacher.pk, opening=pk, **detail)
        noun = "Créneaux prioritaires supprimés" if item.priority else "Créneaux ponctuels supprimés"
        messages.success(request, f"{noun}\u00a0: {description}.")
        if notified:
            families = plural(notified, "famille concernée est prévenue", "familles concernées sont prévenues")
            messages.info(
                request,
                "D'autres créneaux prioritaires couvrent ces heures, avec une date limite de remplacement plus "
                f"tardive\u00a0: {families} par e-mail.",
            )
        return redirect(next_url or main_url(teacher.pk))
    points = [
        "Ces créneaux ne seront plus proposés aux familles.",
        "Les rendez-vous déjà pris sur ces créneaux ne sont pas modifiés.",
    ]
    if item.priority:
        covered = (
            AvailabilityException.objects.filter(
                teacher=teacher, kind=Kind.OPEN, priority=True, starts_at__lt=item.ends_at, ends_at__gt=item.starts_at
            )
            .exclude(pk=item.pk)
            .exists()
        )
        if covered:
            points.append(
                "Ils ne seront plus prioritaires, sauf aux heures couvertes par d'autres créneaux prioritaires\u00a0: "
                "là, ce sont les réglages de ces autres créneaux qui s'appliquent."
            )
        else:
            points.append(
                "Ils ne seront plus prioritaires\u00a0: aucun rendez-vous déjà pris ne pourra plus être remplacé."
            )
    scope_choices = []
    if count:
        others = count - 1
        scope_choices = [
            ("one", "Seulement cette date"),
            (
                "series",
                "Toute la série"
                + (
                    f" ({count}\u00a0dates à venir, celle-ci comprise)"
                    if others
                    else " (cette date est la seule à venir)"
                ),
            ),
        ]
        points.append("Les dates déjà passées de la série ne changent jamais.")
    noun = "ces créneaux prioritaires" if item.priority else "ces créneaux ponctuels"
    return page(
        request,
        "administration/availability_delete.html",
        f"Supprimer {noun}\u00a0?",
        teacher=teacher,
        lead=f"{description}, pour {teacher.display_name}.",
        points=points,
        submit_label="Supprimer" if count else f"Supprimer {noun}",
        cancel_url=next_url or main_url(teacher.pk) + opening_section(item),
        next_url=next_url,
        scope_choices=scope_choices,
    )


def series_deleted(request, item, now):
    """« Toute la série » : cette ouverture et toutes les dates à venir de sa série sont supprimées."""
    teacher = item.teacher
    try:
        outcome = openings.delete_series(item.pk, now=now)
    except openings.ItemGone as error:
        raise Http404("Créneaux introuvables.") from error
    detail = dict(opening_snapshot(item), series_count=len(outcome.items))
    if outcome.notified:
        detail["families_notified"] = outcome.notified
    log(request, "availability_open_deleted", teacher=teacher.pk, opening=item.pk, **detail)
    messages.success(
        request,
        f"Série supprimée\u00a0: {len(outcome.items)}\u00a0dates à venir. Les dates passées restent dans l'agenda.",
    )
    if outcome.notified:
        families = plural(outcome.notified, "famille concernée est prévenue", "familles concernées sont prévenues")
        messages.info(
            request,
            "D'autres créneaux prioritaires couvrent ces heures, avec une date limite de remplacement plus "
            f"tardive\u00a0: {families} par e-mail.",
        )
    return redirect(agenda_return(request) or main_url(teacher.pk))


# ---------------------------------------------------------------------------
# Fermetures : aperçu, puis confirmation
# ---------------------------------------------------------------------------


def closure_form_page(request, teacher, form):
    next_url = agenda_return(request)
    return page(
        request,
        "administration/availability_closure_form.html",
        "Fermer une période",
        "Absence, vacances, jour férié… Vous verrez les rendez-vous concernés avant de valider.",
        form=form,
        teacher=teacher,
        next_url=next_url,
        back_url=next_url or main_url(teacher.pk),
    )


def closure_initial(request):
    """Valeurs proposées : journée entière, ou le jour et les heures choisis dans l'agenda (?jour=…&debut=…&fin=…).

    &jour_fin=AAAA-MM-JJ : jour de fin, quand il n'est pas celui du début (créneau de 23:30 à minuit : fin le lendemain
    à 00:00, c'est-à-dire à la fin de la journée).
    """
    initial = {"all_day": True}
    day = timeutils.parse_iso_date(request.GET.get("jour"))
    if day is not None:
        initial["start_date"] = day
    start, end = parse_hour(request.GET.get("debut")), parse_hour(request.GET.get("fin"))
    if day is not None and start is not None and end is not None and request.GET.get("journee") != "1":
        initial.update(all_day=False, start_time=start, end_time=end)
        end_day = timeutils.parse_iso_date(request.GET.get("jour_fin"))
        if end_day is not None and end_day > day:
            initial["end_date"] = end_day
    return initial


def closure_preview_page(request, teacher, form, affected, changed=False):
    """Écran 1/2 : récapitulatif de la fermeture et rendez-vous concernés (nom de l'élève, date, heure)."""
    rows = [
        {
            "student": booking.student_name,
            "day": day_label(timeutils.to_local(booking.starts_at).date()),
            "time": f"{timeutils.format_time(booking.starts_at)}{NBSP}–{NBSP}"
            f"{timeutils.format_time(booking.ends_at)}",
        }
        for booking in affected
    ]
    return page(
        request,
        "administration/availability_closure_preview.html",
        "Vérifier la fermeture",
        "Rien n'est enregistré tant que vous n'avez pas choisi l'un des boutons de confirmation.",
        teacher=teacher,
        form=form,
        period=describe_period(form.starts_at, form.ends_at),
        reason=form.cleaned_data["reason"],
        rows=rows,
        count=len(rows),
        affected_ids=",".join(str(booking.pk) for booking in affected),
        hidden_values=form.hidden_values(),
        changed=changed,
        next_url=agenda_return(request),
        back_url=agenda_return(request) or main_url(teacher.pk) + "#fermetures",
        form_url=reverse("administration:availability_closure_add", args=[teacher.pk]),
    )


def parse_ids(text):
    """« 4,7,12 » → {4, 7, 12} (les valeurs qui ne sont pas des entiers sont ignorées)."""
    return {number for number in (parse_int(part) for part in (text or "").split(",")) if number is not None}


def confirm_closure(request, teacher, form, choice):
    """Écran 2/2 : enregistre la fermeture, avec ou sans annulation des rendez-vous concernés."""
    cancel = choice == "cancel"
    shown_ids = parse_ids(request.POST.get("affected"))
    now = timeutils.now()
    try:
        with transaction.atomic():
            # Verrou : plus aucune réservation ne peut se glisser dans la période pendant l'opération.
            lock_teacher(teacher)
            affected = future_affected(teacher.pk, form.starts_at, form.ends_at, now)
            # Si la liste n'est plus celle que l'agent a vue, on ne lui fait pas annuler d'autres rendez-vous.
            changed = cancel and {booking.pk for booking in affected} != shown_ids
            if not changed:
                closure, cancelled = create_closure(
                    teacher_id=teacher.pk,
                    starts_at=form.starts_at,
                    ends_at=form.ends_at,
                    reason=form.cleaned_data["reason"],
                    actor=Actor.staff(request.user),
                    cancel_bookings=cancel,
                    now=now,
                )
    except BookingError as error:
        # La transaction est annulée : ni fermeture, ni annulation, ni e-mail.
        messages.error(request, f"La fermeture n'a pas pu être enregistrée, rien n'a été modifié. {error.message}")
        return redirect(agenda_return(request) or main_url(teacher.pk))
    if changed:
        return closure_preview_page(request, teacher, form, affected, changed=True)

    log(
        request,
        "availability_closure_created",
        teacher=teacher.pk,
        closure=closure.pk,
        starts_at=closure.starts_at.isoformat(),
        ends_at=closure.ends_at.isoformat(),
        cancel_bookings=cancel,
        cancelled=len(cancelled),
    )
    if cancel and cancelled:
        count = plural(len(cancelled), "rendez-vous annulé", "rendez-vous annulés")
        text = f"La fermeture est enregistrée. {count}\u00a0: chaque famille concernée reçoit un e-mail."
    elif cancel:
        text = "La fermeture est enregistrée. Aucun rendez-vous n'était concerné\u00a0: aucune annulation."
    elif affected:
        text = (
            "La fermeture est enregistrée. Aucun rendez-vous n'a été annulé\u00a0: "
            f"{plural(len(affected), 'rendez-vous existant reste', 'rendez-vous existants restent')} en place."
        )
    else:
        text = "La fermeture est enregistrée. Aucun rendez-vous n'était concerné."
    messages.success(request, text)
    # Fermeture ajoutée depuis l'agenda (un créneau, une journée) : retour à l'agenda.
    return redirect(agenda_return(request) or main_url(teacher.pk))


@require_http_methods(ALLOWED_METHODS)
@guarded
def closure_add(request, teacher_id):
    """Ajouter une fermeture. Le POST fonctionne en deux temps :

    1. le formulaire est envoyé (sans « choice ») → on affiche l'aperçu des rendez-vous concernés ;
    2. l'aperçu renvoie les mêmes valeurs (champs cachés, revalidées) avec choice = « keep » ou « cancel »
       → seulement alors la fermeture est enregistrée. Avec choice = « edit », on revient au formulaire.
    """
    teacher = get_managed_teacher(request, teacher_id)
    if request.method != "POST":
        # « Journée entière » est le cas le plus courant : on la coche d'office (les heures sont alors masquées),
        # sauf pour un créneau choisi dans l'agenda (jour et heures déjà remplis).
        return closure_form_page(request, teacher, ClosureForm(initial=closure_initial(request)))

    check_rate(request)
    form = ClosureForm(request.POST)
    if not form.is_valid():
        return closure_form_page(request, teacher, form)
    choice = request.POST.get("choice", "")
    if choice == "edit":
        return closure_form_page(request, teacher, form)
    if choice in ("keep", "cancel"):
        return confirm_closure(request, teacher, form, choice)
    affected = future_affected(teacher.pk, form.starts_at, form.ends_at, timeutils.now())
    return closure_preview_page(request, teacher, form, affected)


@require_http_methods(ALLOWED_METHODS)
@guarded
def closure_delete(request, pk):
    """« Rouvrir » une fermeture : elle est supprimée, toute sa période peut de nouveau être réservée."""
    item = get_managed_object(request, AvailabilityException, pk, kind=Kind.CLOSED)
    teacher = item.teacher
    description = describe_period(item.starts_at, item.ends_at)
    next_url = agenda_return(request)
    if request.method == "POST":
        check_rate(request)
        detail = {"starts_at": item.starts_at.isoformat(), "ends_at": item.ends_at.isoformat()}
        item.delete()
        log(request, "availability_closure_deleted", teacher=teacher.pk, closure=pk, **detail)
        messages.success(
            request,
            f"Période rouverte\u00a0: {description}. Les créneaux de cette période peuvent de nouveau être "
            "réservés. Les rendez-vous déjà annulés ne sont pas rétablis.",
        )
        return redirect(next_url or main_url(teacher.pk))
    return page(
        request,
        "administration/availability_delete.html",
        "Rouvrir cette période\u00a0?",
        teacher=teacher,
        lead=f"{description}, pour {teacher.display_name}.",
        points=[
            deleted_closure_text(item),
            "Rouvrir ne rétablit PAS les rendez-vous qui ont été annulés lors de la fermeture\u00a0: les familles ne "
            "sont pas prévenues et devront réserver à nouveau.",
        ],
        submit_label="Rouvrir",
        submit_safe=True,
        cancel_url=next_url or main_url(teacher.pk) + "#fermetures",
        next_url=next_url,
    )


def reopen_problem(item, starts_at, ends_at, now):
    """Pourquoi la partie [starts_at, ends_at) de la fermeture `item` ne peut pas être rouverte ("" : elle le peut)."""
    if starts_at is None or ends_at is None or to_utc(ends_at) <= to_utc(starts_at):
        return "Ce créneau n'est plus valable. Rouvrez-le de nouveau depuis l'agenda."
    if to_utc(ends_at) <= to_utc(item.starts_at) or to_utc(item.ends_at) <= to_utc(starts_at):
        return "Ce créneau n'est pas dans cette fermeture\u00a0: rien n'a été modifié."
    if to_utc(min(ends_at, item.ends_at, key=to_utc)) <= now:
        return "Ce créneau est déjà passé\u00a0: rien n'a été modifié."
    return ""


@require_http_methods(ALLOWED_METHODS)
@guarded
def closure_reopen(request, pk):
    """Rouvrir une partie d'une fermeture (un créneau, depuis l'agenda) ; le reste de la fermeture est gardé.

    ?debut=<instant ISO>&fin=<instant ISO> (limités à la fermeture). GET : page de confirmation, sans effet. POST :
    sous le verrou du professeur (comme toute modification du planning), la fermeture relue est raccourcie, coupée en
    deux, ou supprimée si rien ne reste. Les rendez-vous annulés à la création de la fermeture ne sont pas rétablis.
    """
    item = get_managed_object(request, AvailabilityException, pk, kind=Kind.CLOSED)
    teacher = item.teacher
    next_url = agenda_return(request)
    back = next_url or main_url(teacher.pk)
    source = request.POST if request.method == "POST" else request.GET
    wanted_start = timeutils.parse_iso_datetime(source.get("debut"))
    wanted_end = timeutils.parse_iso_datetime(source.get("fin"))
    now = timeutils.now()
    problem = reopen_problem(item, wanted_start, wanted_end, now)
    if problem:
        messages.error(request, problem)
        return redirect(back)
    if request.method != "POST":
        starts_at, ends_at = max(wanted_start, item.starts_at, key=to_utc), min(wanted_end, item.ends_at, key=to_utc)
        points = [reopened_text(teacher, starts_at, ends_at, closure_pk=item.pk)]
        if to_utc(item.starts_at) < to_utc(starts_at) or to_utc(ends_at) < to_utc(item.ends_at):
            points.append(
                "Le reste de la fermeture est gardé. Fermeture actuelle\u00a0: "
                f"{period_in_sentence(item.starts_at, item.ends_at)}."
            )
        points.append("Les rendez-vous annulés à la création de la fermeture ne sont pas rétablis.")
        return page(
            request,
            "administration/availability_delete.html",
            "Rouvrir ce créneau\u00a0?",
            teacher=teacher,
            lead=f"{describe_period(starts_at, ends_at)}, pour {teacher.display_name}.",
            points=points,
            submit_label="Rouvrir ce créneau",
            submit_safe=True,
            cancel_url=back,
            next_url=next_url,
            hidden_values=[("debut", source.get("debut")), ("fin", source.get("fin"))],
        )
    check_rate(request)
    with transaction.atomic():
        # Verrou du professeur, puis la fermeture relue : un collègue a pu la modifier ou la supprimer entre-temps.
        lock_teacher(teacher)
        item = AvailabilityException.objects.filter(pk=item.pk, kind=Kind.CLOSED).first()
        if item is None:
            raise Http404("Fermeture introuvable.")
        problem = reopen_problem(item, wanted_start, wanted_end, now)
        if not problem:
            before = {"starts_at": journal_moment(item.starts_at), "ends_at": journal_moment(item.ends_at)}
            starts_at = max(wanted_start, item.starts_at, key=to_utc)
            ends_at = min(wanted_end, item.ends_at, key=to_utc)
            pieces = []
            if to_utc(item.starts_at) < to_utc(starts_at):
                pieces.append((item.starts_at, starts_at))
            if to_utc(ends_at) < to_utc(item.ends_at):
                pieces.append((ends_at, item.ends_at))
            if not pieces:
                item.delete()
            else:
                item.starts_at, item.ends_at = pieces[0]
                item.save(update_fields=["starts_at", "ends_at"])
                if len(pieces) == 2:
                    AvailabilityException.objects.create(
                        teacher=teacher,
                        kind=Kind.CLOSED,
                        starts_at=pieces[1][0],
                        ends_at=pieces[1][1],
                        reason=item.reason,
                        created_by=request.user,
                        # La seconde partie garde la catégorie et la couleur de la fermeture coupée en deux.
                        category_id=item.category_id,
                        color=item.color,
                        # Et sa fermeture de l'établissement (MET-02) : « Rouvrir pour tous » retire les deux parties.
                        school_closure=item.school_closure,
                    )
    if problem:
        messages.error(request, problem)
        return redirect(back)
    log(
        request,
        "availability_closure_reopened",
        teacher=teacher.pk,
        closure=pk,
        starts_at=journal_moment(starts_at),
        ends_at=journal_moment(ends_at),
        before=before,
        closures_kept=len(pieces),
    )
    kept = " Le reste de la fermeture est gardé." if pieces else ""
    messages.success(
        request,
        f"Créneau rouvert\u00a0: {describe_period(starts_at, ends_at)}. "
        f"{reopened_text(teacher, starts_at, ends_at, closure_pk=pk)}"
        f"{kept}",
    )
    return redirect(back)


def deleted_closure_text(item):
    """Ce que deviennent les créneaux d'une fermeture rouverte : de nouveau réservables, sauf ceux qu'occupent encore
    des rendez-vous gardés ou des créneaux personnels qui bloquent les réservations, ou que couvrent d'autres
    fermetures (même calcul que reopened_text, sur toute la période)."""
    obstacles = availability.reopen_obstacles(item.teacher_id, item.starts_at, item.ends_at, closure_pk=item.pk)
    others = obstacles.closures
    other = period_in_sentence(others[0].starts_at, others[0].ends_at) if others else ""
    if obstacles.covered:
        if len(others) == 1:
            return (
                f"Une autre fermeture couvre aussi toute cette période ({other})\u00a0: ses créneaux resteront fermés "
                "tant qu'elle n'est pas rouverte aussi."
            )
        return (
            "D'autres fermetures couvrent aussi toute cette période\u00a0: ses créneaux resteront fermés tant "
            "qu'elles ne sont pas rouvertes aussi."
        )
    kept = []
    if obstacles.bookings == 1:
        kept.append("le créneau du rendez-vous déjà pris (il est gardé)")
    elif obstacles.bookings:
        kept.append(f"les créneaux des {obstacles.bookings}\u00a0rendez-vous déjà pris (ils sont gardés)")
    if obstacles.personal_blocks == 1:
        kept.append("les heures du créneau personnel qui bloque les réservations")
    elif obstacles.personal_blocks:
        kept.append(
            f"les heures des {obstacles.personal_blocks}\u00a0créneaux personnels qui bloquent les réservations"
        )
    if len(others) == 1:
        kept.append(f"les heures que couvre aussi une autre fermeture ({other})")
    elif others:
        kept.append("les heures que couvrent aussi d'autres fermetures")
    text = "Les créneaux de cette période pourront de nouveau être réservés par les familles"
    if not kept:
        return f"{text}."
    joined = kept[0] if len(kept) == 1 else f"{', '.join(kept[:-1])} et {kept[-1]}"
    return f"{text}, sauf {joined}."


def reopened_text(teacher, starts_at, ends_at, closure_pk=None):
    """Ce que devient un créneau rouvert : proposé aux familles, sauf si une autre fermeture le couvre encore, ou si un
    rendez-vous gardé ou un créneau personnel qui bloque les réservations l'occupe (la confirmation et le message le
    disent, au lieu de promettre). `closure_pk` : la fermeture qu'on rouvre, mise à part. Même calcul que la fenêtre
    « Que voulez-vous faire ? » de l'agenda (core.services.availability.reopen_obstacles)."""
    obstacles = availability.reopen_obstacles(teacher.pk, starts_at, ends_at, closure_pk=closure_pk)
    if len(obstacles.closures) == 1:
        other = period_in_sentence(obstacles.closures[0].starts_at, obstacles.closures[0].ends_at)
        return (
            f"Une autre fermeture couvre aussi ce créneau ({other})\u00a0: il ne sera proposé aux familles qu'une fois "
            "celle-ci rouverte aussi."
        )
    if obstacles.closures:
        return (
            "D'autres fermetures couvrent aussi ce créneau\u00a0: il ne sera proposé aux familles qu'une fois "
            "celles-ci rouvertes aussi."
        )
    if obstacles.bookings:
        return (
            "Un rendez-vous occupe ce créneau\u00a0: il est gardé, et le créneau ne sera proposé aux familles que si "
            "ce rendez-vous est annulé ou déplacé."
        )
    if obstacles.personal_blocks:
        return (
            "Un créneau personnel qui bloque les réservations occupe ce créneau\u00a0: il ne sera proposé aux familles "
            "qu'une fois ce créneau personnel supprimé, ou modifié pour ne plus bloquer."
        )
    return "Ce créneau sera de nouveau proposé aux familles, s'il fait partie des horaires du professeur."
