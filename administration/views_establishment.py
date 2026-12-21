"""Fermeture de l'établissement : une même fermeture pour TOUS les professeurs en une fois (audit MET-02).

Avant, un jour férié ou des vacances se fermaient professeur par professeur (page Disponibilités de chacun). Ici,
l'agent saisit la période une seule fois ; il voit les rendez-vous concernés de tous les professeurs, puis confirme avec
le même choix qu'une fermeture ordinaire (garder les rendez-vous, ou les annuler en prévenant les familles).

Choix de conception : aucune table nouvelle. La confirmation crée une fermeture ordinaire (AvailabilityException de
sorte CLOSED) pour chaque professeur, dans UNE transaction : le calcul des créneaux, l'agenda, la page Disponibilités
et « Rouvrir » (pour un professeur qui assure malgré tout ses cours) fonctionnent sans changement. Un professeur déjà
fermé sur toute la période n'en reçoit pas une seconde.

Mêmes règles que views_availability : réservé à l'agent qui modifie les disponibilités de CHAQUE professeur
(core.permissions.can_close_establishment) ; POST seulement pour enregistrer, avec aperçu d'abord ; débit limité ;
journal de sécurité ; aucune coordonnée des familles dans les gabarits (nom de l'élève, date, heure, professeur).
Des jours fériés (core.services.holidays) sont proposés pour pré-remplir la date et le motif.
"""

import datetime as dt
from urllib.parse import urlencode

from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from administration.forms_availability import ClosureForm, plural
from administration.views_availability import (
    ALLOWED_METHODS,
    NBSP,
    Kind,
    check_rate,
    closure_initial,
    day_label,
    describe_period,
    guarded,
    log,
    page,
    parse_ids,
    refuse,
)
from core import permissions, timeutils
from core.models import AvailabilityException, Booking, Teacher
from core.services import holidays
from core.services.booking import Actor, BookingError, cancel_in_period, create_closure

# Motif des e-mails d'annulation quand l'agent n'en a saisi aucun (une fermeture d'un professeur dit « Absence du
# professeur », qui serait faux ici).
DEFAULT_REASON = "Fermeture de l'établissement"
# Jours fériés proposés : ceux des douze prochains mois.
HOLIDAY_DAYS_AHEAD = 366
# Annulations faites ici au plus, en une fois. Au-delà, l'opération (une transaction, un e-mail par rendez-vous)
# risquerait de dépasser le délai d'une page (30 s) en bloquant les réservations de tous les professeurs : l'agent ferme
# sans annuler, puis passe par « Annulation en masse » (lots, plafonds horaires, un récapitulatif par
# professeur).
MAX_CANCELLATIONS = 100


def check_right(request):
    if not permissions.can_close_establishment(request.user):
        refuse(
            request,
            "Fermer l'établissement demande de pouvoir modifier les disponibilités de tous les professeurs. Fermez "
            "plutôt la période professeur par professeur, depuis la page Disponibilités, ou demandez ce droit à un "
            "administrateur.",
            scope="establishment",
        )


def back_url():
    return reverse("administration:availability")


def already_closed_ids(starts_at, ends_at):
    """Professeurs dont une fermeture couvre déjà toute la période : {identifiant}."""
    return set(
        AvailabilityException.objects.filter(kind=Kind.CLOSED, starts_at__lte=starts_at, ends_at__gte=ends_at)
        .values_list("teacher_id", flat=True)
    )


def affected_bookings(starts_at, ends_at, now):
    """Rendez-vous à venir (confirmés ou en attente de confirmation) de tous les professeurs pendant la période."""
    return list(
        Booking.objects.select_related("teacher")
        .filter(
            status__in=Booking.UPCOMING_STATUSES,
            starts_at__lt=ends_at,
            ends_at__gt=starts_at,
            starts_at__gt=now,
        )
        .order_by("starts_at", "teacher__display_name", "pk")
    )


