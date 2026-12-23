"""Administration : page « E-mails » (liste, détail, renvoi, annulation d'un envoi). Règles communes :
administration/views_admin.py.

Choix du propriétaire (version 0.7.0-rc2, noms 25 et 31) : la page s'appelle « E-mails » (onglet et titre) et s'ouvre
sur « À traiter » (e-mails en échec, e-mails en attente depuis plus de 15 minutes) ; les états s'écrivent « En
attente », « Envoyé », « En échec », « Annulé » partout (MAIL_STATE_LABELS : les libellés du modèle, migration core
0027). Une action principale par ligne et
« Autres actions » (élément details, sans script). Masquage des adresses des familles, journal des consultations,
renvoi et annulation : inchangés.
"""

import datetime as dt
import re

from django.contrib import messages
from django.db.models import Count, F, Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from administration.common import (
    Scope,
    confirmation_page,
    log,
    page,
    paginate,
    return_url,
)
from administration.decorators import admin_access
from administration.forms_admin import MailFilterForm
from core import access_log, permissions, timeutils
from core.models import (
    Booking,
    OutboundEmail,
    Teacher,
)
from core.services import mail as mail_service
from notifications import services as notification_services

# ---------------------------------------------------------------------------
# E-mails
# ---------------------------------------------------------------------------

# Noms des états (nom 25) : un seul mot par état, dans les filtres, les badges, « À traiter » et les confirmations.
MAIL_STATE_LABELS = dict(OutboundEmail.Status.choices)
# Un e-mail en attente depuis plus longtemps que cela est « en retard » (« À traiter » de la page et de l'onglet).
LATE_MINUTES = 15
TODO_STATE = ""  # « À traiter » : la vue par défaut
ALL_STATE = "tous"


def mail_state_label(status):
    return MAIL_STATE_LABELS.get(status, status)


def failed_mails(user=None):
    """Messages en échec (`user` : seulement ceux qu'il voit, scope_filter)."""
    mails = OutboundEmail.objects.all() if user is None else scoped_mails(user)
    return mails.filter(status=OutboundEmail.Status.FAILED)


def late_mails(now, user=None):
    mails = OutboundEmail.objects.all() if user is None else scoped_mails(user)
    return mails.filter(
        status=OutboundEmail.Status.PENDING, next_attempt_at__lt=now - dt.timedelta(minutes=LATE_MINUTES)
    )


def todo_filter(now):
    """« À traiter » : en échec, ou en attente depuis plus de LATE_MINUTES (même règle que l'onglet « À traiter »)."""
    return Q(status=OutboundEmail.Status.FAILED) | Q(
        status=OutboundEmail.Status.PENDING, next_attempt_at__lt=now - dt.timedelta(minutes=LATE_MINUTES)
    )

MAIL_KIND_LABELS = {
    "family_confirmation": "Confirmation à la famille",
    "family_moved": "Déplacement (famille)",
    "family_cancelled": "Annulation (famille)",
    "family_replaced": "Place prise par un élève prioritaire (famille)",
    "family_priority_deadline": "Remplacement possible par un élève prioritaire : date limite (famille)",
    "family_reminder": "Rappel à la famille",
    "family_new_link": "Nouveau lien personnel (famille)",
    "family_link_resent": "Lien personnel renvoyé à la demande de la famille",
    "family_erasure": "Effacement des données (famille)",
    "teacher_event": "Notification à un professeur",
    "teacher_digest": "Récapitulatif quotidien d'un professeur",
    "staff_invitation": "Invitation d'un agent",
    "staff_password_reset": "Réinitialisation de mot de passe",
    "staff_password_changed": "Mot de passe modifié (information de l'agent)",
    "staff_mfa_activation": "Enregistrement du téléphone d'un agent",
    "staff_ldap_welcome": "Activation d'un compte de l'annuaire",
    "staff_recovery_code_used": "Code de secours utilisé (information de l'agent)",
    "staff_mfa_phone_changed": "Téléphone de double authentification changé (information de l'agent)",
    "staff_email_changed": "Adresse e-mail d'un agent changée (avis à l'ancienne adresse)",
    "staff_admin_email_change_alert": "Adresse changée puis lien ou réinitialisation (alerte aux administrateurs)",
    "staff_oidc_welcome": "Activation d'un compte Microsoft",
    "teacher_bulk_cancelled": "Annulation en masse (professeur)",
    "family_confirm_request": "Demande de confirmation (famille)",
    "family_email_changed": "Adresse corrigée par la famille (avis à l'ancienne adresse)",
    "teacher_erasure_cancelled": "Annulation après effacement des données (professeur)",
    "staff_family_request": "Demande d'une famille sur ses données (DPO et administrateurs)",
    "staff_security_alert": "Alerte de sécurité (administrateurs et adresse de sécurité)",
}


