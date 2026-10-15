"""Vues de connexion des agents (EF-10, ENF-04).

Parcours d'une connexion
------------------------
1. login            : e-mail + mot de passe. Si tout est correct, la session ne contient que
                      l'étape intermédiaire « pre_mfa » : l'agent n'est PAS encore connecté.
2. mfa_verify       : saisie du code de l'application d'authentification (compte déjà inscrit),
   ou mfa_setup     : première connexion, activation de la double authentification (QR code).
3. Seulement après le code : l'agent est vraiment connecté (voir accounts.authentication.complete_login).

Autres pages : déconnexion (POST), changement de mot de passe, mot de passe oublié,
réinitialisation et invitation (liens reçus par e-mail).

Règles de ce fichier
--------------------
- Aucun message d'erreur ne dit si une adresse e-mail correspond à un compte.
- Les compteurs de limitation de débit (core.security.allow) sont consultés AVANT de
  vérifier un mot de passe ou un code : un script ne peut pas essayer indéfiniment.
- Les pages qui affichent un secret ou un formulaire de mot de passe ne sont jamais mises en cache.
"""

from functools import wraps

import segno
from django.contrib import messages
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.tokens import default_token_generator
from django.shortcuts import redirect, render
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from django.utils.safestring import mark_safe
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts import services, totp
from accounts.authentication import (
    SESSION_SECRET,
    check_password_safely,
    clear_failures,
    clear_pre_mfa,
    complete_login,
    consume_code,
    email_fingerprint,
    enroll,
    find_user,
    is_fully_logged_in,
    is_locked,
    lock_minutes_for,
    pre_mfa_state,
    register_failure,
    safe_next_url,
    start_pre_mfa,
)
from accounts.forms import (
    LOGIN_FAILED_MESSAGE,
    TOO_MANY_ATTEMPTS_MESSAGE,
    LoginForm,
    PasswordChangeForm,
    PasswordResetRequestForm,
    SetPasswordForm,
    TotpCodeForm,
)
from core import security
from core.models import SiteSettings, StaffUser

# ---------------------------------------------------------------------------
# Limites de débit (nombre de demandes autorisées par fenêtre de temps)
# ---------------------------------------------------------------------------

# Méthodes acceptées par les pages à formulaire (HEAD : certains outils de contrôle de liens l'utilisent).
PAGE_METHODS = ["GET", "HEAD", "POST"]

RATE_WINDOW_SECONDS = 600  # 10 minutes
# Connexion : large pour l'adresse IP (tout un service peut partager la même adresse
# publique), plus serrée pour une adresse e-mail donnée.
LOGIN_IP_LIMIT = 40
LOGIN_EMAIL_LIMIT = 10
# Codes de double authentification.
MFA_IP_LIMIT = 60
MFA_USER_LIMIT = 10
# Changement de mot de passe : protège l'« ancien mot de passe » contre un essai en série.
PASSWORD_CHANGE_LIMIT = 10
# Liens de réinitialisation et d'invitation invalides (jetons devinés au hasard).
INVALID_LINK_LIMIT = 20
# Demandes de réinitialisation : fenêtre d'une heure. Peu par adresse e-mail, pour qu'on ne
# puisse pas inonder la boîte d'un agent de messages.
RESET_WINDOW_SECONDS = 3600
RESET_IP_LIMIT = 10
RESET_EMAIL_LIMIT = 3

BAD_CODE_MESSAGE = (
    "Ce code n'est pas valable ou a déjà été utilisé. Attendez que l'application en affiche un nouveau "
    "(il change toutes les 30 secondes), puis saisissez-le."
)
BAD_SETUP_CODE_MESSAGE = (
    "Ce code n'est pas valable. Vérifiez que vous avez bien ajouté le compte dans l'application, "
    "que l'heure de votre téléphone est réglée automatiquement, puis saisissez le code qui s'affiche."
)
PRE_MFA_EXPIRED_MESSAGE = (
    "Votre tentative de connexion a expiré. Pour votre sécurité, saisissez de nouveau votre mot de passe."
)


