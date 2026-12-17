"""Annulation en masse de rendez-vous (EF-23), par exemple après des réservations parasites.

Réservée aux gestionnaires et aux administrateurs, toujours dans leur périmètre (professeurs qu'ils
GÈRENT). Trois étapes, sur le modèle des autres actions (rien ne change avant la dernière) :

1. Recherche (GET) : critères combinables, liste trouvée avec le nombre, cases à cocher ;
2. Récapitulatif (POST, sans effet) : nombre exact, critères, motif obligatoire, prévenir ou non ;
3. Confirmation (POST) : annulation par core.services.booking.cancel_many, puis page de résultat.

Garanties :
- la sélection envoyée par le navigateur n'est jamais crue telle quelle : à chaque étape, puis sous
  verrou dans le service, on ne retient que les rendez-vous du périmètre, encore annulables et encore
  conformes aux critères ;
- idempotence : une clé aléatoire tirée au récapitulatif identifie l'opération (BulkCancellation) ; un
  double clic ou un rechargement retrouve l'opération au lieu d'en lancer une autre ;
- coordonnées : les critères e-mail et domaine ne portent que sur les rendez-vous dont l'agent peut voir
  les coordonnées (sinon ils permettraient de deviner des adresses) ; l'affichage suit l'habilitation.
"""

import datetime as dt
import re
import secrets
from urllib.parse import urlencode

from django.contrib import messages
from django.db import IntegrityError
from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

from core import access_log, permissions, security, timeutils
from core.models import Booking, BookingEvent, BulkCancellation, StaffUser
from core.services import blocklist
from core.services.booking import Actor, cancel_many, notify_teachers_of_bulk
from staff.common import managed_teachers, message_page, permissions_of, too_many_actions
from staff.display import make_row
from staff.forms import BulkCancelForm, BulkSearchForm

Role = StaffUser.Role
Scope = StaffUser.ContactsScope

# Au-delà, on demande d'affiner les critères : la page reste lisible et la requête raisonnable.
MAX_RESULTS = 500
# Plafonds par agent et par heure glissante : un compte détourné ne peut ni vider tous les agendas, ni faire
# envoyer des milliers d'e-mails aux familles (s'ajoute à la limite de 10 opérations par 10 minutes).
HOURLY_CANCELLATIONS = 1000
HOURLY_FAMILY_EMAILS = 300


# ---------------------------------------------------------------------------
# Droits et critères
# ---------------------------------------------------------------------------


def refuse_unless_allowed(request):
    """Page 403 si le profil de l'agent ne permet pas d'annuler plusieurs rendez-vous en une fois ; sinon None."""
    if permissions.can_bulk_cancel(request.user):
        return None
    security.log_event("staff_action_refused", request, user=request.user, action="bulk_cancel")
    return message_page(
        request,
        403,
        "Action réservée",
        "Votre profil ne permet pas d'annuler plusieurs rendez-vous en une fois. Demandez ce droit à un "
        "administrateur.",
        nav_section="bookings",
    )


def contact_ids_of(snapshot):
    """Professeurs gérés dont l'agent peut voir les coordonnées (critères e-mail et domaine)."""
    if snapshot.scope == Scope.NONE:
        return set()
    # « Toutes » ou « celles des rendez-vous qu'il gère » : ici, on ne travaille que sur des rendez-vous gérés.
    return set(snapshot.managed) & set(snapshot.visible)


def search_form(request, data):
    snapshot = permissions_of(request)
    return BulkSearchForm(data, teachers=managed_teachers(request), with_contacts=bool(contact_ids_of(snapshot)))


