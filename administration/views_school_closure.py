"""Fermeture de l'établissement : une période, ou des jours fériés, fermés pour TOUS les professeurs (MET-02).

Mêmes règles que les autres pages de la rubrique « Disponibilités » (administration/views_availability.py) :
- réservé aux agents qui modifient les disponibilités de TOUS les professeurs (une fermeture de l'établissement les
  touche tous) : contrôle fait ici, à chaque requête ; sinon « 403 Interdit » ;
- en deux temps : aperçu des rendez-vous concernés (tous professeurs), puis confirmation avec un choix explicite (les
  garder, ou les annuler en prévenant les familles) ; seul le nom de l'élève, le professeur, la date et l'heure sont
  montrés, jamais les coordonnées des familles ;
- annuler les rendez-vous de la période demande en plus le droit « Annulation en masse », avec les mêmes plafonds
  horaires ; sans ce droit, la fermeture reste possible, sans toucher aux rendez-vous ;
- POST seulement pour modifier, limitation de débit, journal de sécurité.
Le travail lui-même est fait par core/services/school_closure.py.
"""

import secrets

from django.contrib import messages
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_safe

from administration.forms_availability import ClosureForm, HolidaysForm, plural
from administration.views_availability import (
    ALLOWED_METHODS,
    NBSP,
    Refused,
    can_close_school,
    check_rate,
    day_label,
    describe_period,
    guarded,
    log,
    page,
    parse_ids,
    refuse,
)
from core import permissions, timeutils
from core.models import BulkCancellation, Teacher
from core.services import bulk_limits, school_closure
from core.services.booking import Actor, BookingError

SCHOOL_REFUSED = (
    "La fermeture de l'établissement s'applique à tous les professeurs\u00a0: elle est réservée aux agents qui "
    "modifient les disponibilités de tous les professeurs. Vous pouvez fermer une période pour chacun des professeurs "
    "que vous gérez depuis la page Disponibilités."
)

CANCEL_REFUSED = (
    "Votre profil ne permet pas d'annuler plusieurs rendez-vous en une fois. Fermez sans toucher aux rendez-vous "
    "existants, ou demandez ce droit à un administrateur."
)


def can_cancel_for_school(user):
    """Annuler aussi les rendez-vous de la période : droit « Annulation en masse », pour tous les professeurs."""
    return permissions.can_bulk_cancel(user) and set(
        Teacher.objects.values_list("pk", flat=True)
    ) <= permissions.managed_teacher_ids(user)


def check_school_rights(request):
    if not can_close_school(request.user):
        refuse(request, SCHOOL_REFUSED, school_closure=True)


def index_url():
    return reverse("administration:availability_school")


def periods_of(items):
    return [school_closure.Period(start, end, reason) for start, end, reason in items]


# ---------------------------------------------------------------------------
# Liste des fermetures de l'établissement
# ---------------------------------------------------------------------------


@require_safe
@guarded
def school_closures(request):
    check_school_rights(request)
    total = Teacher.objects.count()
    rows = [
        {
            "period": describe_period(group.starts_at, group.ends_at),
            "reason": group.reason,
            "teachers": group.teachers,
            "missing": max(total - group.teachers, 0),
            "reopen_url": reverse("administration:availability_school_reopen", args=[group.key]),
        }
        for group in school_closure.upcoming_groups()
    ]
    return page(
        request,
        "administration/availability_school.html",
        "Fermetures de l'établissement",
        "Jours fériés, vacances, fermeture exceptionnelle\u00a0: une seule saisie pour tous les professeurs.",
        rows=rows,
        total=total,
        add_url=reverse("administration:availability_school_add"),
        holidays_url=reverse("administration:availability_school_holidays"),
        back_url=reverse("administration:availability"),
    )


# ---------------------------------------------------------------------------
# Aperçu puis confirmation (commun à « une période » et à « jours fériés »)
# ---------------------------------------------------------------------------


def preview_page(request, form, periods, form_url, affected, changed=False):
    rows = [
        {
            "student": booking.student_name,
            "teacher": booking.teacher.display_name,
            "day": day_label(timeutils.to_local(booking.starts_at).date()),
            "time": f"{timeutils.format_time(booking.starts_at)}{NBSP}–{NBSP}{timeutils.format_time(booking.ends_at)}",
        }
        for booking in affected
    ]
    teacher_ids = list(Teacher.objects.order_by("pk").values_list("pk", flat=True))
    return page(
        request,
        "administration/availability_school_preview.html",
        "Vérifier la fermeture de l'établissement",
        "Rien n'est enregistré tant que vous n'avez pas choisi l'un des boutons de confirmation.",
        periods=[
            {"period": describe_period(period.starts_at, period.ends_at), "reason": period.reason} for period in periods
        ],
        teachers=len(teacher_ids),
        teacher_ids=",".join(str(pk) for pk in teacher_ids),
        rows=rows,
        count=len(rows),
        too_many=len(rows) > school_closure.MAX_CANCELLATIONS,
        max_cancellations=school_closure.MAX_CANCELLATIONS,
        can_cancel=can_cancel_for_school(request.user),
        affected_ids=",".join(str(booking.pk) for booking in affected),
        hidden_values=form.hidden_values(),
        changed=changed,
        form_url=form_url,
        back_url=index_url(),
    )