def holiday_choices(now):
    """Jours fériés des douze prochains mois : [{label, url, closed}] (closed : tous les professeurs déjà fermés)."""
    today = timeutils.local_today(now)
    teacher_count = Teacher.objects.count()
    choices = []
    form_url = reverse("administration:establishment_closure")
    for day, name in holidays.upcoming_holidays(today, today + dt.timedelta(days=HOLIDAY_DAYS_AHEAD)):
        starts_at, ends_at = timeutils.day_bounds(day)
        closed = teacher_count > 0 and len(already_closed_ids(starts_at, ends_at)) >= teacher_count
        url = f"{form_url}?{urlencode({'jour': day.isoformat(), 'motif': name})}"
        choices.append({"label": f"{name}{NBSP}: {day_label(day)}", "url": url, "closed": closed})
    return choices


def initial_values(request):
    initial = closure_initial(request)
    reason = " ".join((request.GET.get("motif") or "").split())[:200]
    if reason:
        initial["reason"] = reason
    return initial


def form_page(request, form):
    return page(
        request,
        "administration/establishment_closure_form.html",
        "Fermer l'établissement",
        "Jour férié, vacances, fermeture exceptionnelle\u00a0: une seule saisie pour tous les professeurs. Vous verrez "
        "les rendez-vous concernés avant de valider.",
        form=form,
        holidays=holiday_choices(timeutils.now()),
        teacher_count=Teacher.objects.count(),
        back_url=back_url(),
    )


def preview_page(request, form, affected, changed=False):
    """Écran 1/2 : récapitulatif, professeurs concernés et rendez-vous concernés de tous les professeurs."""
    closed = already_closed_ids(form.starts_at, form.ends_at)
    teachers = list(Teacher.objects.order_by("display_name"))
    rows = [
        {
            "teacher": booking.teacher.display_name,
            "student": booking.student_name,
            "day": day_label(timeutils.to_local(booking.starts_at).date()),
            "time": f"{timeutils.format_time(booking.starts_at)}{NBSP}–{NBSP}{timeutils.format_time(booking.ends_at)}",
        }
        for booking in affected
    ]
    return page(
        request,
        "administration/establishment_closure_preview.html",
        "Vérifier la fermeture de l'établissement",
        "Rien n'est enregistré tant que vous n'avez pas choisi l'un des boutons de confirmation.",
        form=form,
        period=describe_period(form.starts_at, form.ends_at),
        reason=form.cleaned_data["reason"],
        to_close=[teacher.display_name for teacher in teachers if teacher.pk not in closed],
        already_closed=[teacher.display_name for teacher in teachers if teacher.pk in closed],
        rows=rows,
        count=len(rows),
        too_many=len(rows) > MAX_CANCELLATIONS,
        max_cancellations=MAX_CANCELLATIONS,
        affected_ids=",".join(str(booking.pk) for booking in affected),
        teacher_ids=",".join(str(teacher.pk) for teacher in teachers),
        hidden_values=form.hidden_values(),
        changed=changed,
        default_reason=DEFAULT_REASON,
        back_url=back_url(),
        form_url=reverse("administration:establishment_closure"),
    )