def criteria_filter(cleaned, contact_ids):
    """Condition des critères de recherche (hors statut et périmètre), reprise sous verrou par le service."""
    condition = Q()
    if cleaned.get("email"):
        condition &= Q(email__iexact=cleaned["email"], teacher_id__in=contact_ids)
    if cleaned.get("domaine"):
        domain = cleaned["domaine"]
        condition &= (Q(email__iendswith=f"@{domain}") | Q(email__iendswith=f".{domain}")) & Q(
            teacher_id__in=contact_ids
        )
    if cleaned.get("cree_du"):
        condition &= Q(created_at__gte=timeutils.day_bounds(cleaned["cree_du"])[0])
    if cleaned.get("cree_au"):
        condition &= Q(created_at__lt=timeutils.day_bounds(cleaned["cree_au"])[1])
    if cleaned.get("du"):
        condition &= Q(starts_at__gte=timeutils.day_bounds(cleaned["du"])[0])
    if cleaned.get("au"):
        condition &= Q(starts_at__lt=timeutils.day_bounds(cleaned["au"])[1])
    if cleaned.get("prof"):
        condition &= Q(teacher_id=int(cleaned["prof"]))
    if cleaned.get("origine"):
        condition &= Q(source=cleaned["origine"])
    return condition


def status_condition(statut, now):
    """« À venir » : annulables (confirmés, pas commencés, non anonymisés) ; « Déjà annulés » : à venir, annulés."""
    if statut == "annule":
        return Q(status=Booking.Status.CANCELLED, starts_at__gt=now)
    # Les réservations en attente de confirmation par e-mail sont annulables aussi (réservations parasites typiques).
    return Q(status__in=Booking.UPCOMING_STATUSES, starts_at__gt=now, anonymized_at__isnull=True)


def matching(request, cleaned, now, statut=None):
    """Rendez-vous du périmètre (professeurs gérés) qui répondent aux critères."""
    snapshot = permissions_of(request)
    condition = criteria_filter(cleaned, contact_ids_of(snapshot))
    return (
        Booking.objects.filter(teacher_id__in=snapshot.managed)
        .filter(condition)
        .filter(status_condition(statut or cleaned.get("statut"), now))
        .select_related("teacher")
        .order_by("starts_at", "pk")
    )


def criteria_lines(form):
    """Critères en clair, pour le récapitulatif, la page de résultat et la trace de l'opération."""
    cleaned = form.cleaned_data
    lines = []
    if cleaned.get("email"):
        lines.append(f"{BulkCancellation.EMAIL_CRITERION}{cleaned['email']}")
    if cleaned.get("domaine"):
        lines.append(f"Domaine : {cleaned['domaine']} (et ses sous-domaines)")
    for start, end, label in (("cree_du", "cree_au", "Réservé"), ("du", "au", "Rendez-vous")):
        first, last = cleaned.get(start), cleaned.get(end)
        if first and last:
            lines.append(f"{label} du {first:%d/%m/%Y} au {last:%d/%m/%Y}")
        elif first:
            lines.append(f"{label} à partir du {first:%d/%m/%Y}")
        elif last:
            lines.append(f"{label} jusqu'au {last:%d/%m/%Y}")
    if cleaned.get("prof"):
        lines.append(f"Professeur : {dict(form.fields['prof'].choices).get(cleaned['prof'], cleaned['prof'])}")
    if cleaned.get("origine"):
        lines.append(f"Origine : {dict(form.fields['origine'].choices)[cleaned['origine']]}")
    return lines


def search_url(form):
    return f"{reverse('staff:bulk_search')}?{urlencode(form.hidden_values())}"


ID_PATTERN = re.compile(r"[0-9]{1,18}")


def selected_ids(values):
    """Identifiants envoyés par le navigateur ; tout ce qui n'est pas un entier ordinaire est ignoré."""
    return sorted({int(value) for value in values if ID_PATTERN.fullmatch(str(value).strip())})


# ---------------------------------------------------------------------------
# 1. Recherche
# ---------------------------------------------------------------------------


