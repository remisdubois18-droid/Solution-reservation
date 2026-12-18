"""Pages « Données personnelles (RGPD) » et « Journal des consultations » de l'administration.

Limites n° 7 et 8 de docs/securite/mesures.md ; guide : docs/utilisateur/guide-administrateur.md.

1. Liste des inscrits (noms des élèves seulement) et FICHE de chaque famille (administration/families.py) : ses
   élèves, ses coordonnées, ses rendez-vous, avec deux boutons « Exporter ses données » et « Anonymiser la fiche ».
   La fiche est désignée par le numéro d'un de ses rendez-vous, jamais par l'adresse e-mail.
2. Ou recherche d'une personne (POST : l'adresse ne doit apparaître ni dans l'adresse de la page, ni dans les
   journaux de nginx, ni dans l'historique du navigateur) par référence de rendez-vous ou adresse e-mail exacte,
   puis aperçu (aucun effet) : ce qui sera effacé ou anonymisé ; deux formulaires : effacement, extrait (accès).
3. Exécution, après confirmation explicite (numéro de la demande, case cochée) et double authentification
   RÉCENTE (accounts/recent_proof.py) : effacement par notifications.services.erase_personal_data (le service de
   la commande, sans duplication), ou extrait (page lisible ou JSON). Un reçu sans nom ni coordonnée
   (PrivacyRequest) est gardé pour le dossier du DPO. La fiche et l'aperçu passent par les mêmes fonctions
   d'exécution (`_erase`, `_extract_response`).

Droits : administrateur AVEC l'habilitation « toutes les coordonnées » (pages RGPD) ; administrateur
(journal des consultations, qui ne contient aucune coordonnée). Chaque affichage de données d'une famille est
inscrit au journal des consultations (core/access_log.py).
"""

import hashlib
import json
from functools import wraps

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.text import slugify
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts import recent_proof
from administration import families, privacy
from administration.common import page, posted_data
from administration.decorators import admin_access
from administration.forms_rgpd import (
    AccessForm,
    AccessLogFilterForm,
    ErasureForm,
    FamilyAccessForm,
    FamilyErasureForm,
    SearchForm,
)
from administration.views_mail import mail_kind_label
from core import access_log, francais, permissions, security, timeutils
from core.models import DataAccessLog, FamilyRequest, PrivacyRequest, SiteSettings, StaffUser
from core.services import family_requests
from notifications import services
from reports import csvutil

Scope = StaffUser.ContactsScope

# Recherches de personnes par administrateur et par heure : freine l'énumération d'adresses par un compte détourné.
SEARCH_LIMIT = 30
SEARCH_WINDOW = 3600
RECEIPTS_SHOWN = 20
LOG_PAGE_SIZE = 50
# Au-delà, l'export du journal demande d'affiner la période (fichier raisonnable pour un tableur).
EXPORT_MAX_ROWS = 50_000

CODE_MESSAGES = {
    recent_proof.INVALID: "Code incorrect ou déjà utilisé. Attendez le code suivant de votre application.",
    recent_proof.LIMITED: "Trop de codes saisis. Patientez un quart d'heure avant de réessayer.",
}
CHANGED_MESSAGE = (
    "La situation a changé depuis l'aperçu (rendez-vous ajouté, annulé ou effacé entre-temps) : vérifiez le "
    "nouvel aperçu avant de confirmer."
)


def privacy_officer_required(view):
    """« Données personnelles » en Modification ET toutes les coordonnées : profil DPO, ou administrateur qui a toutes
    les coordonnées (core.permissions.can_handle_privacy_requests, version 1.4.0). À placer APRÈS admin_access."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not permissions.can_handle_privacy_requests(request.user):
            if security.allow(f"admin-denied:{request.user.pk}", 20, 900):
                security.log_event("admin_access_denied", request, user=request.user, path=request.path[:200])
            # Page de l'onglet « Données et sécurité » (entrée visible de tout administrateur) : elle dit à qui
            # s'adresser. Le refus, lui, est inchangé (403, noté au journal).
            return page(
                request,
                "administration/admin_rgpd_forbidden.html",
                "rgpd",
                "Demandes des familles",
                status=403,
            )
        return view(request, *args, **kwargs)

    return wrapper


# ---------------------------------------------------------------------------
# Outils
# ---------------------------------------------------------------------------


def _criterion_from(data, prefix):
    """Critère validé tiré d'un envoi (champs cachés « <préfixe>-reference » et « <préfixe>-email »), ou None."""
    form = SearchForm({"reference": data.get(f"{prefix}-reference", ""), "email": data.get(f"{prefix}-email", "")})
    if not form.is_valid():
        return None
    return privacy.Criterion(reference=form.cleaned_data["reference"], email=form.cleaned_data["email"])


