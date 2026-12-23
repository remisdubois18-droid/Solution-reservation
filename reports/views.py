"""Pages des rapports standard : accueil des rapports, un rapport, son export CSV.

Toutes ces pages sont en lecture seule (GET) : le choix de la période et du professeur est dans l'adresse,
on peut donc la mettre en favori. Les chiffres sont toujours limités aux professeurs que l'agent peut
voir (core.permissions.visible_teacher_ids) : le formulaire ne propose que ces professeurs et la requête
est restreinte à ce même ensemble, quoi que contienne l'adresse.
"""

from urllib.parse import urlencode

from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_safe

from core import permissions, timeutils
from reports import csvutil, periods, queries, standard
from reports.access import page, reports_required, too_many_requests
from reports.forms import PeriodForm
from reports.tables import ReportResult

# Limitation de débit des rapports lourds (par agent) : 40 demandes par 5 minutes.
HEAVY_LIMIT = 40
HEAVY_WINDOW = 300

# Durée maximale d'une période de rapport : dix ans.
MAX_DAYS = 3660


def _period_form(request, report=None):
    """Formulaire de période lié à l'adresse, avec le périmètre de l'agent."""
    return PeriodForm(
        request.GET,
        teacher_ids=permissions.visible_teacher_ids(request.user),
        today=timeutils.local_today(),
        with_grouping=bool(report and report.uses_grouping),
        max_days=(report.max_days if report else None) or MAX_DAYS,
    )


def _filters_of(form):
    return queries.Filters(
        first_day=form.cleaned_data["du"],
        last_day=form.cleaned_data["au"],
        teacher_ids=form.selected_teacher_ids(),
    )


def _presets(teacher_id):
    """Raccourcis de période : liens qui conservent le professeur choisi."""
    today = timeutils.local_today()
    links = []
    for key, label in periods.PRESETS:
        first, last = periods.preset_range(key, today)
        params = {"du": first.isoformat(), "au": last.isoformat()}
        if teacher_id:
            params["prof"] = teacher_id
        links.append((label, urlencode(params)))
    return links


def _context(form, report=None):
    """Éléments communs : formulaire, erreurs, liens qui gardent la période et le professeur choisis."""
    valid = form.is_valid()
    carried = form.query_string() if valid else {}  # du, au et prof (le regroupement est propre à un rapport)
    return {
        "form": form,
        "valid": valid,
        "error_list": form.error_list(),
        "report": report,
        "carry_query": urlencode(carried),
        "presets": _presets(carried.get("prof")) if valid else [],
    }


@reports_required
@require_safe
def home(request):
    """/gestion/rapports/ : liste des rapports, sélecteur de période et chiffres clés."""
    form = _period_form(request)
    context = _context(form)
    if context["valid"]:
        context["kpis"] = standard.overview(_filters_of(form), timeutils.now())
        context["no_teacher"] = not form.teacher_ids
        context["notes"] = queries.anonymized_notes(_filters_of(form), timeutils.now(), all_statuses=True)
        context["definition"] = (standard.COMMON_DEFINITION, standard.STATUS_DEFINITION)
    return page(request, "reports/home.html", "home", context)


def _find(slug):
    report = standard.BY_SLUG.get(slug)
    if report is None:
        raise Http404("Rapport inconnu.")
    return report


def _retired(request, slug):
    """Adresse d'un rapport qui n'existe plus (favori) : accueil des rapports, même période, avec une explication."""
    messages.info(request, standard.RETIRED_REPORTS[slug])
    query = request.GET.urlencode()
    return redirect(f"{reverse('reports:home')}?{query}" if query else reverse("reports:home"))


def _build(request, report, form):
    """Calcule le rapport, ou renvoie une réponse 429 si l'agent en demande trop (rapport lourd)."""
    if report.slug == "remplissage":
        refused = too_many_requests(request, "heavy", HEAVY_LIMIT, HEAVY_WINDOW)
        if refused is not None:
            return None, refused
    ctx = standard.ReportContext(
        filters=_filters_of(form),
        now=timeutils.now(),
        grouping=form.grouping() if report.uses_grouping else "day",
    )
    try:
        return report.build(ctx), None
    except queries.TooManyRows:
        message = "Ce rapport comporte trop de lignes pour être affiché\u00a0: réduisez la période."
        return ReportResult(error=message), None


@reports_required
@require_safe
def report_page(request, slug):
    """Un rapport standard : tableau accessible, barres, totaux, définitions, lien vers l'export CSV."""
    if slug in standard.RETIRED_REPORTS:
        return _retired(request, slug)
    report = _find(slug)
    form = _period_form(request, report)
    context = _context(form, report)
    if context["valid"]:
        result, refused = _build(request, report, form)
        if refused is not None:
            return refused
        params = {**form.query_string()}
        if report.uses_grouping:
            params["par"] = form.grouping()
        context.update(
            result=result,
            csv_query=urlencode(params),
            no_teacher=not form.teacher_ids,
        )
    return page(request, "reports/report.html", report.slug, context)


@reports_required
@require_safe
def report_csv(request, slug):
    """Export CSV du rapport (tableau le plus détaillé, ligne « Total » comprise)."""
    if slug in standard.RETIRED_REPORTS:
        return _retired(request, slug)
    report = _find(slug)
    form = _period_form(request, report)
    if not form.is_valid():
        # Période invalide : on renvoie vers la page du rapport, qui explique l'erreur.
        return redirect(f"{reverse('reports:report', args=[slug])}?{request.GET.urlencode()}")
    result, refused = _build(request, report, form)
    if refused is not None:
        return refused
    if result.error:
        return redirect(f"{reverse('reports:report', args=[slug])}?{request.GET.urlencode()}")
    parts = ["rendevo", report.slug]
    if report.uses_grouping:
        parts.append(f"par-{standard.GROUPING_NAMES[form.grouping()]}")
    parts += [
        f"du-{form.cleaned_data['du'].isoformat()}",
        f"au-{form.cleaned_data['au'].isoformat()}",
        f"export-{timeutils.local_today().isoformat()}",
    ]
    return csvutil.table_response(result.export_table, csvutil.file_name(*parts))