def scope_filter(user):
    """Messages qu'un agent limité à certains agendas voit et traite (audit du 21/12/2026, DRO-01) : ceux des
    rendez-vous de ces agendas (familles), et ceux adressés à ces professeurs (identifiant lu dans la clé du message,
    comme core.services.mail.teacher_recipient). Jamais les messages des comptes d'agents ni ceux sans rendez-vous.
    None : aucune limite (administrateur, « Tous les agendas »)."""
    if not permissions.limited_to_perimeter(user):
        return None
    ids = sorted(permissions.perimeter_teacher_ids(user))
    if not ids:
        return Q(pk__in=[])
    alternatives = "|".join(str(pk) for pk in ids)
    teacher_kinds = Q(kind__startswith="teacher_") | Q(kind__startswith="staff_")
    return (
        (Q(booking__teacher_id__in=ids) & ~teacher_kinds)
        | Q(
            kind=mail_service.TEACHER_EVENT_KIND,
            dedupe_key__regex=rf"^teacher:[a-z_]+:[0-9]+:({alternatives}):v[0-9]+$",
        )
        # Ancienne forme de clé, sans professeur : le professeur du rendez-vous, seulement si le message part bien à son
        # adresse de notification actuelle (même règle que core.services.mail.teacher_recipient).
        | Q(
            kind=mail_service.TEACHER_EVENT_KIND,
            dedupe_key__regex=r"^teacher:[a-z_]+:[0-9]+:v[0-9]+$",
            booking__teacher_id__in=ids,
            booking__teacher__notification_email__iexact=F("to_address"),
        )
        | Q(kind="teacher_digest", dedupe_key__regex=rf"^digest:({alternatives}):")
        | Q(kind="teacher_bulk_cancelled", dedupe_key__regex=rf"^teacher:bulk:.+:({alternatives})$")
        | Q(kind="teacher_erasure_cancelled", dedupe_key__regex=rf"^teacher_erasure_cancelled:({alternatives}):")
    )


def scoped_mails(user, queryset=None):
    """`queryset` (par défaut : tous les messages) réduit aux messages que l'agent peut voir (scope_filter)."""
    queryset = OutboundEmail.objects.all() if queryset is None else queryset
    condition = scope_filter(user)
    return queryset if condition is None else queryset.filter(condition)


def mail_kind_label(kind):
    return MAIL_KIND_LABELS.get(kind, kind)


