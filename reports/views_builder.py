"""Générateur de rapports et rapports enregistrés (EF-19), réservés aux administrateurs et gestionnaires.

Principes :
- l'aperçu est un simple GET : le choix est dans l'adresse (favori, partage) et rien n'est modifié ;
- enregistrer, mettre à jour et supprimer sont des POST protégés par le jeton CSRF ;
- un rapport partagé s'exécute avec les droits de CELUI QUI L'OUVRE : builder.run_config applique le
  périmètre de l'agent connecté, jamais celui de l'auteur ;
- la configuration enregistrée est revalidée strictement à chaque ouverture (builder.validate_config).
"""

import json
from urllib.parse import urlencode

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from core import permissions, security, timeutils
from core.models import SavedReport
from reports import builder, csvutil
from reports.access import builder_required, page, too_many_requests
from reports.forms import BuilderForm, SaveReportForm, config_to_data, default_builder_data

# Limitation de débit des aperçus et exports du générateur (par agent) : 60 demandes par 5 minutes.
RUN_LIMIT = 60
RUN_WINDOW = 300

INVALID_SAVED_MESSAGE = (
    "Ce rapport enregistré ne peut pas être ouvert\u00a0: sa configuration est invalide ou obsolète. "
    "Son auteur peut le supprimer et le recréer."
)


# ---------------------------------------------------------------------------
# Outils
# ---------------------------------------------------------------------------


def accessible_report(user, pk):
    """Rapport enregistré que `user` a le droit d'ouvrir : le sien, ou un rapport partagé par un agent habilité."""
    report = get_object_or_404(SavedReport.objects.select_related("owner"), pk=pk)
    if report.owner_id == user.pk:
        return report
    if report.shared and permissions.can_build_reports(report.owner):
        return report
    raise Http404("Rapport introuvable.")


def has_parameters(query):
    """Vrai si l'adresse contient au moins un choix du générateur (sinon on affiche les valeurs par défaut)."""
    return any(name in query for name in BuilderForm.PARAMETERS)


def _csv_name(output):
    filters = output.filters
    return csvutil.file_name(
        "rendevo",
        "rapport",
        f"du-{filters.first_day.isoformat()}",
        f"au-{filters.last_day.isoformat()}",
        f"export-{timeutils.local_today().isoformat()}",
    )


def _builder_url(query_string):
    return f"{reverse('reports:builder')}?{query_string}"


def _save_form(request, config, saved):
    """Formulaire d'enregistrement prérempli : nom et partage du rapport ouvert, configuration actuelle."""
    initial = {"config_json": json.dumps(config)}
    if saved is not None:
        initial.update(name=saved.name, shared=saved.shared)
    owned = saved if saved is not None and saved.owner_id == request.user.pk else None
    return SaveReportForm(initial=initial, owner=request.user, report=owned)


def _render(request, *, form, config, saved=None, save_form=None, problem="", status=200, retired_notes=()):
    """Exécute la configuration (si elle est valide) et affiche la page du générateur.

    `retired_notes` : phrases qui disent quels anciens choix liés à la classe ont été retirés (builder.retire_class).
    """
    output = None
    run_error = ""
    if config is not None:
        refused = too_many_requests(request, "run", RUN_LIMIT, RUN_WINDOW)
        if refused is not None:
            return refused
        try:
            output = builder.run_config(config, request.user)
        except builder.ConfigError as error:
            run_error = error.message

    csv_url = ""
    if output is not None:
        if saved is not None and not has_parameters(request.GET):
            csv_url = reverse("reports:saved_csv", args=[saved.pk])  # le rapport tel qu'enregistré
        else:
            csv_url = f"{reverse('reports:builder_csv')}?{urlencode(config_to_data(config), doseq=True)}"
    if save_form is None and config is not None:
        save_form = _save_form(request, config, saved)

    context = {
        "form": form,
        "error_list": form.error_list(),
        "has_errors": bool(form.error_list() or (save_form is not None and save_form.error_list())),
        "output": output,
        "run_error": run_error,
        "problem": problem,
        "saved": saved,
        "owns": saved is not None and saved.owner_id == request.user.pk,
        "csv_url": csv_url,
        "save_form": save_form,
        "retired_notes": list(retired_notes) + list(getattr(form, "retired_notes", [])),
        # Rapport enregistré avec d'anciens choix : son auteur le met à jour pour ne plus voir le message.
        "retired_update_hint": bool(retired_notes) and saved is not None and saved.owner_id == request.user.pk,
    }
    return page(request, "reports/builder.html", "saved" if saved is not None else "builder", context, status=status)


def _show(request, saved=None):
    """Affiche le générateur : choix de l'adresse, sinon rapport enregistré, sinon valeurs par défaut."""
    teacher_ids = permissions.visible_teacher_ids(request.user)
    if has_parameters(request.GET):
        form = BuilderForm(request.GET, teacher_ids=teacher_ids)
        return _render(request, form=form, config=form.config if form.is_valid() else None, saved=saved)
    problem = ""
    retired_notes = []
    config = builder.DEFAULT_CONFIG
    if saved is not None:
        try:
            config = builder.validate_config(saved.config)
        except builder.ConfigError:
            config = None
            problem = INVALID_SAVED_MESSAGE
        else:
            retired_notes = builder.retire_class(saved.config)[1]
    initial = config_to_data(config) if config is not None else default_builder_data()
    form = BuilderForm(initial=initial, teacher_ids=teacher_ids)
    return _render(request, form=form, config=config, saved=saved, problem=problem, retired_notes=retired_notes)