# ---------------------------------------------------------------------------
# Outils communs
# ---------------------------------------------------------------------------


def _ip(request):
    """Adresse IP pour les compteurs (jamais vide : une clé « inconnue » partagée vaut mieux que pas de limite)."""
    return request.client_ip or "inconnue"


def _too_many(request, template, context, scope):
    """Réponse « trop de tentatives » (429), avec une seule trace dans le journal par fenêtre et par adresse."""
    if security.allow(f"{scope}-blocked:{_ip(request)}", 1, RATE_WINDOW_SECONDS):
        security.log_event("rate_limited", request, scope=scope)
    form = context.get("form")
    if form is not None:
        form.add_error(None, TOO_MANY_ATTEMPTS_MESSAGE)
    response = render(request, template, context, status=429)
    response["Retry-After"] = str(RATE_WINDOW_SECONDS)
    return response


def agent_required(view):
    """Réserve une page aux agents VRAIMENT connectés (mot de passe ET double authentification).

    C'est une seconde barrière : core.middleware.StaffAreaMiddleware bloque déjà toute
    page de /gestion/ sans double authentification validée. Si quelqu'un ajoutait un jour
    une adresse dans la liste des pages publiques du middleware, cette vue resterait protégée.
    """

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not is_fully_logged_in(request):
            return redirect("accounts:login")
        return view(request, *args, **kwargs)

    return wrapper


def _pre_mfa_user(request):
    """Agent en cours de connexion : renvoie (agent, None) ou (None, redirection vers la connexion)."""
    user, expired = pre_mfa_state(request)
    if user is None:
        if expired:
            messages.error(request, PRE_MFA_EXPIRED_MESSAGE)
        return None, redirect("accounts:login")
    return user, None


# ---------------------------------------------------------------------------
# Connexion : e-mail et mot de passe
# ---------------------------------------------------------------------------


@never_cache
@sensitive_post_parameters("password")
@require_http_methods(PAGE_METHODS)
def login_view(request):
    """Première étape : e-mail et mot de passe. Aucune connexion réelle à ce stade."""
    next_url = safe_next_url(request, request.POST.get("suite") or request.GET.get("suite"))
    if is_fully_logged_in(request):
        return redirect(next_url or "staff:home")
    if request.method != "POST":
        return render(request, "accounts/login.html", {"form": LoginForm(), "next_url": next_url})

    form = LoginForm(request.POST)
    context = {"form": form, "next_url": next_url}
    # Le compteur par adresse IP compte toute tentative, même un formulaire incomplet.
    if not security.allow(f"login-ip:{_ip(request)}", LOGIN_IP_LIMIT, RATE_WINDOW_SECONDS):
        return _too_many(request, "accounts/login.html", context, "login")
    if not form.is_valid():
        return render(request, "accounts/login.html", context)

    email = form.cleaned_data["email"]
    fingerprint = email_fingerprint(email)
    # Même réponse que le compte existe ou non : le compteur par e-mail s'applique aux deux cas.
    if not security.allow(f"login-email:{fingerprint}", LOGIN_EMAIL_LIMIT, RATE_WINDOW_SECONDS):
        return _too_many(request, "accounts/login.html", context, "login-email")

    user = find_user(email)
    success, reason = check_password_safely(user, form.cleaned_data["password"])
    if not success:
        locked_now = register_failure(user) if reason == "bad_password" else False
        security.log_event("login_failed", request, user=user, reason=reason, email_fp=fingerprint)
        if locked_now:
            security.log_event(
                "account_locked",
                request,
                user=user,
                minutes=lock_minutes_for(user.failed_logins),
                failures=user.failed_logins,
            )
        # Message unique : il ne dit ni si le compte existe, ni s'il est inactif ou verrouillé.
        form.add_error(None, LOGIN_FAILED_MESSAGE)
        return render(request, "accounts/login.html", context)

    start_pre_mfa(request, user, next_url)
    security.log_event("login_password_ok", request, user=user)
    return redirect("accounts:mfa_verify" if user.has_mfa else "accounts:mfa_setup")