def _fingerprint(preview):
    """Empreinte de ce que l'aperçu a montré : l'exécution est refusée si la situation a changé depuis."""
    parts = [
        ",".join(preview.references),
        ",".join(booking.reference for booking in preview.upcoming),
        ",".join(str(entry.pk) for entry in preview.blocked),
    ]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:32]


def _search_allowed(request):
    """Limite commune à TOUTES les pages qui recalculent un aperçu (recherche, effacement, extrait) : sans elle, un
    compte détourné pourrait sonder des adresses sans fin par les pages d'exécution."""
    return security.allow(f"rgpd-search:{request.user.pk}", SEARCH_LIMIT, SEARCH_WINDOW)


TOO_MANY_SEARCHES = "Trop de recherches en une heure. Patientez avant de recommencer."


def _needs_code(request):
    return not recent_proof.is_recent(request)


def _check_code(request, form, context):
    """Vérifie le code ressaisi si la dernière preuve est trop ancienne ; ajoute l'erreur au formulaire sinon."""
    if "code" not in form.fields:
        return True
    result = recent_proof.check_code(request, form.cleaned_data["code"], context)
    if result == recent_proof.OK:
        return True
    form.add_error("code", CODE_MESSAGES[result])
    return False


def _preview_page(request, preview, erasure_form=None, access_form=None, status=200):
    # L'aperçu montre les noms et les coordonnées : consultation (une ligne au journal par affichage).
    access_log.record_bookings(request, access_log.Kind.PRIVACY_SEARCH, preview.bookings)
    needs_code = _needs_code(request)
    criterion = preview.criterion
    initial = {"reference": criterion.reference, "email": criterion.email}
    if preview.found and erasure_form is None:
        erasure_form = ErasureForm(
            initial=initial,
            has_upcoming=bool(preview.upcoming),
            has_blocked=bool(preview.blocked),
            needs_code=needs_code,
        )
    if preview.found and access_form is None:
        access_form = AccessForm(initial=initial, needs_code=needs_code)
    return page(
        request,
        "administration/admin_rgpd_preview.html",
        "rgpd",
        "Données personnelles d'une personne",
        status=status,
        preview=preview,
        erasure_form=erasure_form,
        access_form=access_form,
        fingerprint=_fingerprint(preview),
        needs_code=needs_code,
        can_enter_code=recent_proof.can_enter_code(request.user),
        pending_email_lines=[(mail_kind_label(kind), total) for kind, total in preview.pending_emails],
    )


def _record_receipt(request, kind, criterion, request_number, counts, references):
    return PrivacyRequest.objects.create(
        kind=kind,
        request_number=request_number,
        created_by=request.user,
        created_by_name=request.user.full_name,
        search_by=criterion.search_by,
        counts=counts,
        references=references,
    )


def _erase(request, criterion, preview, data):
    """Effacement, reçu et journal, tout ou rien. Renvoie le reçu.

    Lève services.ErasureError si la sélection a changé depuis l'aperçu (rendez-vous réservé, effacé ou devenu « à
    venir » entre-temps) : rien n'est modifié, et la tentative est gardée au journal de sécurité, hors de la
    transaction annulée.
    """
    try:
        with transaction.atomic():
            report = services.erase_personal_data(
                **criterion.as_kwargs(),
                cancel_future=bool(preview.upcoming),
                notify_family=data.get("upcoming") == "notify",
                remove_blocklist=bool(data.get("remove_blocklist")),
                request=request,
                request_number=data["request_number"],
                expected_references=preview.references,
            )
            receipt = _record_receipt(
                request,
                PrivacyRequest.Kind.ERASURE,
                criterion,
                data["request_number"],
                privacy.counts_for_receipt(report),
                report.references,
            )
            access_log.record(request, access_log.Kind.ERASURE, report.references)
    except services.ErasureError:
        number = data["request_number"]
        security.log_event("privacy_erasure_conflict", request, user=request.user, request_number=number)
        raise
    return receipt