def check_hourly_limits(request, count):
    """Mêmes plafonds horaires que « Annulation en masse » (core/services/bulk_limits.py) : refus 429 au-delà."""
    if bulk_limits.refusal(request.user, count, notify=True, now=timeutils.now()) is not None:
        refuse_hourly_limits(request, count)


def refuse_hourly_limits(request, count):
    log(request, "staff_rate_limited", scope="bulk_hourly", requested=count)
    raise Refused(
        429,
        "Trop d'annulations en peu de temps",
        f"Par sécurité, au plus {bulk_limits.HOURLY_FAMILY_EMAILS} familles peuvent être prévenues par heure par les "
        f"annulations en masse d'un même agent, et {bulk_limits.HOURLY_CANCELLATIONS} rendez-vous annulés. Rien n'a "
        "été modifié\u00a0: fermez sans toucher aux rendez-vous existants, ou réessayez plus tard.",
        retry_after=3600,
    )


def record_bulk_cancellation(request, periods, requested, cancelled):
    """Trace de l'opération, comptée dans les plafonds horaires comme une annulation en masse."""
    now = timeutils.now()
    BulkCancellation.objects.create(
        key=secrets.token_urlsafe(24),
        created_by=request.user,
        finished_at=now,
        criteria=[
            f"Fermeture de l'établissement\u00a0: {describe_period(period.starts_at, period.ends_at)}"
            for period in periods
        ],
        reason=(periods[0].reason or school_closure.DEFAULT_REASON)[:300],
        notify_family=True,
        requested=requested,
        cancelled_ids=[booking.pk for booking in cancelled],
        skipped=max(requested - len(cancelled), 0),
    )


def preview_or_confirm(request, form, periods, form_url, form_page):
    choice = request.POST.get("choice", "")
    if choice == "edit":
        return form_page(form)
    if choice not in ("keep", "cancel"):
        return preview_page(request, form, periods, form_url, school_closure.affected_bookings(periods))
    cancel = choice == "cancel"
    shown_ids = parse_ids(request.POST.get("affected"))
    if cancel:
        if not can_cancel_for_school(request.user):
            refuse(request, CANCEL_REFUSED, action="bulk_cancel")
        check_hourly_limits(request, len(school_closure.affected_bookings(periods)))
    over_limit = False
    try:
        with transaction.atomic():
            result = school_closure.close_school(
                periods,
                actor=Actor.staff(request.user),
                cancel_bookings=cancel,
                shown_ids=shown_ids,
                shown_teacher_ids=parse_ids(request.POST.get("teachers")),
            )
            if result.cancelled:
                # Relu professeurs verrouillés : deux fermetures envoyées en même temps ne dépassent pas les plafonds.
                over_limit = bulk_limits.refusal(request.user, len(result.cancelled), True, timeutils.now()) is not None
                record_bulk_cancellation(request, periods, len(shown_ids), result.cancelled)
                transaction.set_rollback(over_limit)
    except BookingError as error:
        # La transaction est annulée : ni fermeture, ni annulation, ni e-mail.
        messages.error(request, f"La fermeture n'a pas pu être enregistrée, rien n'a été modifié. {error.message}")
        return redirect(index_url())
    if over_limit:
        refuse_hourly_limits(request, len(result.cancelled))
    if result.changed:
        return preview_page(request, form, periods, form_url, result.affected, changed=True)
    log(
        request,
        "availability_school_closure_created",
        periods=len(periods),
        starts_at=min(period.starts_at for period in periods).isoformat(),
        ends_at=max(period.ends_at for period in periods).isoformat(),
        created=result.created,
        already_closed=result.already_closed,
        cancel_bookings=cancel,
        cancelled=len(result.cancelled),
    )
    text = "La fermeture de l'établissement est enregistrée"
    if result.already_closed:
        kept = plural(result.already_closed, "fermeture déjà en place gardée", "fermetures déjà en place gardées")
        text += f" ({kept})"
    text += "."
    if cancel and result.cancelled:
        count = plural(len(result.cancelled), "rendez-vous annulé", "rendez-vous annulés")
        text += f" {count}{NBSP}: chaque famille concernée reçoit un e-mail."
    elif result.affected and not cancel:
        text += (
            " Aucun rendez-vous n'a été annulé\u00a0: "
            f"{plural(len(result.affected), 'rendez-vous existant reste', 'rendez-vous existants restent')} en place."
        )
    messages.success(request, text)
    return redirect(index_url())


