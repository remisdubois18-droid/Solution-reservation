"""Pages transverses : santé, confidentialité, accessibilité, à propos, anti-robot, erreurs."""

import datetime as dt
import time
from pathlib import Path

from django.conf import settings
from django.core.exceptions import DisallowedHost
from django.db import connection
from django.http import HttpResponse, HttpResponseNotModified, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_safe

from core import antirobot, retention, security, security_alerts, teacher_colors
from core import third_party as third_party_list
from core.models import OutboundEmail, SecurityEvent, StaffUser

# Fichier posé par Debian quand une mise à jour demande un redémarrage du SERVEUR (noyau, bibliothèque C…). /sante le
# signale à la supervision (SRV-12), sans changer « status » : rien n'est jamais redémarré automatiquement, la DSI le
# planifie. Lisible par le service malgré son bac à sable (ProtectSystem=strict : lecture seule).
REBOOT_REQUIRED_FILE = Path("/run/reboot-required")
# Adresses différentes refusées en 24 heures à partir desquelles /sante passe à « degraded » : ce n'est plus une faute
# de frappe isolée, plutôt un relais qui refuse à tort ou une vague de réservations avec de fausses adresses.
MANY_REFUSED_ADDRESSES = 5


@never_cache
@require_GET
def health(request):
    """Contrôle de santé pour la supervision : base de données et file d'e-mails.

    Ajoute le nombre d'alertes de sécurité des 15 dernières minutes (security_alerts_15min), à titre d'information.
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
    all_failed = OutboundEmail.objects.filter(
        status=OutboundEmail.Status.FAILED, created_at__gt=timezone.now() - dt.timedelta(days=1)
    )
    # Adresse de destinataire refusée définitivement (faute de frappe d'une famille) : le message est abandonné avant
    # le nombre maximal d'essais (notifications.services._record_failure). L'envoi fonctionne : information seulement,
    # sauf si beaucoup d'adresses différentes sont refusées.
    refused = all_failed.filter(attempts__lt=OutboundEmail.MAX_ATTEMPTS)
    refused_addresses = refused.values("to_address").distinct().count()
    failed = all_failed.filter(attempts__gte=OutboundEmail.MAX_ATTEMPTS).count()
    checks["mail_queue_late"] = late
    checks["mail_failed_24h"] = failed
    checks["mail_refused_24h"] = refused_addresses
    if late or failed or refused_addresses >= MANY_REFUSED_ADDRESSES:
        healthy = False
    # Alertes de sécurité des 15 dernières minutes (core/security_alerts.py), envoyées ou plafonnées. Information pour
    # la supervision de la DSI : ne change pas « status » (le site fonctionne).
    checks["security_alerts_15min"] = security_alerts.recent_count(15)
    # Adresses IP qui ont atteint la limite des échecs de connexion ou de code (accounts/ip_limits.py, constat d'audit
    # AUT-03) dans les 15 dernières minutes : information, sans changer « status » (le site fonctionne ; c'est peut-être
    # une attaque, ou un relais mal déclaré qui fait paraître tous les visiteurs venir de la même adresse).
    checks["ip_limit_reached_15min"] = (
        SecurityEvent.objects.filter(kind="ip_limit_reached", at__gte=timezone.now() - dt.timedelta(minutes=15))
        .values("ip")
        .distinct()
        .count()
    )
    # Comptes préparés sur le serveur (createadmin, resetmfa --mot-de-passe-suffit) pour lesquels le mot de passe seul
    # suffit encore à enregistrer un téléphone (constat d'audit AUT-10) : information, sans changer « status ».
    checks["password_only_enrollment_open"] = StaffUser.objects.filter(
        is_active=True, auth_source=StaffUser.AuthSource.LOCAL, password_enrollment_until__gt=timezone.now()
    ).count()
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
    # Information seulement (clé absente quand aucun redémarrage n'est demandé) : les correctifs concernés n'agissent
    # qu'après le redémarrage du serveur, que la DSI planifie.
    if REBOOT_REQUIRED_FILE.exists():
        checks["reboot_required"] = True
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
    # Durée du journal du serveur fixée à l'installation, en texte (« 6 mois ») ; vide si le réglage est illisible.
    return render(request, "resco/privacy.html", {"server_log_retention": retention.server_log_retention()})


def accessibility(request):
    return render(request, "resco/accessibility.html")


def about(request):
    """Page publique « À propos ». Le numéro de version n'y est plus (version 0.7.0) : il ne sert qu'aux agents et à la
    DSI, et apparaît dans le pied de page de l'espace agents (balise resco_version)."""
    return render(
        request,
        "resco/about.html",
        {"author_name": settings.RESCO_AUTHOR_NAME, "licensee_name": settings.RESCO_LICENSEE_NAME},
    )


def third_party(request):
    return render(
        request,
        "resco/third_party.html",
        {"packages": third_party_list.PYTHON_PACKAGES, "embedded": third_party_list.EMBEDDED},
    )


# ---------------------------------------------------------------------------
# Pages d'erreur (400, 403, 404, 500, formulaire expiré)
# ---------------------------------------------------------------------------
# Elles disent quoi faire, en français, et ramènent au bon endroit : l'espace agents pour une adresse /gestion/
# (avec son menu si l'agent est connecté), la version intégrable pour /integre/ (sans en-tête, dans l'iframe du
# site hôte), l'accueil des réservations sinon (audit complement-parcours#5). Chacune a une page de secours en HTML
# simple : une page d'erreur ne doit jamais provoquer une seconde erreur.