@require_safe
def bulk_search(request):
    refused = refuse_unless_allowed(request)
    if refused:
        return refused
    snapshot = permissions_of(request)
    now = timeutils.now()
    submitted = any(name in request.GET for name in BulkSearchForm.base_fields)
    form = search_form(request, request.GET if submitted else None)
    rows, count = [], 0
    if submitted and form.is_valid():
        queryset = matching(request, form.cleaned_data, now)
        count = queryset.count()
        if count <= MAX_RESULTS:
            rows = [make_row(booking, snapshot, now, with_contacts=True) for booking in queryset]
            # Recherche (notamment par adresse ou domaine) : consultation des coordonnées affichées.
            access_log.record_rows(request, access_log.Kind.BULK, rows)
    context = {
        "nav_section": "bookings",
        "form": form,
        "error_list": form.error_list() if form.is_bound else [],
        "searched": submitted and form.is_valid(),
        "rows": rows,
        "count": count,
        "too_many": count > MAX_RESULTS,
        "max_results": MAX_RESULTS,
        "cancellable": submitted and form.is_valid() and form.cleaned_data["statut"] == "a_venir",
        "hidden_values": form.hidden_values() if submitted and form.is_valid() else [],
        "criteria": criteria_lines(form) if submitted and form.is_valid() else [],
        "show_contacts_column": bool(contact_ids_of(snapshot)),
    }
    return render(request, "staff/bulk_search.html", context)


# ---------------------------------------------------------------------------
# 2. Récapitulatif (aucun effet)
# ---------------------------------------------------------------------------


def review_page(request, form, cancel_form, bookings, status=200):
    snapshot = permissions_of(request)
    now = timeutils.now()
    rows = [make_row(booking, snapshot, now, with_contacts=True) for booking in bookings]
    access_log.record_rows(request, access_log.Kind.BULK, rows)
    context = {
        "nav_section": "bookings",
        "form": form,
        "cancel_form": cancel_form,
        "error_list": cancel_form.error_list() if cancel_form.is_bound else [],
        "rows": rows,
        "count": len(bookings),
        "criteria": criteria_lines(form),
        "hidden_values": form.hidden_values(),
        "back_url": search_url(form),
        "show_contacts_column": bool(contact_ids_of(snapshot)),
    }
    return render(request, "staff/bulk_review.html", context, status=status)


def invalid_criteria(request):
    messages.error(request, "Les critères de recherche ne sont plus valides. Recommencez la recherche.")
    return redirect("staff:bulk_search")


@require_POST
def bulk_review(request):
    refused = refuse_unless_allowed(request)
    if refused:
        return refused
    form = search_form(request, request.POST)
    if not form.is_valid() or form.cleaned_data["statut"] != "a_venir":
        return invalid_criteria(request)
    wanted = selected_ids(request.POST.getlist("rdv"))[:MAX_RESULTS]
    bookings = list(matching(request, form.cleaned_data, timeutils.now()).filter(pk__in=wanted))
    if not bookings:
        messages.error(request, "Aucun rendez-vous annulable n'est sélectionné. Cochez au moins un rendez-vous.")
        return redirect(search_url(form))
    cancel_form = BulkCancelForm(
        initial={
            "categorie": BulkCancelForm.FRAUD,
            "prevenir": "non",
            "cle": secrets.token_hex(16),
            "rdv": ",".join(str(booking.pk) for booking in bookings),
        }
    )
    return review_page(request, form, cancel_form, bookings)


# ---------------------------------------------------------------------------
# 3. Confirmation
# ---------------------------------------------------------------------------


def operation_url(operation):
    return reverse("staff:bulk_result", args=[operation.pk])


def already_done(request, operation):
    """Double clic, rechargement : on montre l'opération déjà faite (ou en cours), sans rien relancer."""
    if operation.created_by_id != request.user.pk:
        raise Http404("Opération introuvable.")
    if operation.finished_at is None:
        text = "Cette annulation est déjà en cours : voici où elle en est. Rien n'a été relancé."
    else:
        text = "Cette annulation a déjà été demandée : voici son résultat. Rien n'a été refait."
    messages.info(request, text)
    return redirect(operation_url(operation))


def cancelled_by_events(operation):
    """Rendez-vous annulés par l'opération, d'après l'historique (si elle a été interrompue)."""
    return sorted(
        BookingEvent.objects.filter(action=BookingEvent.Action.CANCELLED, changes__operation=operation.pk).values_list(
            "booking_id", flat=True
        )
    )