# ---------------------------------------------------------------------------
# Fermer une période pour tous les professeurs
# ---------------------------------------------------------------------------


def closure_form_page(request, form):
    return page(
        request,
        "administration/availability_school_form.html",
        "Fermer l'établissement",
        "Une période fermée pour tous les professeurs. Vous verrez les rendez-vous concernés avant de valider.",
        form=form,
        back_url=index_url(),
    )


@require_http_methods(ALLOWED_METHODS)
@guarded
def school_closure_add(request):
    check_school_rights(request)
    if request.method != "POST":
        return closure_form_page(request, ClosureForm(initial={"all_day": True}))
    check_rate(request)
    form = ClosureForm(request.POST)
    if not form.is_valid():
        return closure_form_page(request, form)
    periods = periods_of([(form.starts_at, form.ends_at, form.cleaned_data["reason"])])
    return preview_or_confirm(
        request,
        form,
        periods,
        reverse("administration:availability_school_add"),
        lambda current: closure_form_page(request, current),
    )


# ---------------------------------------------------------------------------
# Jours fériés
# ---------------------------------------------------------------------------


def holidays_form_page(request, form):
    return page(
        request,
        "administration/availability_school_holidays.html",
        "Fermer les jours fériés",
        "Jours fériés français des 12 prochains mois, calculés par l'application (Pâques, Ascension, Pentecôte "
        "compris). Chaque jour coché est fermé toute la journée pour tous les professeurs.",
        form=form,
        back_url=index_url(),
    )


def holidays_form(data=None):
    today = timeutils.local_today()
    probe = HolidaysForm(today=today)
    already = school_closure.closed_days([day for day, _name in probe.holidays])
    return HolidaysForm(data, today=today, already=already)


@require_http_methods(ALLOWED_METHODS)
@guarded
def school_holidays(request):
    check_school_rights(request)
    if request.method != "POST":
        return holidays_form_page(request, holidays_form())
    check_rate(request)
    form = holidays_form(request.POST)
    if not form.is_valid():
        return holidays_form_page(request, form)
    return preview_or_confirm(
        request,
        form,
        periods_of(form.periods()),
        reverse("administration:availability_school_holidays"),
        lambda current: holidays_form_page(request, current),
    )


# ---------------------------------------------------------------------------
# Rouvrir pour tous les professeurs
# ---------------------------------------------------------------------------


@require_http_methods(ALLOWED_METHODS)
@guarded
def school_closure_reopen(request, key):
    check_school_rights(request)
    closures = school_closure.closures_of(key)
    group = next((item for item in school_closure.upcoming_groups() if item.key == key), None)
    if group is None:
        raise Http404("Fermeture de l'établissement introuvable.")
    description = describe_period(group.starts_at, group.ends_at)
    if request.method == "POST":
        check_rate(request)
        now = timeutils.now()
        with transaction.atomic():
            # La partie déjà passée d'une fermeture commencée reste fermée (historique de l'agenda) : la fermeture
            # finit maintenant ; une fermeture pas encore commencée est retirée.
            shortened = closures.filter(starts_at__lt=now, ends_at__gt=now).update(ends_at=now)
            count, _detail = closures.filter(starts_at__gte=now).delete()
        log(
            request,
            "availability_school_closure_reopened",
            school_closure=str(key),
            starts_at=group.starts_at.isoformat(),
            ends_at=group.ends_at.isoformat(),
            deleted=count,
            shortened=shortened,
        )
        messages.success(
            request,
            f"Période rouverte pour tous les professeurs{NBSP}: {description}. Les rendez-vous déjà annulés ne sont "
            "pas rétablis.",
        )
        return redirect(index_url())
    return page(
        request,
        "administration/availability_delete.html",
        "Rouvrir pour tous les professeurs\u00a0?",
        lead=f"{description}{f' — {group.reason}' if group.reason else ''}.",
        points=[
            f"La fermeture est retirée chez les {plural(group.teachers, 'professeur', 'professeurs')} qu'elle "
            "concerne\u00a0: leurs horaires habituels sont de nouveau proposés pendant cette période (une fermeture "
            "déjà commencée s'arrête maintenant). Les fermetures saisies pour un seul professeur ne sont pas "
            "touchées.",
            "Rouvrir ne rétablit PAS les rendez-vous qui ont été annulés lors de la fermeture\u00a0: les familles ne "
            "sont pas prévenues et devront réserver à nouveau.",
        ],
        submit_label="Rouvrir pour tous",
        submit_safe=True,
        cancel_url=index_url(),
    )