def _extract_response(request, criterion, number, output, back_url=""):
    """Extrait des données (droit d'accès) : reçu, journaux, puis fichier JSON ou page lisible."""
    data = privacy.extract(criterion, number)
    references = [item["reference"] for item in data["rendez_vous"]]
    with transaction.atomic():
        receipt = _record_receipt(
            request,
            PrivacyRequest.Kind.ACCESS,
            criterion,
            number,
            {"extract_bookings": len(references)},
            references,
        )
        access_log.record(request, access_log.Kind.ACCESS_EXTRACT, references)
        # Demande de copie envoyée par la famille depuis son lien personnel : traitée par cet extrait.
        family_requests.handle_access_requests(references, request.user)
        security.log_event(
            "privacy_access_extract",
            request,
            user=request.user,
            request_number=number,
            bookings=len(references),
            search_by=criterion.search_by,
            receipt=receipt.pk,
            format=output,
        )
    if output == "json":
        content = json.dumps(data, ensure_ascii=False, indent=2, default=str).encode("utf-8")
        stamp = timeutils.local_today().isoformat()
        name = csvutil.file_name("rendevo-extrait", slugify(number), stamp, extension="json")
        return csvutil.attachment(content, name, "application/json; charset=utf-8")
    for item in data["rendez_vous"]:  # page lisible : historique en lignes « Libellé : valeur »
        for event in item["historique"]:
            event["lignes"] = privacy.change_lines(event["valeurs"])
    return page(
        request,
        "administration/admin_rgpd_extract.html",
        "rgpd",
        "Extrait des données d'une personne",
        data=data,
        receipt=receipt,
        back_url=back_url,
    )


# ---------------------------------------------------------------------------
# 1. Recherche
# ---------------------------------------------------------------------------


@admin_access("privacy_admin", write=True)
@privacy_officer_required
@require_http_methods(["GET", "HEAD", "POST"])
def privacy_home(request):
    form = SearchForm(request.POST if request.method == "POST" else None)
    status = 200
    if request.method == "POST":
        if form.is_valid():
            if not _search_allowed(request):
                messages.error(request, TOO_MANY_SEARCHES)
                return redirect("administration:rgpd")
            criterion = privacy.Criterion(reference=form.cleaned_data["reference"], email=form.cleaned_data["email"])
            return _preview_page(request, privacy.preview(criterion))
        status = 400
    receipts = PrivacyRequest.objects.select_related("created_by")[:RECEIPTS_SHOWN]
    return page(
        request,
        "administration/admin_rgpd.html",
        "rgpd",
        "Demandes des familles",
        "Une famille demande une copie de ses données, leur correction ou leur effacement : ouvrez sa fiche.",
        status=status,
        form=form,
        families=families.family_rows(),
        pending_requests=families.pending_rows(),
        receipts=receipts,
        receipts_shown=RECEIPTS_SHOWN,
    )


# ---------------------------------------------------------------------------
# 2. Effacement
# ---------------------------------------------------------------------------