def confirm(request, form, choice):
    """Écran 2/2 : une fermeture par professeur (sauf ceux déjà fermés), avec ou sans annulation, en une transaction."""
    cancel = choice == "cancel"
    shown_ids = parse_ids(request.POST.get("affected"))
    shown_teachers = parse_ids(request.POST.get("teachers"))
    reason = form.cleaned_data["reason"]
    now = timeutils.now()
    created, cancelled = [], []
    try:
        with transaction.atomic():
            # Verrou de TOUS les professeurs, toujours dans le même ordre (pas d'interblocage entre deux fermetures) :
            # aucune réservation ne peut se glisser dans la période pendant l'opération (voir lock_teacher).
            teachers = list(Teacher.objects.select_for_update().order_by("pk"))
            affected = affected_bookings(form.starts_at, form.ends_at, now)
            # Si la liste n'est plus celle que l'agent a vue, on ne lui fait pas annuler d'autres rendez-vous.
            changed = cancel and {booking.pk for booking in affected} != shown_ids
            # Professeur ajouté depuis l'aperçu, ou droits de l'agent changés : la liste montrée n'est plus la bonne, on
            # ne ferme pas d'office un professeur que l'agent n'a pas vu (ou ne gère plus).
            teacher_ids = {teacher.pk for teacher in teachers}
            changed = changed or teacher_ids != shown_teachers
            changed = changed or not teacher_ids <= permissions.availability_teacher_ids(request.user)
            if cancel and len(affected) > MAX_CANCELLATIONS:
                changed = True
            if not changed:
                closed = already_closed_ids(form.starts_at, form.ends_at)
                actor = Actor.staff(request.user)
                for teacher in teachers:
                    if teacher.pk in closed:
                        if cancel:
                            # Déjà fermé : pas de seconde fermeture, mais les rendez-vous qui y restent sont annulés
                            # comme ceux des autres professeurs (l'agent les a vus dans l'aperçu).
                            cancelled.extend(
                                cancel_in_period(
                                    teacher_id=teacher.pk,
                                    starts_at=form.starts_at,
                                    ends_at=form.ends_at,
                                    reason=reason or DEFAULT_REASON,
                                    actor=actor,
                                    now=now,
                                )
                            )
                        continue
                    closure, gone = create_closure(
                        teacher_id=teacher.pk,
                        starts_at=form.starts_at,
                        ends_at=form.ends_at,
                        reason=reason,
                        actor=actor,
                        cancel_bookings=cancel,
                        now=now,
                        default_reason=DEFAULT_REASON,
                    )
                    created.append(closure)
                    cancelled.extend(gone)
    except BookingError as error:
        # La transaction est annulée : ni fermeture, ni annulation, ni e-mail.
        messages.error(request, f"La fermeture n'a pas pu être enregistrée, rien n'a été modifié. {error.message}")
        return redirect(back_url())
    if changed:
        return preview_page(request, form, affected, changed=True)

    log(
        request,
        "availability_establishment_closed",
        closures=[closure.pk for closure in created],
        starts_at=form.starts_at.isoformat(),
        ends_at=form.ends_at.isoformat(),
        cancel_bookings=cancel,
        cancelled=len(cancelled),
    )
    closed_text = plural(len(created), "professeur fermé", "professeurs fermés")
    if cancel and cancelled:
        count = plural(len(cancelled), "rendez-vous annulé", "rendez-vous annulés")
        text = f"L'établissement est fermé ({closed_text}). {count}\u00a0: chaque famille concernée reçoit un e-mail."
    elif affected and not cancel:
        kept = plural(len(affected), "rendez-vous existant reste", "rendez-vous existants restent")
        text = f"L'établissement est fermé ({closed_text}). Aucun rendez-vous n'a été annulé\u00a0: {kept} en place."
    else:
        text = f"L'établissement est fermé ({closed_text}). Aucun rendez-vous n'était concerné."
    messages.success(request, text)
    return redirect(back_url())


@require_http_methods(ALLOWED_METHODS)
@guarded
def establishment_closure(request):
    """Fermer l'établissement. Même déroulement en deux temps qu'une fermeture (views_availability.closure_add)."""
    check_right(request)
    if request.method != "POST":
        return form_page(request, ClosureForm(initial=initial_values(request)))

    check_rate(request)
    form = ClosureForm(request.POST)
    if not form.is_valid():
        return form_page(request, form)
    choice = request.POST.get("choice", "")
    if choice == "edit":
        return form_page(request, form)
    if choice in ("keep", "cancel"):
        return confirm(request, form, choice)
    return preview_page(request, form, affected_bookings(form.starts_at, form.ends_at, timeutils.now()))
