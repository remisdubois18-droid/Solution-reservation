"""Intergiciels (middlewares) transverses."""

from urllib.parse import quote, urlsplit

from django.conf import settings
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import reverse

from core import preview, security, timeutils, views
from core.models import SiteSettings, StaffUser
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


# Clés de session de l'espace agents. Les deux horodatages (secondes Unix) sont posés par
# accounts.authentication.complete_login. Une session qui ne les a pas (ouverte avant la mise à jour) n'est ni
# contrôlée ni modifiée ici : elle reste bornée par sa date d'expiration en base (SESSION_COOKIE_AGE, 8 heures).
SESSION_LOGIN_AT = "staff_login_at"
SESSION_ACTIVITY = "staff_last_activity"
# Motif d'une fin de session automatique (« inactivite » ou « duree »), montré une fois sur la page de connexion.
SESSION_EXPIRED = "staff_session_expired"
# Mode de connexion (« ldap », « oidc ») de l'agent déconnecté automatiquement : il est renvoyé vers SA page de
# connexion, aussi quand la page est rechargée après l'ouverture d'un rendez-vous par script (StaffAreaMiddleware).
SESSION_EXPIRED_SOURCE = "staff_session_expired_source"
# Réglage qui active chaque mode de connexion, et sa page. Même règle que accounts.views.login_page_for, calculée
# ici depuis les réglages (core n'importe pas accounts ; même expression que core.context_processors).
# Les comptes de l'annuaire se connectent sur la page commune (version 0.7.0-rc10) : seule la page Microsoft
# reste à part.
LOGIN_PAGES = {"oidc": ("RESCO_OIDC_ISSUER", "accounts:oidc_login")}
# L'heure de la dernière activité n'est réécrite qu'au plus une fois par minute (une écriture en base par
# requête serait inutile) : la déconnexion intervient donc entre N et N + 1 minutes d'inactivité.
ACTIVITY_WRITE_SECONDS = 60
IDLE_MINUTES_MIN = 5
IDLE_MINUTES_MAX = 240


def is_background_request(request):
    """Requête qui ne traduit pas une action de l'agent : elle ne prolonge pas la session.

    - HEAD (outils de contrôle de liens) ;
    - préchargement spéculatif du navigateur (en-têtes « Sec-Purpose » ou « Purpose » contenant « prefetch ») ;
    - tout script qui interroge le serveur à intervalles réguliers DOIT envoyer l'en-tête
      « X-Resco-Automatique: 1 » : la consultation du temps restant (resco/js/session.js) et la liste des rappels
      relue chaque minute (resco/js/rappels.js, version 0.6.2). Les autres requêtes de scripts de l'espace agents
      (ouverture d'un rendez-vous dans l'agenda, suite donnée à un rappel) suivent un clic.
    """
    if request.method == "HEAD":
        return True
    purpose = (request.headers.get("Sec-Purpose", "") + " " + request.headers.get("Purpose", "")).lower()
    return "prefetch" in purpose or bool(request.headers.get("X-Resco-Automatique"))


def login_url_for(source):
    """Adresse de la page de connexion d'un mode de connexion : celle de l'annuaire ou du compte Microsoft si la
    fonction est activée, sinon la page locale (formulaire e-mail et mot de passe)."""
    setting, name = LOGIN_PAGES.get(source if isinstance(source, str) else "", ("", "accounts:login"))
    return reverse(name if setting and getattr(settings, setting, "") else "accounts:login")


def auth_source_disabled(user):
    """Vrai pour un compte Microsoft quand la fonction est désactivée (RESCO_OIDC_ISSUER vide : « arrêt immédiat »,
    docs/exploitation/connexion-oidc.md, §11). Un tel compte ne garde ni session (StaffAreaMiddleware) ni étape
    intermédiaire (accounts.authentication.pre_mfa_proof_holds) : l'interrupteur ferme aussi les accès déjà obtenus."""
    return getattr(user, "auth_source", "") == StaffUser.AuthSource.OIDC and not settings.RESCO_OIDC_ISSUER


def idle_limit_seconds():
    """Délai d'inactivité réglé par l'administrateur, borné entre 5 et 240 minutes quoi qu'il y ait en base."""
    minutes = SiteSettings.load().staff_idle_minutes or 30
    return min(max(minutes, IDLE_MINUTES_MIN), IDLE_MINUTES_MAX) * 60