@admin_access("privacy_admin", write=True)
@privacy_officer_required
@require_POST
def privacy_erase(request):
    criterion = _criterion_from(request.POST, ErasureForm.prefix)
    if criterion is None:
        messages.error(request, "La recherche n'est plus valable. Recommencez.")
        return redirect("administration:rgpd")
    if not _search_allowed(request):
        messages.error(request, TOO_MANY_SEARCHES)
        return redirect("administration:rgpd")
    preview = privacy.preview(criterion)
    if not preview.found:
        messages.info(request, "Aucun rendez-vous à effacer pour cette recherche (déjà effacé, ou inconnu).")
        return redirect("administration:rgpd")
    form = ErasureForm(
        request.POST,
        has_upcoming=bool(preview.upcoming),
        has_blocked=bool(preview.blocked),
        needs_code=_needs_code(request),
    )
    if request.POST.get("fingerprint") != _fingerprint(preview):
        form.is_valid()
        form.add_error(None, CHANGED_MESSAGE)
        return _preview_page(request, preview, erasure_form=form, status=409)
    if not form.is_valid() or not _check_code(request, form, "erasure"):
        return _preview_page(request, preview, erasure_form=form, status=400)

    try:
        receipt = _erase(request, criterion, preview, form.cleaned_data)
    except services.ErasureError:
        form.add_error(None, CHANGED_MESSAGE)
        return _preview_page(request, privacy.preview(criterion), erasure_form=form, status=409)
    messages.success(request, "Les données ont été effacées. Imprimez ou enregistrez ce reçu pour le dossier.")
    return redirect("administration:rgpd_receipt", pk=receipt.pk)


# ---------------------------------------------------------------------------
# 3. Extrait (droit d'accès)
# ---------------------------------------------------------------------------


@admin_access("privacy_admin", write=True)
@privacy_officer_required
@require_POST
def privacy_extract(request):
    criterion = _criterion_from(request.POST, AccessForm.prefix)
    if criterion is None:
        messages.error(request, "La recherche n'est plus valable. Recommencez.")
        return redirect("administration:rgpd")
    if not _search_allowed(request):
        messages.error(request, TOO_MANY_SEARCHES)
        return redirect("administration:rgpd")
    preview = privacy.preview(criterion)
    if not preview.found:
        messages.info(request, "Aucun rendez-vous pour cette recherche (déjà effacé, ou inconnu).")
        return redirect("administration:rgpd")
    form = AccessForm(request.POST, needs_code=_needs_code(request))
    if not form.is_valid() or not _check_code(request, form, "access_extract"):
        return _preview_page(request, preview, access_form=form, status=400)

    return _extract_response(request, criterion, form.cleaned_data["request_number"], form.cleaned_data["output"])


# ---------------------------------------------------------------------------
# 4. Fiche d'un inscrit (une famille) : consultation, export, anonymisation
# ---------------------------------------------------------------------------

GONE_MESSAGE = "Cette fiche n'existe plus : ses rendez-vous ont été anonymisés entre-temps."


def _family_or_redirect(request, pk):
    """(famille, None), ou (None, redirection vers la liste) si la fiche n'existe plus (déjà anonymisée)."""
    family = families.family_of(pk)
    if family is None:
        messages.info(request, GONE_MESSAGE)
        return None, redirect("administration:rgpd")
    return family, None


def _family_page(request, template, family, title, status=200, **context):
    return page(
        request,
        template,
        "rgpd",
        title,
        status=status,
        family=family,
        family_url=reverse("administration:rgpd_family", args=[family.pk]),
        needs_code=_needs_code(request),
        can_enter_code=recent_proof.can_enter_code(request.user),
        **context,
    )


@admin_access("privacy_admin", write=True)
@privacy_officer_required
@require_safe
def family_card(request, pk):
    family, gone = _family_or_redirect(request, pk)
    if gone:
        return gone
    # La fiche montre l'adresse e-mail et les téléphones : consultation (une ligne au journal par affichage).
    access_log.record_bookings(request, access_log.Kind.FAMILY, family.bookings)
    return page(
        request,
        "administration/admin_rgpd_family.html",
        "rgpd",
        family.title,
        family=family,
    )


@admin_access("privacy_admin", write=True)
@privacy_officer_required
@require_http_methods(["GET", "HEAD", "POST"])
def family_export(request, pk):
    """Exporter les données de la famille (droit d'accès) : numéro de la demande, format, code si besoin."""
    family, gone = _family_or_redirect(request, pk)
    if gone:
        return gone
    form = FamilyAccessForm(posted_data(request), needs_code=_needs_code(request))
    status = 200
    if request.method == "POST":
        if form.is_valid() and _check_code(request, form, "access_extract"):
            data = form.cleaned_data
            back_url = reverse("administration:rgpd_family", args=[family.pk])
            return _extract_response(request, family.criterion, data["request_number"], data["output"], back_url)
        status = 400
    return _family_page(
        request,
        "administration/admin_rgpd_family_export.html",
        family,
        f"Exporter les données {francais.de(family.name)}",
        status=status,
        form=form,
        preview=privacy.preview(family.criterion),  # créneaux personnels de l'agenda qui citent l'élève
    )