def hourly_usage(user, now):
    """(rendez-vous annulés, e-mails aux familles) par les annulations en masse de l'agent depuis une heure."""
    cancelled = notified = 0
    since = now - dt.timedelta(hours=1)
    for ids, notify in BulkCancellation.objects.filter(created_by=user, created_at__gte=since).values_list(
        "cancelled_ids", "notify_family"
    ):
        count = len(ids) if isinstance(ids, list) else 0
        cancelled += count
        notified += count if notify else 0
    return cancelled, notified


def over_budget(request, count, notify, now):
    """Page 429 si l'opération dépasserait les plafonds horaires de l'agent ; sinon None."""
    cancelled, notified = hourly_usage(request.user, now)
    if cancelled + count <= HOURLY_CANCELLATIONS and (not notify or notified + count <= HOURLY_FAMILY_EMAILS):
        return None
    security.log_event("staff_rate_limited", request, user=request.user, scope="bulk_hourly", requested=count)
    if notify and notified + count > HOURLY_FAMILY_EMAILS:
        text = (
            f"Par sécurité, les annulations en masse ne peuvent prévenir que {HOURLY_FAMILY_EMAILS} familles par "
            f"heure (déjà {notified} cette heure-ci). Annulez sans prévenir, réduisez la sélection ou réessayez "
            "plus tard."
        )
    else:
        text = (
            f"Par sécurité, au plus {HOURLY_CANCELLATIONS} rendez-vous peuvent être annulés en masse par heure "
            f"(déjà {cancelled} cette heure-ci). Réduisez la sélection ou réessayez plus tard."
        )
    response = message_page(request, 429, "Trop d'annulations en peu de temps", text, nav_section="bookings")
    response["Retry-After"] = "3600"
    return response


def result_message(count, skipped):
    text = f"Rendez-vous annulés : {count}. Les créneaux sont de nouveau libres."
    if skipped:
        text += f" Non annulés car modifiés ou annulés entre-temps : {skipped}."
    return text


@require_POST
def bulk_confirm(request):
    refused = refuse_unless_allowed(request)
    if refused:
        return refused
    form = search_form(request, request.POST)
    if not form.is_valid() or form.cleaned_data["statut"] != "a_venir":
        return invalid_criteria(request)
    cancel_form = BulkCancelForm(request.POST)
    key = request.POST.get("cle", "")
    existing = BulkCancellation.objects.filter(key=key).first() if key else None
    if existing is not None:
        return already_done(request, existing)

    now = timeutils.now()
    snapshot = permissions_of(request)
    if not cancel_form.is_valid():
        if cancel_form.has_error("cle"):
            return invalid_criteria(request)
        wanted = selected_ids((request.POST.get("rdv") or "").split(","))[:MAX_RESULTS]
        bookings = list(matching(request, form.cleaned_data, now).filter(pk__in=wanted))
        return review_page(request, form, cancel_form, bookings, status=400)

    limited = too_many_actions(request, "bulk")
    if limited:
        return limited
    wanted = cancel_form.cleaned_data["rdv"][:MAX_RESULTS]
    ids = list(matching(request, form.cleaned_data, now).filter(pk__in=wanted).values_list("pk", flat=True))
    if not ids:
        messages.error(request, "Ces rendez-vous ne sont plus annulables (déjà annulés ou commencés). Rien n'a changé.")
        return redirect(search_url(form))
    refused = over_budget(request, len(ids), cancel_form.notify, now)
    if refused:
        return refused

    reason = cancel_form.reason()
    try:
        operation = BulkCancellation.objects.create(
            key=cancel_form.cleaned_data["cle"],
            created_by=request.user,
            criteria=criteria_lines(form),
            reason=reason,
            fraud=cancel_form.is_fraud,
            notify_family=cancel_form.notify,
            requested=len(wanted),
        )
    except IntegrityError:  # deux envois simultanés du même formulaire : l'autre a gagné
        return already_done(request, BulkCancellation.objects.get(key=cancel_form.cleaned_data["cle"]))

    def save_progress(batch_ids):
        # Après chaque lot validé : la page de résultat reste juste même si la requête est interrompue ensuite
        # (délai dépassé, arrêt du serveur) ou consultée pendant le traitement (double clic).
        operation.cancelled_ids = [*operation.cancelled_ids, *batch_ids]
        operation.save(update_fields=["cancelled_ids"])

    try:
        result = cancel_many(
            booking_ids=ids,
            allowed_teacher_ids=snapshot.managed,
            actor=Actor.staff(request.user),
            reason=reason,
            notify_family=cancel_form.notify,
            hide_reason=cancel_form.is_fraud,
            still_matching=criteria_filter(form.cleaned_data, contact_ids_of(snapshot)),
            operation_id=operation.pk,
            now=now,
            on_batch=save_progress,
        )
        cancelled = result.cancelled
    except Exception:
        # Les lots déjà traités restent annulés : on enregistre ce qui a été fait, puis on laisse l'erreur
        # remonter (page 500, journal d'erreurs). Une nouvelle recherche retrouvera les rendez-vous restants.
        operation.cancelled_ids = cancelled_by_events(operation)
        operation.skipped = max(len(wanted) - len(operation.cancelled_ids), 0)
        operation.save(update_fields=["cancelled_ids", "skipped"])
        security.log_event(
            "staff_bulk_cancel_failed",
            request,
            user=request.user,
            operation=operation.pk,
            cancelled=len(operation.cancelled_ids),
        )
        raise
    if cancelled:
        notify_teachers_of_bulk(operation_id=operation.pk, booking_ids=cancelled, reason=reason, actor=request.user)
    operation.cancelled_ids = cancelled
    operation.skipped = len(wanted) - len(cancelled)
    operation.finished_at = timeutils.now()
    operation.save(update_fields=["cancelled_ids", "skipped", "finished_at"])
    security.log_event(
        "staff_bulk_cancel",
        request,
        user=request.user,
        operation=operation.pk,
        cancelled=len(cancelled),
        skipped=operation.skipped,
        family_notified=operation.notify_family,
        fraud=operation.fraud,
    )
    messages.success(request, result_message(len(cancelled), operation.skipped))
    return redirect(operation_url(operation))