def mail_row(email, can_see_families, now=None, context=None):
    """Un message prêt à afficher.

    L'adresse d'une famille (et toute trace de cette adresse dans le message d'erreur du serveur de
    messagerie) n'est montrée qu'à l'administrateur qui a le droit « Toutes les coordonnées ».
    `stale` : pour un message pas encore parti, la raison pour laquelle il ne partira plus (rendez-vous annulé ou
    passé, message plus récent, adresse corrigée…), ou "" s'il peut partir.
    `context` : notification_services.SkipContext de la page (lectures faites une fois pour toutes les lignes).
    """
    # Par défaut (type inconnu compris), l'adresse est masquée : seules celles des agents et des
    # professeurs, que l'administrateur gère lui-même, sont toujours visibles.
    hidden = not (can_see_families or email.kind.startswith(("staff_", "teacher_")))
    error = email.last_error
    if hidden and error:
        error = re.sub(re.escape(email.to_address), "[adresse masquée]", error, flags=re.IGNORECASE)
    stale = ""
    if email.status in (OutboundEmail.Status.PENDING, OutboundEmail.Status.FAILED):
        stale = notification_services.skip_reason(email, now or timeutils.now(), context) or ""
    unsent = email.status in (OutboundEmail.Status.PENDING, OutboundEmail.Status.FAILED)
    return {
        "mail": email,
        "kind_label": mail_kind_label(email.kind),
        "state_label": mail_state_label(email.status),
        "recipient": None if hidden else email.to_address,
        "error": error,
        "stale": stale,
        "unsent": unsent,
        # Renvoyer : un message pas encore parti et encore à jour (la vue mail_retry revérifie tout).
        "can_retry": unsent and not stale,
        # Annuler : jamais une alerte de sécurité (un compte d'administrateur détourné ne doit pas la faire taire).
        "can_cancel": unsent and email.kind not in mail_service.UNCANCELLABLE_KINDS,
    }


def record_family_addresses(request, rows):
    """Journal des consultations (core/access_log.py) : adresses de familles affichées dans la page « E-mails ».

    On garde le nombre de messages concernés et les références de leurs rendez-vous (une seule requête)."""
    staff_kinds = ("staff_", "teacher_")
    shown = [row["mail"] for row in rows if row["recipient"] and not row["mail"].kind.startswith(staff_kinds)]
    if not shown:
        return
    booking_ids = {mail.booking_id for mail in shown if mail.booking_id}
    references = []
    if booking_ids:
        references = list(Booking.objects.filter(pk__in=booking_ids).values_list("reference", flat=True))
    access_log.record(request, access_log.Kind.MAIL, references, count=len(shown))


@admin_access("settings_admin")
@require_safe
def mail_queue(request):
    """Page « E-mails » : s'ouvre sur « À traiter » (en échec, ou en attente depuis plus de 15 minutes) ; les autres
    filtres (« En attente », « Envoyés », « En échec », « Annulés », « Tous ») gardent leur adresse (?state=…)."""
    form = MailFilterForm(request.GET)
    state = form.cleaned_data["state"] if form.is_valid() else TODO_STATE
    now = timeutils.now()
    scoped = scoped_mails(request.user)
    # Rendez-vous ET professeur joints : skip_reason les lit pour chaque ligne (audit MET-06).
    emails = scoped.select_related("booking", "booking__teacher")
    if state == TODO_STATE:
        emails = emails.filter(todo_filter(now))
    elif state != ALL_STATE:
        emails = emails.filter(status=state)
    page_obj, query = paginate(request, emails.order_by("-created_at", "-pk"))
    counts = dict(scoped.order_by().values_list("status").annotate(total=Count("id")))
    totals = {TODO_STATE: scoped.filter(todo_filter(now)).count(), ALL_STATE: sum(counts.values())}
    can_see_families = request.user.contacts_scope == Scope.ALL
    tabs = [
        {"value": value, "label": label, "count": totals[value] if value in totals else counts.get(value, 0)}
        for value, label in MailFilterForm.STATES
    ]
    # Lectures de skip_reason faites une fois pour toute la page, et non pour chaque ligne (audit MET-06).
    context = notification_services.SkipContext(page_obj)
    rows = [mail_row(email, can_see_families, now, context) for email in page_obj]
    record_family_addresses(request, rows)
    return page(
        request,
        "administration/admin_mail.html",
        "mail",
        "E-mails",
        rows=rows,
        page_obj=page_obj,
        query=query,
        tabs=tabs,
        state=state,
        state_label=dict(MailFilterForm.STATES).get(state, ""),
        todo=state == TODO_STATE,
        here=request.get_full_path(),
        can_see_families=can_see_families,
        requeuable_count=scoped.filter(requeuable(now)).count(),
    )