@admin_access("privacy_admin", write=True)
@privacy_officer_required
@require_http_methods(["GET", "HEAD", "POST"])
def family_erase(request, pk):
    """Anonymiser la fiche (droit à l'effacement) : ce qui va se passer, puis confirmation."""
    family, gone = _family_or_redirect(request, pk)
    if gone:
        return gone
    preview = privacy.preview(family.criterion)
    form = FamilyErasureForm(
        posted_data(request),
        has_upcoming=bool(preview.upcoming),
        has_blocked=bool(preview.blocked),
        needs_code=_needs_code(request),
    )
    status = 200
    if request.method == "POST":
        if request.POST.get("fingerprint") != _fingerprint(preview):
            form.is_valid()
            form.add_error(None, CHANGED_MESSAGE)
            status = 409
        elif form.is_valid() and _check_code(request, form, "erasure"):
            try:
                receipt = _erase(request, family.criterion, preview, form.cleaned_data)
            except services.ErasureError:
                family, gone = _family_or_redirect(request, pk)
                if gone:
                    return gone
                form.add_error(None, CHANGED_MESSAGE)
                status = 409
                preview = privacy.preview(family.criterion)
            else:
                messages.success(
                    request, "La fiche a été anonymisée. Imprimez ou enregistrez ce reçu pour le dossier."
                )
                return redirect("administration:rgpd_receipt", pk=receipt.pk)
        else:
            status = 400
    return _family_page(
        request,
        "administration/admin_rgpd_family_erase.html",
        family,
        f"Anonymiser la fiche {francais.de(family.name)}",
        status=status,
        form=form,
        preview=preview,
        fingerprint=_fingerprint(preview),
        pending_email_lines=[(mail_kind_label(kind), total) for kind, total in preview.pending_emails],
    )


@admin_access("privacy_admin", write=True)
@privacy_officer_required
@require_POST
def family_request_done(request, pk, request_pk):
    """« Marquer comme traitée » : une demande envoyée par la famille depuis son lien personnel.

    Pour une correction (faite en modifiant le rendez-vous), ou une demande traitée autrement (téléphone, courrier).
    Une demande de copie est traitée d'elle-même par l'export ; une demande d'effacement disparaît avec la fiche.
    Ses précisions sont effacées.
    """
    family, gone = _family_or_redirect(request, pk)
    if gone:
        return gone
    item = FamilyRequest.objects.filter(pk=request_pk, booking__in=family.bookings).first()
    if item is None:
        raise Http404
    if family_requests.mark_handled(FamilyRequest.objects.filter(pk=item.pk), request.user):
        security.log_event(
            "privacy_family_request_handled",
            request,
            user=request.user,
            booking=item.booking_id,
            request_kind=item.kind,
        )
        messages.success(request, f"Demande marquée comme traitée\u00a0: {item.get_kind_display().lower()}.")
    return redirect("administration:rgpd_family", pk=pk)


# ---------------------------------------------------------------------------
# 5. Reçu
# ---------------------------------------------------------------------------


@admin_access("privacy_admin", write=True)
@privacy_officer_required
@require_safe
def privacy_receipt(request, pk):
    receipt = get_object_or_404(PrivacyRequest.objects.select_related("created_by"), pk=pk)
    return page(
        request,
        "administration/admin_rgpd_receipt.html",
        "rgpd",
        f"Reçu n° {receipt.pk} : {receipt.get_kind_display().lower()}",
        receipt=receipt,
        lines=privacy.receipt_lines(receipt.counts if isinstance(receipt.counts, dict) else {}),
        site=SiteSettings.load(),
    )


# ---------------------------------------------------------------------------
# 6. Journal des consultations (administrateurs)
# ---------------------------------------------------------------------------


