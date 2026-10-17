"""Pages transverses : santé, confidentialité, accessibilité, à propos, anti-robot, erreurs."""

import datetime as dt
import time

from django.conf import settings
from django.db import connection
from django.http import HttpResponse, HttpResponseNotModified, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_safe

from core import antirobot, security, teacher_colors
from core import third_party as third_party_list
from core.models import OutboundEmail, SecurityEvent


@never_cache
@require_GET
def health(request):
    """Contrôle de santé pour la supervision : base de données et file d'e-mails.

    Si la connexion par l'annuaire LDAP est activée, ajoute le nombre d'incidents d'annuaire des
    15 dernières minutes, à titre d'information (aucune connexion à l'annuaire n'est ouverte ici).
    """
    checks = {}
    healthy = True
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        checks["database"] = "ok"
    except Exception:  # noqa: BLE001 — la supervision doit recevoir une réponse
        checks["database"] = "error"
        return JsonResponse({"status": "error", "checks": checks}, status=503)
    late = OutboundEmail.objects.filter(
        status=OutboundEmail.Status.PENDING,
        next_attempt_at__lt=timezone.now() - dt.timedelta(minutes=15),
    ).count()
    failed = OutboundEmail.objects.filter(
        status=OutboundEmail.Status.FAILED,
        created_at__gt=timezone.now() - dt.timedelta(days=1),
    ).count()
    checks["mail_queue_late"] = late
    checks["mail_failed_24h"] = failed
    if late or failed:
        healthy = False
    if settings.RESCO_LDAP_URI:
        # Ne change PAS « status » : une panne de l'annuaire ne doit pas déclencher l'alerte « site en panne »
        # (les comptes locaux et le site public fonctionnent toujours). Clé absente si la fonction est désactivée.
        checks["ldap_incidents_15min"] = SecurityEvent.objects.filter(
            kind__in=security.LDAP_INCIDENT_EVENTS,
            at__gte=timezone.now() - dt.timedelta(minutes=15),
        ).count()
    if settings.RESCO_OIDC_ISSUER:
        # Même règle pour la connexion par le fournisseur d'identité (OIDC) : information, sans changer « status ».
        checks["oidc_incidents_15min"] = SecurityEvent.objects.filter(
            kind__in=security.OIDC_INCIDENT_EVENTS,
            at__gte=timezone.now() - dt.timedelta(minutes=15),
        ).count()
        expires = _oidc_secret_days_left(settings.RESCO_OIDC_SECRET_EXPIRES)
        if expires is not None:
            checks["oidc_secret_days_left"] = expires
    return JsonResponse({"status": "ok" if healthy else "degraded", "checks": checks}, status=200)


def _oidc_secret_days_left(text):
    """Jours calendaires avant l'expiration du secret client OIDC (date AAAA-MM-JJ), ou None. Calculé ici sans
    importer accounts (core n'importe jamais un module fonctionnel), mais avec le même analyseur et le même jour
    (fuseau du site) que accounts.oidc.secret_days_left : oidc_check et /sante donnent le même nombre."""
    try:
        expires = dt.date(*time.strptime(text.strip(), "%Y-%m-%d")[:3])
    except (AttributeError, ValueError):
        return None
    return (expires - timezone.localdate()).days


@never_cache
@require_GET
def antirobot_challenge(request):
    if not security.allow(f"antirobot:{request.client_ip}", limit=120, window_seconds=600):
        return JsonResponse({"error": "Trop de demandes. Réessayez dans quelques minutes."}, status=429)
    return JsonResponse(antirobot.create_challenge())


@require_safe
def teacher_colors_css(request):
    """Feuille de style des couleurs des professeurs (core/teacher_colors.py).

    Demandée avec la version courante (« ?v=… », posée par la balise teacher_colors_stylesheet) : gardée un an par le
    navigateur, puisqu'une autre couleur donne une autre adresse. Sans version ou avec une ancienne version : à
    revérifier à chaque fois (une page ancienne restée ouverte reçoit quand même les couleurs à jour).
    """
    text = teacher_colors.stylesheet()
    version = teacher_colors.version(text)
    etag = f'"{version}"'
    if etag in request.headers.get("If-None-Match", ""):
        response = HttpResponseNotModified()  # revérification : rien n'a changé
    else:
        response = HttpResponse(text, content_type="text/css; charset=utf-8")
    response["ETag"] = etag
    if request.GET.get("v") == version:
        response["Cache-Control"] = "public, max-age=31536000, immutable"
    else:
        response["Cache-Control"] = "no-cache"
    return response


def privacy(request):
    return render(request, "resco/privacy.html")


def accessibility(request):
    return render(request, "resco/accessibility.html")


def about(request):
    return render(
        request,
        "resco/about.html",
        {
            "version": settings.RESCO_VERSION,
            "author_name": settings.RESCO_AUTHOR_NAME,
            "licensee_name": settings.RESCO_LICENSEE_NAME,
        },
    )


def third_party(request):
    return render(
        request,
        "resco/third_party.html",
        {"packages": third_party_list.PYTHON_PACKAGES, "embedded": third_party_list.EMBEDDED},
    )


def csrf_failure(request, reason=""):
    return render(request, "resco/csrf_failure.html", status=403)


def page_not_found(request, exception=None):
    return render(request, "resco/404.html", status=404)


_FALLBACK_500 = (
    "<!doctype html><html lang=\"fr\"><head><meta charset=\"utf-8\"><title>Erreur</title></head>"
    "<body><h1>Une erreur est survenue</h1><p>Le service rencontre un problème. "
    "Réessayez dans quelques instants.</p></body></html>"
)


def server_error(request):
    """Page d'erreur 500. Si son propre gabarit échoue (fichiers statiques introuvables, base
    inaccessible…), on renvoie une page minimale plutôt que de provoquer une seconde erreur."""
    try:
        return render(request, "resco/500.html", status=500)
    except Exception:  # noqa: BLE001 — la page d'erreur ne doit jamais elle-même planter
        return HttpResponse(_FALLBACK_500, status=500, content_type="text/html; charset=utf-8")