# ---------------------------------------------------------------------------
# Résultat d'une opération
# ---------------------------------------------------------------------------


def visible_criteria(criteria, snapshot):
    """Critères de l'opération ; l'adresse e-mail est masquée pour un agent sans accès aux coordonnées."""
    prefix = BulkCancellation.EMAIL_CRITERION
    lines = []
    for line in criteria if isinstance(criteria, list) else []:
        text = str(line)
        if text.startswith(prefix) and snapshot.scope == Scope.NONE:
            text = prefix + blocklist.mask_address(text[len(prefix) :])
        lines.append(text)
    return lines


@require_safe
def bulk_result(request, pk):
    refused = refuse_unless_allowed(request)
    if refused:
        return refused
    operation = BulkCancellation.objects.select_related("created_by").filter(pk=pk).first()
    is_admin = permissions.is_admin(request.user)
    if operation is None or not (is_admin or operation.created_by_id == request.user.pk):
        raise Http404("Opération introuvable.")
    snapshot = permissions_of(request)
    now = timeutils.now()
    # Opération interrompue ou encore en cours : l'historique des rendez-vous fait foi.
    cancelled_ids = operation.cancelled_ids if operation.finished_at else cancelled_by_events(operation)
    bookings = (
        Booking.objects.filter(pk__in=cancelled_ids, teacher_id__in=snapshot.visible)
        .select_related("teacher")
        .order_by("starts_at", "pk")
    )
    rows = [make_row(booking, snapshot, now, with_contacts=True) for booking in bookings]
    access_log.record_rows(request, access_log.Kind.BULK, rows)
    context = {
        "nav_section": "bookings",
        "operation": operation,
        "criteria": visible_criteria(operation.criteria, snapshot),
        "count": len(cancelled_ids),
        "rows": rows,
        "show_contacts_column": bool(contact_ids_of(snapshot)),
        "can_block": is_admin and bool(cancelled_ids),
        "finished": operation.finished_at is not None,
    }
    return render(request, "staff/bulk_result.html", context)