def session_time_left(request):
    """(secondes avant la déconnexion pour inactivité, secondes avant la fin de la durée maximale) pour un agent
    vraiment connecté, ou None (pas d'agent connecté, ou session sans horodatages : elle n'est pas contrôlée).

    Sert à l'avertissement affiché avant la déconnexion (balise staff_session_timer de core/templatetags/resco.py,
    script resco/js/session.js, pages d'état et de prolongation de accounts/views_sessions.py)."""
    user = getattr(request, "user", None)
    if not (user is not None and user.is_authenticated and request.session.get("mfa_verified") is True):
        return None
    login_at, last = request.session.get(SESSION_LOGIN_AT), request.session.get(SESSION_ACTIVITY)
    if not isinstance(login_at, int) or not isinstance(last, int):
        return None
    now = int(timeutils.now().timestamp())
    return idle_limit_seconds() - (now - last), settings.SESSION_COOKIE_AGE - (now - login_at)


def _return_path(request):
    """Page d'où vient un envoi de formulaire (en-tête Referer du même site, page de l'espace agents), ou None.

    Après une déconnexion pour inactivité, l'agent est ramené à cette page après sa reconnexion (au lieu de l'accueil),
    et le script de la page y remet sa saisie (resco/js/session.js). La page de connexion revérifie l'adresse
    (accounts.authentication.safe_next_url)."""
    referer = request.headers.get("Referer", "")
    if not referer or len(referer) > 1000:
        return None
    parts = urlsplit(referer)
    if parts.netloc and parts.netloc != request.get_host():
        return None
    path = parts.path
    if not path.startswith("/gestion/") or path.startswith(STAFF_PUBLIC_PREFIXES):
        return None
    if any(ord(char) < 32 or ord(char) == 127 for char in path):
        return None
    return path


class StaffIdleTimeoutMiddleware:
    """Déconnexion automatique de l'espace agents après une période sans activité (par défaut 30 minutes,
    réglable dans les paramètres), et au plus tard SESSION_COOKIE_AGE (8 heures) après la connexion.

    Ne concerne que /gestion/ et les sessions d'agents VRAIMENT connectés (double authentification faite) :
    le site public, les familles et le mode intégré ne sont pas touchés. Une visite du site public ne prolonge
    pas la session de l'espace agents. Le motif de la déconnexion est montré sur la page de connexion.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info
        if path.startswith("/gestion/"):
            reason = self._expired(request)
            if reason:
                return self._expire(request, reason, path)
            if path.startswith("/gestion/connexion") and request.method == "GET":
                # Pas pour un script (ouverture d'un rendez-vous dans l'agenda) : après une redirection vers la
                # connexion, il recharge la page entière, qui doit encore montrer le message.
                if request.headers.get("X-Requested-With") != "fetch":
                    request.resco_session_expired = request.session.pop(SESSION_EXPIRED, None)
                    request.session.pop(SESSION_EXPIRED_SOURCE, None)
        return self.get_response(request)

    def _expired(self, request):
        """Motif de fin de session (« inactivite » ou « duree »), ou None. Met à jour l'heure d'activité."""
        user = request.user
        if not (user.is_authenticated and request.session.get("mfa_verified") is True):
            return None
        session = request.session
        login_at, last = session.get(SESSION_LOGIN_AT), session.get(SESSION_ACTIVITY)
        if not isinstance(login_at, int) or not isinstance(last, int):
            # Session ouverte avant la mise à jour : la modifier ici la réenregistrerait, et repousserait sa date
            # d'expiration en base, seule limite de sa durée.
            return None
        now = int(timeutils.now().timestamp())
        if now - last > idle_limit_seconds():
            return "inactivite"
        if now - login_at > settings.SESSION_COOKIE_AGE:
            return "duree"
        if now - last >= ACTIVITY_WRITE_SECONDS and not is_background_request(request):
            session[SESSION_ACTIVITY] = now
        return None

    def _expire(self, request, reason, path):
        user = request.user
        source = user.auth_source  # lu AVANT logout : l'agent est renvoyé vers la page de connexion de son mode
        security.log_event(
            "session_expired", request, user=user, reason=reason, idle_minutes=idle_limit_seconds() // 60
        )
        preview.end(request, "logout")  # aperçu « Voir comme » en cours : sa fin est notée au journal
        logout(request)  # vide entièrement la session
        request.session[SESSION_EXPIRED] = reason
        request.session[SESSION_EXPIRED_SOURCE] = source
        login_url = login_url_for(source)
        # Envoi d'un formulaire : retour à la page du formulaire (Referer), pas à l'adresse de l'envoi (souvent une
        # action en POST seulement).
        back = path if request.method == "GET" else _return_path(request)
        if back is None or back.startswith(STAFF_PUBLIC_PREFIXES):
            response = redirect(login_url)
        else:
            response = redirect(f"{login_url}?suite={quote(back, safe='/')}")
        response["Cache-Control"] = "no-store"  # comme toute réponse de /gestion/ (StaffAreaMiddleware)
        return response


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
                # Compte Microsoft alors que la fonction a été désactivée (arrêt immédiat) : session fermée.
                ok = ok and not auth_source_disabled(user)
                if not ok:
                    # Page de connexion du mode de l'agent : celui du compte connecté, ou celui de l'agent déconnecté
                    # par inactivité (rechargement de la page après l'ouverture d'un rendez-vous par script).
                    source = getattr(user, "auth_source", "") or request.session.get(SESSION_EXPIRED_SOURCE)
                    if user.is_authenticated:
                        preview.end(request, "logout")
                        logout(request)
                    login_url = login_url_for(source)
                    if request.method != "GET":
                        return redirect(login_url)
                    return redirect(f"{login_url}?suite={quote(path, safe='/')}")
            response = self.get_response(request)
            response["Cache-Control"] = "no-store"
            return response
        return self.get_response(request)


class SecurityHeadersMiddleware:
    """Politique de sécurité du contenu (CSP) et autorisation d'intégration (iframe)."""

    # Aucun style ni script en ligne, ni attribut « style » : les couleurs des professeurs et la position des
    # rendez-vous de l'agenda passent par des classes (core/teacher_colors.py, staff/static/staff/agenda-grille.css).
    # Les scripts peuvent encore modifier element.style (CSSOM), ce que la CSP n'interdit pas.
    BASE_POLICY = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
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
        # Isolation de type Spectre. Aucun autre site ne peut charger une page comme ressource ; les pages de
        # /integre/ restent affichables dans le cadre du site du conservatoire. « require-corp » ne change rien à ce
        # que la page charge : la CSP n'autorise déjà que des ressources du site lui-même (ou data:).
        response.setdefault("Cross-Origin-Resource-Policy", "cross-origin" if in_embed else "same-origin")
        response.setdefault("Cross-Origin-Embedder-Policy", "require-corp")
        if settings.RESCO_ENV != "production":
            response.setdefault("X-Robots-Tag", "noindex, nofollow")
        return response