# ---------------------------------------------------------------------------
# Double authentification
# ---------------------------------------------------------------------------


@never_cache
@sensitive_post_parameters("code")
@require_http_methods(PAGE_METHODS)
def mfa_verify(request):
    """Seconde étape pour un agent déjà inscrit : code de l'application d'authentification."""
    user, redirection = _pre_mfa_user(request)
    if user is None:
        return redirection
    if not user.has_mfa:
        return redirect("accounts:mfa_setup")
    if request.method != "POST":
        return render(request, "accounts/mfa_verify.html", {"form": TotpCodeForm(), "pending_user": user})

    form = TotpCodeForm(request.POST)
    context = {"form": form, "pending_user": user}
    if (
        not security.allow(f"mfa-ip:{_ip(request)}", MFA_IP_LIMIT, RATE_WINDOW_SECONDS)
        or not security.allow(f"mfa-user:{user.pk}", MFA_USER_LIMIT, RATE_WINDOW_SECONDS)
        or is_locked(user)
    ):
        return _too_many(request, "accounts/mfa_verify.html", context, "mfa")
    if not form.is_valid():
        return render(request, "accounts/mfa_verify.html", context)

    result = consume_code(user, form.cleaned_data["code"])
    if result == "ok":
        next_url = complete_login(request, user)
        return redirect(next_url or "staff:home")

    # Un échec de code compte comme un échec de mot de passe (verrouillage progressif).
    locked_now = register_failure(user)
    security.log_event("mfa_replay" if result == "replay" else "mfa_failed", request, user=user)
    if locked_now:
        security.log_event(
            "account_locked",
            request,
            user=user,
            minutes=lock_minutes_for(user.failed_logins),
            failures=user.failed_logins,
        )
        clear_pre_mfa(request)
        messages.error(request, TOO_MANY_ATTEMPTS_MESSAGE)
        return redirect("accounts:login")
    # Même message pour un code faux, périmé ou déjà utilisé.
    form.add_error("code", BAD_CODE_MESSAGE)
    return render(request, "accounts/mfa_verify.html", context)


def qr_code_svg(uri):
    """Code QR de l'adresse « otpauth:// » sous forme de SVG à insérer dans la page.

    mark_safe est sans danger ici : le SVG est produit par segno à partir de notre propre
    adresse et ne contient que des tracés (aucun texte saisi par un visiteur).
    """
    code = segno.make(uri, error="m", micro=False)
    svg = code.svg_inline(
        scale=5, border=2, dark="#28262a", light="#ffffff", omitsize=True, svgclass="qr-code", lineclass=None
    )
    return mark_safe(svg)  # noqa: S308


@never_cache
@sensitive_post_parameters("code")
@require_http_methods(PAGE_METHODS)
def mfa_setup(request):
    """Première connexion : activation de la double authentification.

    Cette page n'est ouverte qu'aux agents qui n'ont PAS encore de double authentification :
    sinon, quelqu'un qui connaîtrait le mot de passe pourrait remplacer le téléphone de l'agent.
    """
    user, redirection = _pre_mfa_user(request)
    if user is None:
        return redirection
    if user.has_mfa:
        return redirect("accounts:mfa_verify")

    # Le secret reste le même si la page est rechargée (sinon le code QR déjà scanné deviendrait faux).
    # Il est conservé dans la session côté serveur, jamais dans un cookie lisible.
    secret = request.session.get(SESSION_SECRET)
    if not secret:
        secret = totp.generate_secret()
        request.session[SESSION_SECRET] = secret

    form = TotpCodeForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        if not security.allow(f"mfa-ip:{_ip(request)}", MFA_IP_LIMIT, RATE_WINDOW_SECONDS) or not security.allow(
            f"mfa-user:{user.pk}", MFA_USER_LIMIT, RATE_WINDOW_SECONDS
        ):
            return render_setup(request, user, secret, form, too_many=True)
        if form.is_valid():
            if enroll(user, secret, form.cleaned_data["code"]):
                security.log_event("mfa_enrolled", request, user=user)
                next_url = complete_login(request, user)
                messages.success(request, "La double authentification est activée. Vous êtes connecté(e).")
                return redirect(next_url or "staff:home")
            user.refresh_from_db()
            if user.has_mfa:  # activée entre-temps depuis un autre onglet
                return redirect("accounts:mfa_verify")
            security.log_event("mfa_setup_failed", request, user=user)
            form.add_error("code", BAD_SETUP_CODE_MESSAGE)
    return render_setup(request, user, secret, form)