@admin_access("settings_admin")
@require_safe
def mail_detail(request, pk):
    email = get_object_or_404(
        scoped_mails(request.user, OutboundEmail.objects.select_related("booking", "booking__teacher")), pk=pk
    )
    can_see_families = request.user.contacts_scope == Scope.ALL
    now = timeutils.now()
    row = mail_row(email, can_see_families, now)
    record_family_addresses(request, [row])
    return page(
        request,
        "administration/admin_mail_detail.html",
        "mail",
        f"E-mail\u00a0: {row['kind_label']}",
        row=row,
        can_see_families=can_see_families,
        booking_state=booking_state(email.booking, now),
        stale_hint=stale_hint(email, now),
        teacher_url=teacher_fix_url(email, row),
    )


def teacher_fix_url(email, row):
    """Fiche du professeur, quand un message à ce professeur ne partira pas à cause de son adresse ou de son départ
    (adresse hors des domaines autorisés, changée depuis, compte Professeur désactivé) : c'est là que l'on corrige."""
    if not row["stale"] or not notification_services.teacher_recipient_reason(email):
        return ""
    teacher_id = mail_service.teacher_recipient(email)
    if teacher_id is None or not Teacher.objects.filter(pk=teacher_id).exists():
        return ""
    return reverse("administration:teacher_edit", args=[teacher_id])


def booking_state(booking, now):
    """État actuel du rendez-vous d'un message, à lire avant de le renvoyer (sans nom d'élève ni coordonnée)."""
    if booking is None:
        return None
    return {
        "reference": booking.reference,
        "status": booking.display_status(now),
        "status_key": booking.status_key(now),
        "starts_at": booking.starts_at,
        "ends_at": booking.ends_at,
        "teacher": booking.teacher.display_name,
        "anonymized": booking.anonymized_at is not None,
        "url": reverse("staff:booking_detail", args=[booking.pk]),
    }


def stale_hint(email, now):
    """Que faire quand un message à la famille n'est plus à jour : lui envoyer un nouveau lien (e-mail complet et à
    jour), si le rendez-vous est encore à venir. Texte vide sinon."""
    booking = email.booking
    if (
        booking is None
        or not email.kind.startswith("family_")
        or booking.anonymized_at
        or booking.status != Booking.Status.CONFIRMED
        or booking.starts_at <= now
    ):
        return ""
    return (
        "Pour envoyer à la famille un e-mail à jour (horaire, professeur et lien personnel), ouvrez le rendez-vous "
        "et choisissez «\u00a0Envoyer un nouveau lien à la famille\u00a0»."
    )


def requeuable(now):
    """Messages qu'un administrateur peut faire repartir tout de suite : en échec, ou en attente d'un
    nouvel essai programmé plus tard. Un message en attente dont l'envoi est dû (ou EN COURS : _claim_batch le
    réserve pour CLAIM_DELAY) part déjà au prochain passage ; le remettre à zéro risquerait un double envoi."""
    return (
        Q(status=OutboundEmail.Status.FAILED)
        | Q(status=OutboundEmail.Status.PENDING, next_attempt_at__gt=now + notification_services.CLAIM_DELAY)
    ) & ~Q(body_text__in=mail_service.ERASED_BODIES)


def requeue(queryset, now):
    """Remet les messages dans la file pour un envoi au prochain passage (minuteur : chaque minute), avec un
    compteur d'essais remis à zéro. Les messages devenus inutiles ou faux (rappel, confirmation, déplacement ou
    nouveau lien d'un rendez-vous passé ou annulé, annonce au professeur d'un rendez-vous passé, annulé ou repris
    par un collègue, message remplacé par un plus récent sur le même rendez-vous, adresse corrigée depuis, demande
    de confirmation périmée, adresse anonymisée, message à un professeur parti, dont l'adresse n'est pas dans les
    domaines autorisés ou a changé depuis) seront annulés à ce moment-là (notifications.services.skip_reason)."""
    return queryset.filter(requeuable(now)).update(status=OutboundEmail.Status.PENDING, attempts=0, next_attempt_at=now)