class MethodNotAllowedPageMiddleware:
    """Adresse qui n'accepte qu'un envoi de formulaire, ouverte directement (favori, historique, adresse tapée).

    Django répond alors « 405 » avec une page vide : ni titre, ni langue, ni moyen de revenir (audit
    ui-accessibilite#8). Pour une demande GET seulement, et seulement si la réponse est vide, on affiche une vraie
    page en français qui dit quoi faire et ramène au bon espace (core.views.method_not_allowed). Les demandes HEAD
    (outils de contrôle), les autres méthodes et les réponses qui ont un contenu (JSON…) ne changent pas ; l'en-tête
    Allow est gardé. Placé en dernier dans MIDDLEWARE : la page reçoit les en-têtes de sécurité habituels (CSP).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if (
            response.status_code == 405
            and request.method == "GET"
            and not getattr(response, "streaming", False)
            and not response.content
        ):
            page = views.method_not_allowed(request)
            if response.has_header("Allow"):
                page["Allow"] = response["Allow"]
            # Une seule ligne au journal (relecture 1) : la réponse d'origine est souvent déjà journalisée (décorateur
            # require_POST) ; sans cette marque, Django journaliserait aussi la nouvelle page.
            page._has_been_logged = getattr(response, "_has_been_logged", False)
            return page
        return response


class AgendaAccessMiddleware:
    """Version 1.4.2 : un profil sans agenda (« Rendez-vous des familles » en Aucun accès, profil DPO) n'ouvre aucune
    page de l'agenda ni des réservations. /gestion/ et l'agenda le mènent à l'administration ; le reste répond 403.
    Les données restent de toute façon vides pour lui (core.permissions.visible_teacher_ids). Placé après « Voir
    comme », il s'applique aussi à l'aperçu d'un tel profil."""

    # Ce qui reste ouvert : ses rappels (cloche de l'en-tête) et les feuilles de style communes.
    # « Personnaliser mon agenda » (menu « Mon compte ») règle aussi le son des rappels.
    # L'aide (menu « Mon compte » → « Aide », chantier 20) : chaque profil lit au moins son guide.
    ALLOWED = {
        "agenda_reminders", "my_reminders", "reminder_action", "agenda_display", "agenda_display_reset",
        "agenda_display_css", "agenda_tints_css", "help", "guide",
    }
    TO_ADMINISTRATION = {"home", "agenda"}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        from core import permissions  # import local : core.permissions importe les modèles

        match = getattr(request, "resolver_match", None)
        user = getattr(request, "user", None)
        if match is None or match.namespace != "staff" or match.url_name in self.ALLOWED:
            return None
        if user is None or not user.is_authenticated or permissions.sees_agendas(user):
            return None
        if match.url_name in self.TO_ADMINISTRATION and permissions.can_enter_administration(user):
            return redirect("administration:home")
        return views._error_page(
            request,
            403,
            "resco/403.html",
            "Pas d'agenda pour ce profil",
            "Votre profil ne donne pas accès à l'agenda ni aux rendez-vous.",
        )