def render_setup(request, user, secret, form, too_many=False):
    """Affiche la page d'activation (secret en texte + code QR)."""
    site = SiteSettings.load()
    uri = totp.provisioning_uri(secret, user.email, site.organization_name)
    context = {
        "form": form,
        "pending_user": user,
        "secret_text": totp.format_secret(secret),
        "qr_svg": qr_code_svg(uri),
    }
    if too_many:
        return _too_many(request, "accounts/mfa_setup.html", context, "mfa")
    return render(request, "accounts/mfa_setup.html", context)


# ---------------------------------------------------------------------------
# Déconnexion et changement de mot de passe (agent connecté)
# ---------------------------------------------------------------------------


@require_POST
def logout_view(request):
    """Déconnexion. POST uniquement : un simple lien (ou une image piégée) ne doit pas déconnecter."""
    if request.user.is_authenticated:
        security.log_event("logout", request, user=request.user)
    logout(request)  # vide entièrement la session
    messages.success(request, "Vous avez bien été déconnecté(e).")
    return redirect("accounts:login")


@never_cache
@sensitive_post_parameters("old_password", "new_password1", "new_password2")
@require_http_methods(PAGE_METHODS)
@agent_required
def password_change(request):
    """Changement du mot de passe par un agent connecté (l'ancien mot de passe est exigé)."""
    user = request.user
    if request.method != "POST":
        return render(request, "accounts/password_change.html", {"form": PasswordChangeForm(user)})

    form = PasswordChangeForm(user, request.POST)
    context = {"form": form}
    if not security.allow(f"password-change:{user.pk}", PASSWORD_CHANGE_LIMIT, RATE_WINDOW_SECONDS):
        return _too_many(request, "accounts/password_change.html", context, "password-change")
    if not form.is_valid():
        return render(request, "accounts/password_change.html", context)

    form.save()
    # Les autres sessions de cet agent sont invalidées (l'empreinte du mot de passe a changé),
    # mais celle-ci est conservée : l'agent n'a pas à se reconnecter.
    update_session_auth_hash(request, user)
    security.log_event("password_changed", request, user=user)
    messages.success(request, "Votre mot de passe a été modifié.")
    return redirect("accounts:password_change")


# ---------------------------------------------------------------------------
# Mot de passe oublié, réinitialisation, invitation
# ---------------------------------------------------------------------------


@never_cache
@require_http_methods(PAGE_METHODS)
def password_reset_request(request):
    """Demande d'un lien de réinitialisation. La réponse est la même que le compte existe ou non."""
    if request.method != "POST":
        return render(request, "accounts/password_reset_request.html", {"form": PasswordResetRequestForm()})

    form = PasswordResetRequestForm(request.POST)
    context = {"form": form}
    if not security.allow(f"reset-ip:{_ip(request)}", RESET_IP_LIMIT, RESET_WINDOW_SECONDS):
        return _too_many(request, "accounts/password_reset_request.html", context, "reset")
    if not form.is_valid():
        return render(request, "accounts/password_reset_request.html", context)

    email = form.cleaned_data["email"]
    fingerprint = email_fingerprint(email)
    user = find_user(email)
    if not security.allow(f"reset-email:{fingerprint}", RESET_EMAIL_LIMIT, RESET_WINDOW_SECONDS):
        # Trop de demandes pour cette adresse : on n'envoie rien, sans le dire.
        security.log_event("password_reset_throttled", request, email_fp=fingerprint)
    else:
        security.log_event("password_reset_requested", request, email_fp=fingerprint)
        if user is not None and user.is_active:
            services.send_password_reset(user, request)
    return redirect("accounts:password_reset_sent")