@admin_access("settings_admin", write=True)
@require_POST
def mail_retry(request, pk):
    """Renvoie un message en échec, ou envoie tout de suite un message en attente d'un nouvel essai.

    Un message devenu faux (audit bugs-fonctionnels#1 : confirmation d'un rendez-vous annulé depuis, ancien horaire…)
    n'est pas renvoyé : il est annulé tout de suite, comme le ferait l'envoi, et la page dit pourquoi et quoi faire.
    """
    email = get_object_or_404(scoped_mails(request.user, OutboundEmail.objects.select_related("booking")), pk=pk)
    now = timeutils.now()
    reason = ""
    if email.status in (OutboundEmail.Status.PENDING, OutboundEmail.Status.FAILED):
        reason = notification_services.skip_reason(email, now)
    if reason:
        if mail_service.cancel_unsent(OutboundEmail.objects.filter(pk=pk), reason):
            log(request, "admin_mail_cancelled", mail=pk, mail_kind=email.kind)
        hint = stale_hint(email, now)
        messages.warning(
            request,
            f"Ce message n'est plus à jour\u00a0: il n'est pas renvoyé et passe à l'état «\u00a0Annulé\u00a0». {reason}"
            + (f" {hint}" if hint else ""),
        )
    elif requeue(OutboundEmail.objects.filter(pk=pk), now):
        log(request, "admin_mail_requeued", mail=pk, mail_kind=email.kind)
        messages.success(
            request, "Le message est renvoyé\u00a0: il est «\u00a0En attente\u00a0» et part dans la minute qui suit."
        )
    elif email.status == OutboundEmail.Status.PENDING:
        messages.info(request, "Ce message part déjà dans la minute qui suit\u00a0: rien à faire.")
    else:
        messages.error(request, "Seul un message «\u00a0En attente\u00a0» ou «\u00a0En échec\u00a0» peut être renvoyé.")
    return redirect(return_url(request, reverse("administration:mail_detail", kwargs={"pk": pk})))


@admin_access("settings_admin", write=True)
@require_http_methods(["GET", "POST"])
def mail_retry_all(request):
    """Renvoie d'un coup tous les messages en échec ou en attente d'un nouvel essai (après confirmation)."""
    now = timeutils.now()
    if request.method == "POST":
        count = requeue(scoped_mails(request.user), now)
        log(request, "admin_mail_requeued_all", count=count)
        if count:
            messages.success(
                request,
                f"E-mails renvoyés\u00a0: {count}. Ils sont «\u00a0En attente\u00a0» et partent dans la minute qui "
                "suit.",
            )
        else:
            messages.info(request, "Aucun e-mail à renvoyer.")
        return redirect("administration:mail")
    count = scoped_mails(request.user).filter(requeuable(now)).count()
    return confirmation_page(
        request,
        f"{RETRY_ALL} ({count})\u00a0?",
        # Audit ux-agents#9 : plus de commande du serveur à l'écran (l'administrateur ne peut pas la lancer). Pour la
        # DSI, l'essai se fait avec « resco-manage sendtestemail <adresse> ».
        "Ils partiront dans la minute qui suit, si l'envoi des e-mails fonctionne. Si des e-mails sont en échec "
        "depuis plusieurs heures, demandez d'abord à la DSI de vérifier que l'envoi fonctionne de nouveau.",
        RETRY_ALL,
        reverse("administration:mail"),
        points=[
            "Les messages devenus inutiles ou faux ne partiront pas\u00a0: rappel, confirmation, déplacement ou "
            "nouveau lien d'un rendez-vous passé ou annulé, avis «\u00a0nouveau rendez-vous\u00a0» ou "
            "«\u00a0déplacé\u00a0» à un professeur pour un rendez-vous passé, annulé ou repris par un collègue, "
            "message remplacé par un plus récent sur le même rendez-vous, message pour une adresse de famille "
            "corrigée depuis, demande de confirmation périmée, message à un professeur dont le compte Professeur "
            "est désactivé, dont l'adresse n'est pas dans les domaines autorisés ou a changé depuis. "
            "Ils passent à l'état «\u00a0Annulé\u00a0».",
            "Les autres partiront même s'ils sont anciens (par exemple un lien expiré pour réinitialiser un mot de "
            "passe)\u00a0: annulez d'abord ceux qui ne servent plus, depuis la liste.",
        ],
        section="mail",
    )


