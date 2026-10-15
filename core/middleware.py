"""Intergiciels (middlewares) transverses."""

from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import reverse

from core.models import SiteSettings
from core.security import client_ip

# Pages de l'espace agents accessibles sans être connecté.
STAFF_PUBLIC_PREFIXES = (
    "/gestion/connexion",
    "/gestion/double-authentification",
    "/gestion/mot-de-passe-oublie",
    "/gestion/reinitialisation/",
    "/gestion/invitation/",
    "/gestion/deconnexion",
)


class ClientIpMiddleware:
    """Ajoute request.client_ip (adresse réelle, en tenant compte des frontaux de confiance)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.client_ip = client_ip(request)
        return self.get_response(request)


class StaffAreaMiddleware:
    """Toute page sous /gestion/ exige un agent actif ayant passé la double authentification."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info  # sans le préfixe éventuel de déploiement (SCRIPT_NAME)
        if path.startswith("/gestion/"):
            if not path.startswith(STAFF_PUBLIC_PREFIXES):
                user = request.user
                ok = user.is_authenticated and user.is_active and request.session.get("mfa_verified") is True
                if not ok:
                    if user.is_authenticated:
                        logout(request)
                    login_url = reverse("accounts:login")
                    if request.method != "GET":
                        return redirect(login_url)
                    return redirect(f"{login_url}?suite={quote(path, safe='/')}")
            response = self.get_response(request)
            response["Cache-Control"] = "no-store"
            return response
        return self.get_response(request)


class SecurityHeadersMiddleware:
    """Politique de sécurité du contenu (CSP) et autorisation d'intégration (iframe)."""

    BASE_POLICY = (
        "default-src 'self'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self'; connect-src 'self'; form-action 'self'; "
        "base-uri 'none'; object-src 'none'"
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        match = getattr(request, "resolver_match", None)
        # Adresse inconnue sous /integre/ : pas de resolver_match, on se fie au préfixe du chemin.
        in_embed = (match is not None and match.namespace == "embed") or (
            match is None and request.path_info.startswith("/integre/")
        )
        if in_embed:
            origins = " ".join(SiteSettings.load().allowed_origins())
            ancestors = f"'self' {origins}".strip()
            response.xframe_options_exempt = True
            if "X-Frame-Options" in response:
                del response["X-Frame-Options"]
        else:
            ancestors = "'none'"
        response.setdefault("Content-Security-Policy", f"{self.BASE_POLICY}; frame-ancestors {ancestors}")
        response.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
        if settings.RESCO_ENV != "production":
            response.setdefault("X-Robots-Tag", "noindex, nofollow")
        return response