@never_cache
@require_safe
def password_reset_sent(request):
    """Confirmation affichée après toute demande, quel que soit le résultat."""
    return render(request, "accounts/password_reset_sent.html")


def user_from_link(uidb64, token):
    """Agent actif désigné par un lien de réinitialisation ou d'invitation encore valable, sinon None.

    Le jeton (django.contrib.auth.tokens) est lié au mot de passe actuel, à la dernière connexion
    et à l'heure : il cesse de fonctionner dès qu'il a servi, qu'une connexion a eu lieu ou
    après 3 jours (PASSWORD_RESET_TIMEOUT).
    """
    try:
        pk = int(force_str(urlsafe_base64_decode(uidb64)))
    except (TypeError, ValueError, OverflowError, UnicodeDecodeError):
        return None
    if not 0 < pk < 2**62:
        return None
    user = StaffUser.objects.filter(pk=pk, is_active=True).first()
    if user is None or not default_token_generator.check_token(user, token):
        return None
    return user


def _choose_password(request, uidb64, token, invitation):
    """Mécanique commune à la réinitialisation et à l'invitation : choix d'un nouveau mot de passe."""
    user = user_from_link(uidb64, token)
    if user is None:
        # Limite les essais au hasard, et reste muet sur la raison (expiré, déjà utilisé, inconnu…).
        if not security.allow(f"link-invalid:{_ip(request)}", INVALID_LINK_LIMIT, RATE_WINDOW_SECONDS):
            return _too_many(request, "accounts/too_many.html", {}, "link")
        security.log_event("link_invalid", request, purpose="invitation" if invitation else "reset")
        return render(request, "accounts/link_invalid.html", {"invitation": invitation})

    context = {"invitation": invitation, "link_user": user}
    if request.method != "POST":
        return render(request, "accounts/password_set.html", {**context, "form": SetPasswordForm(user)})

    form = SetPasswordForm(user, request.POST)
    if not form.is_valid():
        return render(request, "accounts/password_set.html", {**context, "form": form})

    form.save()
    # Un nouveau mot de passe lève un éventuel verrouillage : la personne vient de prouver
    # qu'elle contrôle la boîte e-mail. La double authentification, elle, n'est JAMAIS touchée.
    clear_failures(user)
    if invitation:
        security.log_event("invitation_accepted", request, user=user)
        start_pre_mfa(request, user)
        messages.success(
            request, "Votre mot de passe est enregistré. Il reste une étape\u00a0: la double authentification."
        )
        return redirect("accounts:mfa_verify" if user.has_mfa else "accounts:mfa_setup")

    security.log_event("password_reset_done", request, user=user)
    request.session.flush()  # aucune session ouverte dans ce navigateur n'est conservée
    messages.success(request, "Votre mot de passe a été modifié. Connectez-vous avec le nouveau mot de passe.")
    return redirect("accounts:login")


@never_cache
@sensitive_post_parameters("new_password1", "new_password2")
@require_http_methods(PAGE_METHODS)
def password_reset_confirm(request, uidb64, token):
    """Lien reçu par e-mail après « Mot de passe oublié »."""
    return _choose_password(request, uidb64, token, invitation=False)


@never_cache
@sensitive_post_parameters("new_password1", "new_password2")
@require_http_methods(PAGE_METHODS)
def invitation(request, uidb64, token):
    """Lien reçu par e-mail à la création du compte : mot de passe, puis activation de la double authentification."""
    return _choose_password(request, uidb64, token, invitation=True)