def _filtered_log(form):
    entries = DataAccessLog.objects.select_related("user")
    if not form.is_valid():
        return entries.none()
    data = form.cleaned_data
    deleted = form.deleted_agent()
    if deleted:
        # Compte supprimé : ses consultations, sous le nom et l'adresse recopiés à la suppression.
        entries = entries.filter(user__isnull=True, user_name=deleted[0], user_email=deleted[1])
    elif data.get("agent"):
        entries = entries.filter(user_id=int(data["agent"]))
    if data.get("du"):
        entries = entries.filter(at__gte=timeutils.day_bounds(data["du"])[0])
    if data.get("au"):
        entries = entries.filter(at__lt=timeutils.day_bounds(data["au"])[1])
    if data.get("reference"):
        # Un gros export ne garde que son nombre de lignes : il figure toujours dans le résultat (il contenait
        # peut-être ce rendez-vous).
        entries = entries.filter(
            Q(references__contains=[data["reference"]]) | Q(kind=DataAccessLog.Kind.EXPORT, references=[])
        )
    return entries.order_by("-at", "-pk")


# Nom affiché d'un type d'accès, quand il cite une page qui a changé de nom (nom 31 : « E-mails », plus « File des
# e-mails »). Les libellés du modèle (core.models.DataAccessLog.Kind) restent ceux d'avant : les changer demanderait une
# migration de core pour un simple texte. Page et export CSV passent par access_kind_label.
ACCESS_KIND_LABELS = dict(DataAccessLog.Kind.choices)  # « E-mails », « Adresses bloquées »… (migration core 0027)


def access_kind_label(entry):
    return ACCESS_KIND_LABELS.get(entry.kind, entry.get_kind_display())


def _log_row(entry):
    references = entry.references if isinstance(entry.references, list) else []
    return {
        "entry": entry,
        "kind_label": access_kind_label(entry),
        "references": references[:10],
        "more": max(len(references) - 10, 0),
    }


@admin_access("privacy_admin")
@require_safe
def access_log_page(request):
    form = AccessLogFilterForm(request.GET or None)
    if form.is_bound:
        entries = _filtered_log(form)
    else:
        entries = DataAccessLog.objects.select_related("user").order_by("-at", "-pk")
    page_obj = Paginator(entries, LOG_PAGE_SIZE).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    return page(
        request,
        "administration/admin_access_log.html",
        "access_log",
        "Journal des consultations",
        "Qui a consulté les coordonnées des familles, quand et où. Le journal ne contient aucune coordonnée.",
        filter_form=form,
        rows=[_log_row(entry) for entry in page_obj],
        page_obj=page_obj,
        query=params.urlencode(),
        filters=[(name, value) for name, value in params.items() if value],
        filtered=any(value for value in params.values()),
        retention_months=SiteSettings.load().access_log_retention_months,
    )


EXPORT_HEADER = ["Date et heure", "Agent", "E-mail de l'agent", "Type d'accès", "Nombre de lignes", "Rendez-vous"]


@admin_access("privacy_admin", post_reads=True)
@require_POST
def access_log_export(request):
    """Export CSV du journal (mêmes filtres que la page), pour le délégué à la protection des données. POST : un lien
    ne peut rien télécharger."""
    form = AccessLogFilterForm(request.POST)
    if not form.is_valid():
        raise Http404("Filtres invalides.")
    entries = _filtered_log(form)
    total = entries.count()
    if total > EXPORT_MAX_ROWS:
        messages.error(request, f"Plus de {EXPORT_MAX_ROWS} lignes : choisissez une période plus courte.")
        return redirect("administration:access_log")
    security.log_event("access_log_exported", request, user=request.user, rows=total)
    rows = (
        [
            entry.at,
            entry.agent_label,
            entry.agent_email,
            access_kind_label(entry),
            entry.count,
            " ".join(entry.references) if isinstance(entry.references, list) else "",
        ]
        for entry in entries.iterator(chunk_size=2000)
    )
    name = csvutil.file_name("rendevo-journal-consultations", timeutils.local_today().isoformat())
    return csvutil.csv_response(EXPORT_HEADER, rows, name)