# ---------------------------------------------------------------------------
# Aperçu et export
# ---------------------------------------------------------------------------


@builder_required
@require_safe
def builder_page(request):
    """/gestion/rapports/generateur/ : formulaire de composition et aperçu immédiat."""
    return _show(request)


@builder_required
@require_safe
def builder_csv(request):
    """Export CSV de l'aperçu courant (les choix de l'adresse sont relus et revalidés)."""
    form = BuilderForm(request.GET, teacher_ids=permissions.visible_teacher_ids(request.user))
    if not has_parameters(request.GET) or not form.is_valid():
        return redirect(_builder_url(request.GET.urlencode()))
    refused = too_many_requests(request, "run", RUN_LIMIT, RUN_WINDOW)
    if refused is not None:
        return refused
    try:
        output = builder.run_config(form.config, request.user)
    except builder.ConfigError:
        return redirect(_builder_url(request.GET.urlencode()))
    return csvutil.table_response(output.table, _csv_name(output))


# ---------------------------------------------------------------------------
# Rapports enregistrés
# ---------------------------------------------------------------------------


@builder_required
@require_safe
def saved_list(request):
    """Mes rapports et les rapports partagés avec moi."""
    own = SavedReport.objects.filter(owner=request.user)
    shared = [
        report
        for report in SavedReport.objects.filter(shared=True).exclude(owner=request.user).select_related("owner")
        if permissions.can_build_reports(report.owner)
    ]
    return page(request, "reports/saved_list.html", "saved_list", {"own": own, "shared": shared})


@builder_required
@require_safe
def saved_open(request, pk):
    """Rouvre un rapport enregistré : formulaire prérempli et résultat, avec le périmètre de l'agent connecté."""
    return _show(request, saved=accessible_report(request.user, pk))


@builder_required
@require_safe
def saved_csv(request, pk):
    """Export CSV d'un rapport enregistré, tel qu'il est enregistré (périmètre de l'agent connecté)."""
    saved = accessible_report(request.user, pk)
    try:
        config = builder.validate_config(saved.config)
    except builder.ConfigError:
        return redirect("reports:saved_open", pk=pk)
    refused = too_many_requests(request, "run", RUN_LIMIT, RUN_WINDOW)
    if refused is not None:
        return refused
    try:
        output = builder.run_config(config, request.user)
    except builder.ConfigError:
        return redirect("reports:saved_open", pk=pk)
    return csvutil.table_response(output.table, _csv_name(output))


def _redisplay(request, save_form, saved=None):
    """Réaffiche la page après une erreur d'enregistrement, avec la configuration envoyée si elle est valide."""
    try:
        config = builder.validate_config(json.loads(save_form.data.get("config_json", "")))
    except (ValueError, RecursionError):
        config = builder.DEFAULT_CONFIG
    teacher_ids = permissions.visible_teacher_ids(request.user)
    form = BuilderForm(initial=config_to_data(config), teacher_ids=teacher_ids)
    return _render(request, form=form, config=config, saved=saved, save_form=save_form, status=422)


def _not_owner(request):
    return page(
        request, "reports/forbidden.html", "saved", {"audience": "à l'auteur de ce rapport"}, status=403
    )


@builder_required
@require_POST
def saved_create(request):
    """Enregistre la configuration actuelle comme un nouveau rapport (sert aussi à « enregistrer une copie »)."""
    form = SaveReportForm(request.POST, owner=request.user)
    if not form.is_valid():
        return _redisplay(request, form)
    report = SavedReport.objects.create(
        name=form.cleaned_data["name"],
        owner=request.user,
        shared=form.cleaned_data["shared"],
        config=form.cleaned_data["config_json"],
    )
    security.log_event("report_saved", request, user=request.user, report=report.pk, shared=report.shared)
    messages.success(request, f"Le rapport «\u00a0{report.name}\u00a0» a été enregistré.")
    return redirect("reports:saved_open", pk=report.pk)


@builder_required
@require_POST
def saved_update(request, pk):
    """Met à jour le nom, le partage et la configuration d'un de MES rapports."""
    report = accessible_report(request.user, pk)
    if report.owner_id != request.user.pk:
        return _not_owner(request)
    form = SaveReportForm(request.POST, owner=request.user, report=report)
    if not form.is_valid():
        return _redisplay(request, form, saved=report)
    report.name = form.cleaned_data["name"]
    report.shared = form.cleaned_data["shared"]
    report.config = form.cleaned_data["config_json"]
    report.save()
    security.log_event("report_updated", request, user=request.user, report=report.pk, shared=report.shared)
    messages.success(request, f"Le rapport «\u00a0{report.name}\u00a0» a été mis à jour.")
    return redirect("reports:saved_open", pk=report.pk)


@builder_required
@require_http_methods(["GET", "POST"])
def saved_delete(request, pk):
    """Suppression d'un de MES rapports : page de confirmation (GET, sans effet) puis POST."""
    report = accessible_report(request.user, pk)
    if report.owner_id != request.user.pk:
        return _not_owner(request)
    if request.method == "POST":
        name = report.name
        report.delete()
        security.log_event("report_deleted", request, user=request.user, report=pk)
        messages.success(request, f"Le rapport «\u00a0{name}\u00a0» a été supprimé.")
        return redirect("reports:saved_list")
    return page(request, "reports/saved_delete.html", "saved_list", {"saved": report})