_FALLBACK = (
    '<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>{title}</title></head>'
    "<body><h1>{title}</h1><p>{text}</p></body></html>"
)
_FALLBACK_500 = _FALLBACK.format(
    title="Une erreur est survenue",
    text="Le service rencontre un problème. Si vous étiez en train de réserver, regardez d'abord si vous avez reçu "
    "un e-mail de confirmation (il peut mettre quelques minutes à arriver). Sinon, réessayez dans quelques minutes "
    "ou adressez-vous au conservatoire.",
)


def _error_area(request):
    path = getattr(request, "path_info", "") or ""
    if path.startswith("/gestion/"):
        return "staff"
    if path.startswith("/integre/"):
        return "embed"
    return "public"


def _error_context(request, area):
    """Lien de retour et habillage de la page d'erreur selon l'espace où elle s'affiche."""
    if area == "staff":
        return {"home_url": reverse("staff:home"), "home_label": "Retour à l'espace agents"}
    if area == "embed":
        # Version intégrable : pas d'en-tête ni de pied de page (iframe du site hôte), retour dans l'iframe.
        return {"home_url": reverse("embed:home"), "home_label": "Retour à la réservation", "is_embed": True}
    return {"home_url": reverse("public:home"), "home_label": "Retour à l'accueil"}


def _staff_layout(request):
    """Vrai pour un agent connecté (double authentification passée) : la page d'erreur garde son menu."""
    user = getattr(request, "user", None)
    session = getattr(request, "session", None)
    return bool(
        user is not None
        and user.is_authenticated
        and session is not None
        and session.get("mfa_verified") is True
    )


def _error_page(request, status, template, title, text, *, fallback_text=None, extra=None):
    area = _error_area(request)
    try:
        context = {"title": title, "text": text, **_error_context(request, area), **(extra or {})}
        if area == "staff" and _staff_layout(request):
            template = "resco/staff_error.html"
        return render(request, template, context, status=status)
    except Exception:  # noqa: BLE001 — la page d'erreur ne doit jamais elle-même planter
        body = _FALLBACK.format(title=title, text=fallback_text or text)
        return HttpResponse(body, status=status, content_type="text/html; charset=utf-8")


def csrf_failure(request, reason=""):
    return _error_page(
        request,
        403,
        "resco/csrf_failure.html",
        "Formulaire expiré",
        "Ce que vous avez saisi n'a pas été enregistré. Revenez à la page précédente, rechargez-la, puis "
        "recommencez. Si ce message revient à chaque essai, essayez avec un autre navigateur.",
    )


def method_not_allowed(request):
    """Page « 405 » d'une adresse qui ne s'ouvre pas directement (core.middleware.MethodNotAllowedPageMiddleware)."""
    return _error_page(
        request,
        405,
        "resco/405.html",
        "Cette adresse ne s'ouvre pas directement",
        "Elle sert seulement à envoyer un formulaire (bouton d'une page). Revenez à la page précédente et utilisez son "
        "bouton, ou repartez de la page ci-dessous.",
    )


def page_not_found(request, exception=None):
    return _error_page(
        request,
        404,
        "resco/404.html",
        "Page introuvable",
        "Cette page n'existe pas ou n'est plus disponible. Vérifiez l'adresse, ou repartez de la page ci-dessous.",
    )


def bad_request(request, exception=None):
    """Erreur 400, dont l'adresse ou le nom de site inconnu (DisallowedHost).

    Ne lit jamais le nom de site de la requête (request.get_host, build_absolute_uri) : il relancerait l'erreur. Le
    lien de retour est l'adresse officielle du service (RESCO_SITE_URL).
    """
    home = (settings.RESCO_SITE_URL or "").rstrip("/") + "/"
    extra = {"home_url": home, "home_label": "Aller au service de réservation", "is_embed": False}
    if isinstance(exception, DisallowedHost):
        return _error_page(
            request,
            400,
            "resco/400.html",
            "Adresse incorrecte",
            "Cette adresse ne correspond pas au service de réservation. Utilisez l'adresse habituelle du service, "
            "ou le lien ci-dessous.",
            extra=extra,
        )
    return _error_page(
        request,
        400,
        "resco/400.html",
        "Demande incorrecte",
        "Le service n'a pas pu traiter cette demande. Revenez à la page précédente, rechargez-la, puis "
        "recommencez.",
        extra=extra,
    )


def permission_denied(request, exception=None):
    return _error_page(
        request,
        403,
        "resco/403.html",
        "Accès refusé",
        "Vous n'avez pas accès à cette page. Si vous pensez que c'est une erreur, contactez l'administrateur de "
        "l'espace agents ou le conservatoire.",
    )


def server_error(request):
    """Page d'erreur 500. Si son propre gabarit échoue (fichiers statiques introuvables, base
    inaccessible…), on renvoie une page minimale plutôt que de provoquer une seconde erreur.

    Les requêtes ne sont pas regroupées en une seule transaction : une réservation peut avoir été enregistrée
    avant l'erreur. La page conseille donc de vérifier d'abord l'e-mail de confirmation, avant de réserver de
    nouveau, et donne les coordonnées du conservatoire.
    """
    area = _error_area(request)
    try:
        context = {**_error_context(request, area)}
        return render(request, "resco/500.html", context, status=500)
    except Exception:  # noqa: BLE001 — la page d'erreur ne doit jamais elle-même planter
        return HttpResponse(_FALLBACK_500, status=500, content_type="text/html; charset=utf-8")