RETRY_ALL = "Renvoyer les e-mails en attente et en échec"


def cancel_hint(email):
    """Que faire si l'on a besoin plus tard du message annulé (il ne peut plus être renvoyé)."""
    if email.kind.startswith("family_") and email.booking_id:
        return (
            "Si la famille a besoin plus tard de son lien personnel, ouvrez le rendez-vous et choisissez "
            "«\u00a0Envoyer un nouveau lien\u00a0»\u00a0: elle recevra un e-mail complet et à jour."
        )
    if email.kind in ("staff_invitation", "staff_ldap_welcome", "staff_oidc_welcome", "staff_mfa_activation"):
        return (
            "Si la personne a besoin plus tard de ce lien, ouvrez son compte dans «\u00a0Comptes\u00a0» et "
            "renvoyez-le depuis «\u00a0Que faire pour ce compte\u00a0?\u00a0»."
        )
    if email.kind == "staff_password_reset":
        return "La personne pourra demander un nouveau lien avec «\u00a0Mot de passe oublié\u00a0»."
    return ""


@admin_access("settings_admin", write=True)
@require_http_methods(["GET", "POST"])
def mail_cancel(request, pk):
    """Annule un message qui n'est pas parti (en attente ou en échec) : il ne sera jamais envoyé.

    GET : page de confirmation (audit ux-agents#4 : un clic à côté de « Renvoyer » suffisait, sans retour possible,
    car un message annulé ne peut plus être renvoyé). POST : annulation, comme avant.
    Son texte (données personnelles, lien personnel encore valable) est effacé aussitôt (audit rgpd-donnees#2).
    """
    email = get_object_or_404(scoped_mails(request.user), pk=pk)
    detail_url = reverse("administration:mail_detail", kwargs={"pk": pk})
    if email.kind in mail_service.UNCANCELLABLE_KINDS:
        # Alertes et avis de sécurité : jamais annulés depuis l'administration (audits EXP-04 et DRO-02).
        messages.error(request, "Une alerte de sécurité ne peut pas être annulée : elle part avec les autres e-mails.")
        return redirect(return_url(request, detail_url))
    if request.method == "POST":
        updated = mail_service.cancel_unsent(scoped_mails(request.user).filter(pk=pk))
        if updated:
            log(request, "admin_mail_cancelled", mail=pk, mail_kind=email.kind)
            messages.success(request, "L'envoi est annulé\u00a0: le message passe à l'état «\u00a0Annulé\u00a0».")
        else:
            messages.error(
                request, "Seul un message «\u00a0En attente\u00a0» ou «\u00a0En échec\u00a0» peut être annulé."
            )
        return redirect(return_url(request, detail_url))
    back = return_url(request, detail_url, source=request.GET.get("suite", ""))
    if email.status not in (OutboundEmail.Status.PENDING, OutboundEmail.Status.FAILED):
        messages.info(request, "Ce message n'est plus «\u00a0En attente\u00a0»\u00a0: il ne peut plus être annulé.")
        return redirect(detail_url)
    hint = cancel_hint(email)
    return confirmation_page(
        request,
        "Annuler l'envoi de ce message\u00a0?",
        f"«\u00a0{mail_kind_label(email.kind)}\u00a0» ({email.subject}) ne sera jamais envoyé.",
        "Annuler l'envoi",
        back,
        points=[
            "Cette action est définitive\u00a0: un message annulé ne peut plus être renvoyé.",
            *([hint] if hint else []),
            "Pour essayer de l'envoyer de nouveau, choisissez plutôt «\u00a0Garder le message\u00a0», puis "
            "«\u00a0Renvoyer\u00a0».",
        ],
        danger=True,
        cancel_label="Garder le message",
        next_url=back,
        section="mail",
    )
