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

Connexion avec l'ANNUAIRE de la collectivité (LDAP / Active Directory, facultative ;
docs/cadrage/05-connexion-annuaire.md, sections 4 et 11.2) : UNE SEULE page de connexion pour tous les
agents (version 0.7.0-rc10). Un compte de l'annuaire y donne EN UN SEUL ENVOI son adresse, le mot de passe de sa
session et son code (ou un code de secours) : le code est vérifié AVANT tout échange avec l'annuaire, puis le mot de
passe est vérifié par l'annuaire (budget d'échecs du compte), puis le code est consommé et l'agent connecté (audit du
21/12/2026, AUT-01 : règle d'or de la section 4.1 rétablie).
- ldap_activation : première connexion par le lien reçu par e-mail : mot de passe de session,
                    puis activation de la double authentification (mfa_setup), comme une invitation.
- ldap_login, ldap_recovery : anciennes adresses, renvoyées vers la page commune.
Pages absentes (404) tant que RESCO_LDAP_URI est vide. Un compte de l'annuaire n'a pas de mot de passe
local : changement de mot de passe, « mot de passe oublié », réinitialisation et invitation ne le concernent pas.

Règles de ce fichier
--------------------
- Aucun message d'erreur ne dit si une adresse e-mail correspond à un compte.
- Les compteurs de limitation de débit (core.security.allow) sont consultés AVANT de
  vérifier un mot de passe ou un code : un script ne peut pas essayer indéfiniment.
- Les pages qui affichent un secret ou un formulaire de mot de passe ne sont jamais mises en cache.
"""

import datetime as dt
import time
from functools import wraps
from urllib.parse import quote

import segno
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.hashers import check_password
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from django.utils.safestring import mark_safe
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts import devices, directory, ip_limits, recovery, services, totp
from accounts.authentication import (
    ENROLLMENT_SECONDS,
    LDAP_BAD_PASSWORD,
    LDAP_IDENTITY_MISMATCH,
    LDAP_MISCONFIGURED,
    LDAP_NOT_FOUND,
    LDAP_OK,
    LDAP_REFUSED,
    LDAP_SUSPENDED,
    LDAP_UNAVAILABLE,
    PURPOSE_ACTIVATION,
    SESSION_SECRET,
    SESSION_SECRET_AT,
    SESSION_SECRET_OWNER,
    SESSION_USER,
    check_ldap_password,
    check_password_safely,
    clear_failures,
    clear_pre_mfa,
    complete_login,
    consume_code,
    dummy_password_hash,
    email_fingerprint,
    enroll,
    find_user,
    is_fully_logged_in,
    is_locked,
    lock_minutes_for,
    mark_pre_mfa_activation,
    may_enroll_phone,
    pre_mfa_proof,
    pre_mfa_proof_holds,
    pre_mfa_state,
    safe_next_url,
    start_pre_mfa,
)
from accounts.forms import (
    LDAP_OUT_OF_SERVICE_MESSAGE,
    LDAP_PASSWORD_REFUSED_MESSAGE,
    LOGIN_FAILED_MESSAGE,
    PHONE_ACTIVATION_REFUSED_MESSAGE,
    TOO_MANY_ATTEMPTS_MESSAGE,
    LdapActivationForm,
    LoginForm,
    PasswordChangeForm,
    PasswordResetRequestForm,
    PhoneActivationForm,
    SetPasswordForm,
    TotpCodeForm,
    ldap_attempt_message,
    ldap_suspended_message,
    login_code_kind,
)
from accounts.tokens import (
    RESET_LINK_SECONDS,
    cancel_token_generator,
    invitation_token_generator,
    phone_token_generator,
    reset_token_generator,
    token_age_seconds,
)
from core import security, timeutils
from core.models import SecurityEvent, SiteSettings, StaffUser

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
# Durée minimale de la réponse à « Mot de passe oublié », que l'adresse soit celle d'un agent ou non : préparer
# l'e-mail (jeton, gabarits, file d'envoi, journal) prend une dizaine de millisecondes de plus, ce qui trahissait
# les adresses des agents. La réponse attend donc toujours au moins cette durée, bien au-delà du pire cas mesuré.
# Nulle en test (comme le hachage rapide des mots de passe) : les tests qui la vérifient la fixent eux-mêmes.
RESET_RESPONSE_SECONDS = 0.0 if settings.RESCO_ENV == "test" else 0.5
# Activation d'un compte de l'annuaire par lien : mots de passe essayés par compte (en plus du compteur par adresse IP).
LDAP_ACTIVATION_LIMIT = 10
# Lien d'activation du téléphone d'un compte local : mots de passe essayés par compte sur cette page, et e-mails
# d'activation demandés depuis la page de connexion (par compte, par heure : pas d'inondation de la boîte).
PHONE_ACTIVATION_LIMIT = 10
ACTIVATION_MAIL_LIMIT = 3
ACTIVATION_MAIL_WINDOW_SECONDS = 3600
# Événements d'alerte de l'annuaire (ldap_unavailable…) : au plus 3 par type et par fenêtre de 10 minutes,
# pour qu'une panne ou une attaque ne remplisse pas le journal (section 13.1).
LDAP_ALERT_LIMIT = 3

BAD_CODE_MESSAGE = (
    "Ce code n'est pas valable ou a déjà été utilisé. Attendez que l'application en affiche un nouveau "
    "(il change toutes les 30 secondes), puis saisissez-le."
)
# Annuaire indisponible après un code de secours juste : l'agent doit savoir que ce code ne resservira pas.
RECOVERY_CODE_SPENT_MESSAGE = (
    "Le code de secours que vous venez de saisir est maintenant utilisé\u00a0: pour l'essai suivant, prenez-en un "
    "autre, ou le code de l'application."
)
BAD_SETUP_CODE_MESSAGE = (
    "Ce code n'est pas valable. Vérifiez que vous avez bien ajouté le compte dans l'application, "
    "que l'heure de votre téléphone est réglée automatiquement, puis saisissez le code qui s'affiche."
)
PRE_MFA_EXPIRED_MESSAGE = (
    "Votre tentative de connexion a expiré. Pour votre sécurité, saisissez de nouveau votre mot de passe."
)
ACTIVATION_MAIL_LIMIT_MESSAGE = (
    "Plusieurs e-mails d'activation ont déjà été envoyés à votre adresse dans l'heure. Ouvrez le plus récent "
    "(regardez aussi dans les courriers indésirables), ou réessayez dans une heure."
)
PASSWORD_MANAGED_BY_DIRECTORY_MESSAGE = (
    "Votre mot de passe est géré par l'annuaire de la collectivité\u00a0: adressez-vous à la DSI."
)
LDAP_ACTIVATION_OK_MESSAGE = (
    "Le mot de passe de votre session est reconnu. Il reste une étape\u00a0: la double authentification."
)
PASSWORD_MANAGED_BY_MICROSOFT_MESSAGE = (
    "Votre mot de passe est celui de votre compte Microsoft de la collectivité\u00a0: il se change auprès de la DSI."
)
OIDC_PRE_MFA_EXPIRED_MESSAGE = (
    "Votre tentative de connexion a expiré. Pour votre sécurité, reconnectez-vous avec votre compte Microsoft."
)
# Compte Microsoft pas encore activé (étape ouverte par le lien reçu par e-mail) : la page de connexion le refuserait
# (« pas encore activé »), seul le lien rouvre l'étape.
OIDC_ACTIVATION_EXPIRED_MESSAGE = (
    "Votre activation a expiré. Pour votre sécurité, rouvrez le lien reçu par e-mail et connectez-vous de nouveau "
    "avec votre compte Microsoft. Si le lien n'est plus valable, demandez un nouvel e-mail à votre administrateur."
)
LDAP_ACTIVATION_EXPIRED_MESSAGE = (
    "Votre activation a expiré. Pour votre sécurité, rouvrez le lien reçu par e-mail et saisissez de nouveau le "
    "mot de passe de votre session. Si le lien n'est plus valable, demandez un nouvel e-mail à votre administrateur."
)
# Étape intermédiaire qui ne vaut plus rien (pre_mfa_proof_holds) : message de la page de connexion où l'on revient.
PRE_MFA_EXPIRED_MESSAGES = {
    "accounts:oidc_login": OIDC_PRE_MFA_EXPIRED_MESSAGE,
}

# Motif du journal (login_failed.reason) pour chaque refus de check_ldap_password (section 4.5).
# « refused » (compte désactivé ou modifié pendant la tentative) est traité à part.
LDAP_FAILURE_REASONS = {
    LDAP_SUSPENDED: "ldap_locked",
    LDAP_BAD_PASSWORD: "ldap_bad_password",
    LDAP_UNAVAILABLE: "ldap_unavailable",
    LDAP_NOT_FOUND: "ldap_not_found",
    LDAP_MISCONFIGURED: "ldap_misconfigured",
    LDAP_IDENTITY_MISMATCH: "ldap_identity_mismatch",
}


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
    pending_pk = request.session.get(SESSION_USER)  # lu AVANT : pre_mfa_state vide la session à l'expiration
    user, expired = pre_mfa_state(request)
    if user is None:
        # Compte de l'annuaire (étape ouverte par le lien d'activation) : il n'a ni mot de passe local ni encore de
        # code, seul le lien d'activation rouvre l'étape (section 4.3). Si la fonction a été désactivée entre-temps :
        # la page locale, comme pour tout autre compte.
        if (
            expired
            and services.directory_enabled()
            and StaffUser.objects.filter(
                pk=pending_pk, is_active=True, auth_source=StaffUser.AuthSource.LDAP, totp_secret=""
            ).exists()
        ):
            messages.error(request, LDAP_ACTIVATION_EXPIRED_MESSAGE)
            return None, redirect("accounts:login")
        # Compte Microsoft (OIDC) : il n'a pas de mot de passe local ; on le renvoie vers sa propre page. Pas encore
        # activé (étape ouverte par le lien reçu par e-mail) : seul le lien rouvre l'étape, la page de connexion le
        # refuserait (accounts.views_oidc._finish_login) ; le message le dit.
        if expired and services.oidc_enabled():
            account = StaffUser.objects.filter(
                pk=pending_pk, is_active=True, auth_source=StaffUser.AuthSource.OIDC
            ).first()
            if account is not None:
                messages.error(
                    request, OIDC_PRE_MFA_EXPIRED_MESSAGE if account.has_mfa else OIDC_ACTIVATION_EXPIRED_MESSAGE
                )
                return None, redirect("accounts:oidc_login")
        if expired:
            messages.error(request, PRE_MFA_EXPIRED_MESSAGE)
        return None, redirect("accounts:login")
    if not pre_mfa_proof_holds(request, user):
        # Le compte a été basculé, relié à une autre entrée de l'annuaire ou à un autre compte Microsoft, ou sa double
        # authentification réinitialisée depuis la première étape (accounts.authentication.pre_mfa_proof_holds) :
        # l'étape ne vaut plus rien. Retour à la page où elle avait commencé.
        return None, _step_lost(request, user)
    return user, None


def _step_lost(request, user, flush=False):
    """Étape intermédiaire qui ne vaut plus rien : elle est fermée, avec un message, et la personne revient à la page
    de connexion où elle avait commencé. `flush` : la session entière est vidée (voir mfa_setup)."""
    proof = pre_mfa_proof(request) or {}
    source = proof.get("source") if proof.get("pk") == user.pk else user.auth_source
    page = login_page_for(source)
    message = PRE_MFA_EXPIRED_MESSAGES.get(page, PRE_MFA_EXPIRED_MESSAGE)
    if source == StaffUser.AuthSource.LDAP and not user.has_mfa:
        message = LDAP_ACTIVATION_EXPIRED_MESSAGE  # compte de l'annuaire pas encore activé : seul le lien rouvre
    if page == "accounts:oidc_login" and not user.has_mfa:
        message = OIDC_ACTIVATION_EXPIRED_MESSAGE  # compte Microsoft pas encore activé : seul le lien rouvre l'étape
    if flush:
        request.session.flush()
    else:
        clear_pre_mfa(request)
    messages.error(request, message)
    return redirect(page)


def login_page_for(source):
    """Page de connexion d'un mode de connexion : celle du compte Microsoft si la fonction est activée, sinon la page
    commune (comptes locaux ET comptes de l'annuaire, depuis la version 0.7.0-rc10)."""
    if source == StaffUser.AuthSource.OIDC and services.oidc_enabled():
        return "accounts:oidc_login"
    return "accounts:login"


# ---------------------------------------------------------------------------
# Connexion : e-mail et mot de passe
# ---------------------------------------------------------------------------


@never_cache
@sensitive_post_parameters("password", "code")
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
    # Compteur par adresse IP (accounts/ip_limits.py) : tout essai est compté d'avance, même un formulaire incomplet,
    # puis rendu si le mot de passe est bon ; un appareil reconnu pour le compte saisi n'est pas compté.
    email_typed = ip_limits.login_email(request)
    if not ip_limits.reserve(request, "login", LOGIN_IP_LIMIT, RATE_WINDOW_SECONDS, email=email_typed):
        return _too_many(request, "accounts/login.html", context, "login")
    if not form.is_valid():
        return render(request, "accounts/login.html", context)

    email = form.cleaned_data["email"]
    fingerprint = email_fingerprint(email)
    # Même réponse que le compte existe ou non : le compteur par e-mail s'applique aux deux cas. Seul un appareil
    # reconnu pour ce compte y échappe (n'importe qui peut épuiser ce compteur : accounts/devices.py).
    if not devices.bypasses_email_limit(request, email) and not security.allow(
        f"login-email:{fingerprint}", LOGIN_EMAIL_LIMIT, RATE_WINDOW_SECONDS
    ):
        return _too_many(request, "accounts/login.html", context, "login-email")

    user = find_user(email)
    if _uses_directory(user):
        return _directory_first_step(request, user, form, context, fingerprint, next_url)
    # Verrouillage et échecs : ceux de l'appareil s'il est reconnu pour ce compte, sinon ceux du compte.
    with devices.lock_as_seen_by(request, user):
        success, reason = check_password_safely(user, form.cleaned_data["password"])
    if not success:
        locked_now = devices.register_failure(request, user) if reason == "bad_password" else False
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

    ip_limits.refund(request, "login")
    security.log_event("login_password_ok", request, user=user)
    method, code = login_code_kind(form.cleaned_data.get("code", ""))
    if method is not None and user.has_mfa:
        # Compte local qui a déjà donné son code sur cette page (champ affiché quand l'annuaire est activé) : même
        # contrôle que la page du code (compteurs, verrouillage), sans lui faire saisir une seconde fois.
        if not ip_limits.reserve(request, "mfa", MFA_IP_LIMIT, RATE_WINDOW_SECONDS, user=user) or not security.allow(
            f"mfa-user:{user.pk}", MFA_USER_LIMIT, RATE_WINDOW_SECONDS
        ):
            return _too_many(request, "accounts/login.html", context, "mfa")
        if _consume_login_code(request, user, method, code):
            ip_limits.refund(request, "mfa")
            return _finish_login_with_code(request, user, method, next_url)
        locked_now = devices.register_failure(request, user)
        security.log_event("mfa_failed", request, user=user, method=method)
        _log_account_locked(request, user, locked_now)
        if locked_now:
            form.add_error(None, TOO_MANY_ATTEMPTS_MESSAGE)
            return render(request, "accounts/login.html", context)
        start_pre_mfa(request, user, next_url)
        messages.error(request, BAD_CODE_MESSAGE)
        return redirect("accounts:mfa_verify")
    start_pre_mfa(request, user, next_url)
    return redirect("accounts:mfa_verify" if user.has_mfa else "accounts:mfa_setup")


def _uses_directory(user):
    """Compte de l'annuaire, la fonction étant activée : son mot de passe est vérifié par l'annuaire, sur la même
    page de connexion que les comptes locaux (une seule page pour tous les agents, version 0.7.0-rc10)."""
    return user is not None and user.auth_source == StaffUser.AuthSource.LDAP and services.directory_enabled()


@sensitive_variables("password", "code")
def _directory_first_step(request, user, form, context, fingerprint, next_url):
    """Connexion d'un compte de l'annuaire sur la page de connexion commune, EN UN SEUL ENVOI : adresse, mot de passe
    de session et code (docs/cadrage/05-connexion-annuaire.md, §4.1 et §4.2 ; audit du 21/12/2026, AUT-01).

    Règle d'or : le mot de passe ne part vers l'annuaire QUE pour quelqu'un qui a donné un code valable de l'agent
    (code de l'application ou code de secours). Avant cela, aucun échange avec l'annuaire :
    - compte désactivé, verrouillé (trop de codes faux) ou pas encore activé (première connexion : par le lien reçu par
      e-mail), code absent ou faux : message UNIQUE de la page, avec l'empreinte factice (même temps de réponse qu'un
      compte local, AUT-07) ; un code faux compte comme un échec de code (verrouillage progressif du compte) ;
    - puis le mot de passe est vérifié par l'annuaire, dans la limite du budget d'échecs du compte (section 8.3) : une
      suite de mauvais mots de passe ne bloque jamais la session Windows de l'agent ;
    - le code est CONSOMMÉ avant l'envoi : un code, un seul mot de passe envoyé à l'annuaire (un mot de passe refusé
      « brûle » le code ; deux envois simultanés du même code, un seul passe) ;
    - mot de passe accepté : l'agent est connecté.

    Compteurs : par adresse IP (comme la page du code), mais pas par compte avant la preuve du code : sinon n'importe
    qui pourrait, avec des codes faux, bloquer l'agent même sur son appareil reconnu (relecture de AUT-01). Le compteur
    par adresse e-mail et le verrouillage progressif, dont l'appareil reconnu est exempté, suffisent.
    """
    password = form.cleaned_data["password"]
    method, code = login_code_kind(form.cleaned_data.get("code", ""))
    with devices.lock_as_seen_by(request, user):
        reason = _ldap_account_refusal(user)
    if reason is None and method is not None and not ip_limits.reserve(
        request, "mfa", MFA_IP_LIMIT, RATE_WINDOW_SECONDS, user=user
    ):
        _dummy_password_check(password)
        return _too_many(request, "accounts/login.html", context, "mfa")
    if reason is None:
        if method is None:
            reason = "ldap_code_missing" if not form.cleaned_data.get("code") else "ldap_bad_code"
        elif not user.has_mfa or not _consume_login_code(request, user, method, code):
            reason = "ldap_bad_code"  # faux, ou déjà utilisé
    if reason is not None:
        _dummy_password_check(password)
        if reason == "ldap_bad_code":
            locked_now = devices.register_failure(request, user)
            security.log_event("mfa_failed", request, user=user, source="ldap", method=method or "unknown")
            _log_account_locked(request, user, locked_now)
        security.log_event("login_failed", request, user=user, reason=reason, source="ldap", email_fp=fingerprint)
        form.add_error(None, LOGIN_FAILED_MESSAGE)
        return render(request, "accounts/login.html", context)
    ip_limits.refund(request, "mfa")  # code juste : seuls les échecs restent comptés (AUT-03)
    # ===== Le second facteur est prouvé : le mot de passe peut partir vers l'annuaire. =====
    outcome, errors = _check_directory_password(request, user, password, email_fp=fingerprint)
    if errors:
        # Seules une panne de l'annuaire ou une erreur de réglage ont leur propre message (l'agent doit prévenir
        # son administrateur). Mot de passe refusé, accès suspendu, entrée plus reconnue : message UNIQUE, comme un
        # compte local verrouillé (le journal garde le motif exact).
        if outcome not in (LDAP_UNAVAILABLE, LDAP_MISCONFIGURED):
            errors = [LOGIN_FAILED_MESSAGE]
        elif method == "recovery":
            errors = [*errors, RECOVERY_CODE_SPENT_MESSAGE]
        for message in errors:
            form.add_error(None, message)
        return render(request, "accounts/login.html", context)
    ip_limits.refund(request, "login")
    security.log_event("login_password_ok", request, user=user, source="ldap")
    return _finish_login_with_code(request, user, method, next_url)


def _consume_login_code(request, user, method, code):
    """Vérifie et consomme le code. Un code de secours utilisé est aussitôt noté au journal et signalé à l'agent, que
    la connexion aboutisse ensuite ou non : il ne pourra plus servir."""
    if method == "totp":
        return consume_code(user, code) == "ok"
    if recovery.consume(user, code) != recovery.OK:
        return False
    recovery.record_use(request, user)
    return True


def _finish_login_with_code(request, user, method, next_url):
    """Connexion complète après un code accepté sur la page de connexion (étape L : start_pre_mfa puis
    complete_login dans la même requête : purge de la session, seul appel à login())."""
    start_pre_mfa(request, user, next_url)
    destination = complete_login(request, user)
    if method == "recovery":
        recovery_login_message(request, user)
    return redirect(destination or "staff:home")


def _log_account_locked(request, user, locked_now):
    if locked_now:
        security.log_event(
            "account_locked",
            request,
            user=user,
            minutes=lock_minutes_for(user.failed_logins),
            failures=user.failed_logins,
        )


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
    restart_url = login_page_for(user.auth_source)
    if request.method != "POST":
        context = {"form": TotpCodeForm(), "pending_user": user, "restart_url": restart_url}
        return render(request, "accounts/mfa_verify.html", context)

    form = TotpCodeForm(request.POST)
    context = {"form": form, "pending_user": user, "restart_url": restart_url}
    if (
        not ip_limits.reserve(request, "mfa", MFA_IP_LIMIT, RATE_WINDOW_SECONDS, user=user)
        or not security.allow(f"mfa-user:{user.pk}", MFA_USER_LIMIT, RATE_WINDOW_SECONDS)
        or devices.is_locked(request, user)
    ):
        return _too_many(request, "accounts/mfa_verify.html", context, "mfa")
    if not form.is_valid():
        return render(request, "accounts/mfa_verify.html", context)

    result = consume_code(user, form.cleaned_data["code"])
    if result == "ok":
        ip_limits.refund(request, "mfa")
        next_url = complete_login(request, user)
        return redirect(next_url or "staff:home")

    # Un échec de code compte comme un échec de mot de passe (verrouillage progressif ; appareil reconnu :
    # compteur de l'appareil, accounts/devices.py).
    locked_now = devices.register_failure(request, user)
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
        return redirect(restart_url)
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
    Et l'enregistrement d'un téléphone demande une preuve de la boîte e-mail (lien d'invitation, d'activation ou de
    réinitialisation ; accounts.authentication.may_enroll_phone) : un compte local qui arrive ici avec son seul mot de
    passe voit la page qui lui envoie le lien d'activation (_activation_by_email).
    """
    user, redirection = _pre_mfa_user(request)
    if user is None:
        return redirection
    if user.has_mfa:
        return redirect("accounts:mfa_verify")
    if not may_enroll_phone(request, user):
        return _activation_by_email(request, user)

    # Le secret reste le même si la page est rechargée (sinon le code QR déjà scanné deviendrait faux), et quand la
    # même personne se reconnecte dans ce navigateur (accounts.authentication.start_pre_mfa). Il est conservé dans la
    # session côté serveur (chiffré : core/session_serializer.py), jamais dans un cookie lisible.
    secret = request.session.get(SESSION_SECRET) if request.session.get(SESSION_SECRET_OWNER) == user.pk else None
    if not secret:
        secret = totp.generate_secret()
        request.session[SESSION_SECRET] = secret
        request.session[SESSION_SECRET_OWNER] = user.pk
        request.session[SESSION_SECRET_AT] = timeutils.now().timestamp()
        # Trace de chaque nouveau code QR : un second code QR pour la même activation (autre navigateur, étape
        # expirée) est signalé à l'agent, qui a peut-être déjà ajouté le premier dans son application.
        security.log_event("mfa_setup_started", request, user=user)

    form = TotpCodeForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        if not ip_limits.reserve(request, "mfa", MFA_IP_LIMIT, RATE_WINDOW_SECONDS, user=user) or not security.allow(
            f"mfa-user:{user.pk}", MFA_USER_LIMIT, RATE_WINDOW_SECONDS
        ):
            return render_setup(request, user, secret, form, too_many=True)
        if form.is_valid():
            if enroll(user, secret, form.cleaned_data["code"]):
                ip_limits.refund(request, "mfa")
                security.log_event("mfa_enrolled", request, user=user)
                next_url = complete_login(request, user)
                # Codes de secours : montrés une fois, sur leur propre page (imprimable sans l'agenda), avec le bouton
                # « J'ai noté mes codes, continuer » qui mène à la page demandée au départ.
                recovery.issue_on_enrollment(request, user)
                messages.success(request, "La double authentification est activée. Vous êtes connecté(e).")
                codes_url = reverse("accounts:recovery_codes")
                if next_url:
                    codes_url += f"?suite={quote(next_url, safe='/')}"
                return redirect(codes_url)
            user.refresh_from_db()
            if user.has_mfa:  # activée entre-temps depuis un autre onglet
                return redirect("accounts:mfa_verify")
            if not pre_mfa_proof_holds(request, user):
                # Compte basculé ou relié ailleurs PENDANT cet envoi (enroll a refusé l'écriture) : l'étape ne vaut
                # plus rien. switch_auth_source a déjà supprimé cette session en base (end_sessions) : on la vide
                # entièrement, car l'enregistrer modifiée ferait répondre « 400 » à Django (session interrompue).
                return _step_lost(request, user, flush=True)
            if not may_enroll_phone(request, user):
                # Liens annulés par l'administrateur PENDANT cet envoi : il faut le lien le plus récent.
                return _activation_by_email(request, user)
            security.log_event("mfa_setup_failed", request, user=user)
            form.add_error("code", BAD_SETUP_CODE_MESSAGE)
    return render_setup(request, user, secret, form)


def _qr_codes_shown(user, before=None):
    """Nombre de codes QR tirés pour ce compte depuis sa dernière activation ou réinitialisation (avant `before`,
    datetime, s'il est donné)."""
    since = SecurityEvent.objects.filter(user=user, kind__in=("mfa_reset", "mfa_enrolled")).aggregate(
        last=Max("at")
    )["last"]
    shown = SecurityEvent.objects.filter(user=user, kind="mfa_setup_started")
    if since is not None:
        shown = shown.filter(at__gt=since)
    if before is not None:
        shown = shown.filter(at__lt=before)
    return shown.count()


def _qr_replaced(request, user):
    """Vrai si le code QR de CE navigateur a été tiré après un autre (autre navigateur, essai précédent) : l'agent a
    peut-être ajouté l'autre dans son application, ses codes ne marcheront pas. Faux pour le navigateur dont la clé est
    la plus ancienne, même si un autre code QR a été tiré ensuite ailleurs : la clé qu'il montre est la bonne."""
    drawn_at = request.session.get(SESSION_SECRET_AT)
    if isinstance(drawn_at, bool) or not isinstance(drawn_at, (int, float)):
        # Clé tirée avant la mise à jour (heure inconnue) : règle d'avant, sur le nombre de codes QR tirés.
        return _qr_codes_shown(user) > 1
    before = dt.datetime.fromtimestamp(drawn_at, tz=dt.UTC)
    return _qr_codes_shown(user, before=before) > 0


def render_setup(request, user, secret, form, too_many=False):
    """Affiche la page d'activation (secret en texte + code QR + lien pour l'application du téléphone)."""
    site = SiteSettings.load()
    uri = totp.provisioning_uri(secret, user.email, site.organization_name)
    context = {
        "form": form,
        "pending_user": user,
        "secret_text": totp.format_secret(secret),
        # Clé sans espaces (bouton « Copier la clé ») et adresse « otpauth:// » (bouton « Ajouter à mon application »,
        # pour qui lit la page sur le téléphone même) : rien de plus que la clé déjà affichée.
        "secret_raw": secret,
        "otpauth_uri": uri,
        "qr_svg": qr_code_svg(uri),
        "qr_replaced": _qr_replaced(request, user),
        # Arrivée par un lien reçu par e-mail (invitation, activation…) : « Activation », sinon « Connexion ».
        "via_link": (pre_mfa_proof(request) or {}).get("purpose") == PURPOSE_ACTIVATION,
        "minutes": ENROLLMENT_SECONDS // 60,
        "restart_url": login_page_for(user.auth_source),
    }
    if too_many:
        return _too_many(request, "accounts/mfa_setup.html", context, "mfa")
    return render(request, "accounts/mfa_setup.html", context)


def _activation_by_email(request, user):
    """Compte local arrivé sur mfa_setup avec son seul mot de passe : le téléphone s'enregistre par le lien reçu par
    e-mail. La page explique et envoie ce lien sur demande (bouton) ; ouvert dans ce même navigateur pendant l'étape,
    le lien mène directement au code QR (mfa_activation).

    Lien déjà ouvert dans ce navigateur, puis annulé ou remplacé par l'administrateur (activation_proof_current) : la
    page le dit, et invite à ouvrir l'e-mail le plus récent."""
    template = "accounts/mfa_setup_email.html"
    proof = pre_mfa_proof(request) or {}
    link_replaced = proof.get("pk") == user.pk and proof.get("purpose") == PURPOSE_ACTIVATION
    context = {
        "pending_user": user,
        "restart_url": login_page_for(user.auth_source),
        "sent": False,
        "link_replaced": link_replaced,
    }
    if request.method == "POST" and request.POST.get("action") == "envoyer-lien":
        # Compteur à part : un envoi réussi ne doit pas entamer le budget d'échecs « mfa-ip » du site (AUT-03).
        if not security.allow(
            f"activation-mail-ip:{_ip(request)}", MFA_IP_LIMIT, RATE_WINDOW_SECONDS
        ) or not security.allow(
            f"activation-mail:{user.pk}", ACTIVATION_MAIL_LIMIT, ACTIVATION_MAIL_WINDOW_SECONDS
        ):
            if security.allow(f"activation-mail-blocked:{user.pk}", 1, ACTIVATION_MAIL_WINDOW_SECONDS):
                security.log_event("rate_limited", request, user=user, scope="activation-mail")
            context["limit_message"] = ACTIVATION_MAIL_LIMIT_MESSAGE
            return render(request, template, context, status=429)
        if services.links_blocked(user):
            # Adresse changée par un tiers il y a peu, blocage réglé (constat d'audit DRO-02) : rien n'est envoyé,
            # sans le dire, comme pour « Mot de passe oublié ».
            security.log_event("links_blocked_after_email_change", request, user=user)
        else:
            services.send_mfa_activation(user, request, origin="agent")
        context["sent"] = True
    return render(request, template, context)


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
    if not user.is_local:
        # Compte de l'annuaire ou Microsoft : pas de mot de passe local. Redirection AVANT toute lecture du formulaire.
        oidc_account = user.auth_source == StaffUser.AuthSource.OIDC
        message = PASSWORD_MANAGED_BY_MICROSOFT_MESSAGE if oidc_account else PASSWORD_MANAGED_BY_DIRECTORY_MESSAGE
        messages.error(request, message)
        return redirect("staff:home")
    if request.method != "POST":
        return render(request, "accounts/password_change.html", {"form": PasswordChangeForm(user)})

    form = PasswordChangeForm(user, request.POST)
    context = {"form": form}
    if not security.allow(f"password-change:{user.pk}", PASSWORD_CHANGE_LIMIT, RATE_WINDOW_SECONDS):
        return _too_many(request, "accounts/password_change.html", context, "password-change")
    if not form.is_valid():
        return render(request, "accounts/password_change.html", context)

    if not _save_local_password(form, user):
        # Compte relié à l'annuaire ou à un compte Microsoft pendant le changement : la base a refusé le mot de passe
        # local (ses sessions, celle-ci comprise, ont été fermées par la bascule). Message selon le mode relu en base.
        oidc_now = StaffUser.objects.filter(pk=user.pk, auth_source=StaffUser.AuthSource.OIDC).exists()
        message = PASSWORD_MANAGED_BY_MICROSOFT_MESSAGE if oidc_now else PASSWORD_MANAGED_BY_DIRECTORY_MESSAGE
        messages.error(request, message)
        return redirect("staff:home")
    # Les autres sessions de cet agent sont invalidées (l'empreinte du mot de passe a changé),
    # mais celle-ci est conservée : l'agent n'a pas à se reconnecter.
    update_session_auth_hash(request, user)
    security.log_event("password_changed", request, user=user)
    services.notify_password_changed(user, request)
    messages.success(request, "Votre mot de passe a été modifié. Un e-mail de confirmation vous a été envoyé.")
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

    started = time.monotonic()
    email = form.cleaned_data["email"]
    fingerprint = email_fingerprint(email)
    user = find_user(email)
    if not security.allow(f"reset-email:{fingerprint}", RESET_EMAIL_LIMIT, RESET_WINDOW_SECONDS):
        # Trop de demandes pour cette adresse : on n'envoie rien, sans le dire.
        security.log_event("password_reset_throttled", request, email_fp=fingerprint)
    else:
        security.log_event("password_reset_requested", request, email_fp=fingerprint)
        # Compte de l'annuaire : son mot de passe se change auprès de la DSI. Aucun e-mail, et la même réponse
        # et le même journal que pour une adresse inconnue (section 11.2).
        if user is not None and user.is_active and user.is_local and services.links_blocked(user):
            # Adresse changée par un tiers il y a peu, blocage réglé (constat d'audit DRO-02) : rien n'est envoyé,
            # sans le dire (même réponse qu'une adresse inconnue).
            security.log_event("links_blocked_after_email_change", request, user=user)
        elif user is not None and user.is_active and user.is_local:
            services.send_password_reset(user, request)
    _pad_response(started, RESET_RESPONSE_SECONDS)
    return redirect("accounts:password_reset_sent")


def _pad_response(started, seconds):
    """Attend que `seconds` secondes se soient écoulées depuis `started` (horloge monotone) : même durée de réponse
    quel que soit le travail fait, pour ne rien révéler de l'existence d'un compte."""
    remaining = seconds - (time.monotonic() - started)
    if remaining > 0:
        time.sleep(remaining)


@never_cache
@require_safe
def password_reset_sent(request):
    """Confirmation affichée après toute demande, quel que soit le résultat."""
    return render(request, "accounts/password_reset_sent.html")


def user_from_link(uidb64, token, source=StaffUser.AuthSource.LOCAL, generators=(invitation_token_generator,)):
    """Agent actif désigné par un lien reçu par e-mail encore valable, sinon None.

    Le jeton (accounts/tokens.py) est lié au mot de passe actuel, à la dernière connexion et à l'heure : il cesse de
    fonctionner dès qu'il a servi, qu'une connexion a eu lieu, ou après sa durée de validité (3 jours pour une
    invitation, 1 heure pour une réinitialisation, 24 heures pour l'activation du téléphone).
    `generators` : sortes de liens acceptées par la page (par défaut, l'invitation ; chaque sorte a son propre sel).
    `source` : seuls les comptes de ce mode de connexion sont acceptés. Par défaut, les comptes LOCAUX
    (réinitialisation, invitation) : un lien de mot de passe forgé pour un compte de l'annuaire est un
    lien invalide. La page d'activation de l'annuaire demande source="ldap".
    """
    try:
        pk = int(force_str(urlsafe_base64_decode(uidb64)))
    except (TypeError, ValueError, OverflowError, UnicodeDecodeError):
        return None
    if not 0 < pk < 2**62:
        return None
    user = StaffUser.objects.filter(pk=pk, is_active=True, auth_source=source).first()
    if user is None or not any(generator.check_token(user, token) for generator in generators):
        return None
    return user


def _password_link_user(uidb64, token, invitation):
    """Compte d'un lien qui permet de choisir un mot de passe : invitation (3 jours), ou réinitialisation (1 heure).

    La page de réinitialisation accepte aussi le lien d'activation du téléphone d'un compte qui n'a pas encore de double
    authentification (cette page-là propose « Mot de passe oublié ? Choisissez-en un nouveau » avec le même jeton),
    mais seulement pendant la durée d'un lien de réinitialisation (RESET_LINK_SECONDS, 1 heure) : sur cette page, il
    permet de choisir un mot de passe SANS connaître l'actuel, comme un lien de réinitialisation (relecture du chantier
    9). Au-delà, la page d'activation renvoie vers « Mot de passe oublié » (mfa_activation).
    """
    if invitation:
        return user_from_link(uidb64, token, generators=(invitation_token_generator,))
    user = user_from_link(uidb64, token, generators=(reset_token_generator,))
    if user is None:
        user = user_from_link(uidb64, token, generators=(phone_token_generator,))
        if user is not None and (user.has_mfa or not _young_enough_to_reset(token)):
            return None
    return user


def _young_enough_to_reset(token):
    """Jeton (déjà vérifié) de moins de RESET_LINK_SECONDS : il peut servir à choisir un nouveau mot de passe."""
    age = token_age_seconds(token)
    return age is not None and age <= RESET_LINK_SECONDS


def _invalid_link(request, purpose, invitation):
    """Page « lien invalide ». Limite les essais au hasard, et reste muette sur la raison (expiré, déjà
    utilisé, inconnu, compte d'un autre mode de connexion…).

    Le conseil affiché dépend seulement de l'adresse demandée (`purpose`), jamais de l'état du compte : un lien
    d'activation de l'annuaire renvoie vers la page de connexion (« Mot de passe oublié »
    n'envoie rien à un compte de l'annuaire), les autres liens vers « Mot de passe oublié ».
    """
    if not security.allow(f"link-invalid:{_ip(request)}", INVALID_LINK_LIMIT, RATE_WINDOW_SECONDS):
        return _too_many(request, "accounts/too_many.html", {}, "link")
    security.log_event("link_invalid", request, purpose=purpose)
    context = {
        "invitation": invitation,
        "ldap_activation": purpose == "ldap_activation",
        "oidc_activation": purpose == "oidc_activation",
        "mfa_activation": purpose == "mfa_activation",
    }
    return render(request, "accounts/link_invalid.html", context)


def _save_local_password(form, user):
    """Enregistre le nouveau mot de passe local choisi dans `form`. Renvoie False si le compte a été relié à
    l'annuaire ou à un compte Microsoft pendant l'enregistrement (le calcul de l'empreinte prend un moment) : la base
    refuse alors tout mot de passe local (contrainte staffuser_ldap_no_password), et la page répond sans erreur 500."""
    try:
        # Point de sauvegarde : si la base refuse, la suite de la requête (journal, limitation) peut encore écrire.
        with transaction.atomic():
            form.save()
    except IntegrityError:
        if StaffUser.objects.filter(pk=user.pk, auth_source=StaffUser.AuthSource.LOCAL).exists():
            raise  # compte toujours local : une autre erreur, jamais masquée
        return False
    return True


def _choose_password(request, uidb64, token, invitation):
    """Mécanique commune à la réinitialisation et à l'invitation : choix d'un nouveau mot de passe.

    Comptes locaux seulement (user_from_link) : un compte de l'annuaire n'a pas de mot de passe local.
    Un compte qui n'a pas encore de double authentification (invitation, ou invitation expirée remplacée par
    « Mot de passe oublié », ou double authentification réinitialisée) enchaîne sur son activation : le lien prouve
    la boîte e-mail, comme une invitation (mark_pre_mfa_activation).
    """
    user = _password_link_user(uidb64, token, invitation)
    if user is None:
        return _invalid_link(request, "invitation" if invitation else "reset", invitation)

    # Premier mot de passe (invitation, ou invitation expirée remplacée par « Mot de passe oublié ») : la page
    # souhaite la bienvenue et annonce l'activation de la double authentification.
    context = {"invitation": invitation, "link_user": user, "first_password": not user.has_usable_password()}
    if request.method != "POST":
        return render(request, "accounts/password_set.html", {**context, "form": SetPasswordForm(user)})

    form = SetPasswordForm(user, request.POST)
    if not form.is_valid():
        return render(request, "accounts/password_set.html", {**context, "form": form})

    had_password = user.has_usable_password()
    if not _save_local_password(form, user):
        # Compte relié à l'annuaire pendant l'enregistrement : le lien ne vaut plus rien, comme après la bascule.
        return _invalid_link(request, "invitation" if invitation else "reset", invitation)
    # Un nouveau mot de passe lève un éventuel verrouillage : la personne vient de prouver
    # qu'elle contrôle la boîte e-mail. La double authentification, elle, n'est JAMAIS touchée.
    clear_failures(user)
    if not invitation:
        security.log_event("password_reset_done", request, user=user)
        if had_password:
            # Information de l'agent (constat d'audit) : un changement qu'il n'a pas fait ne passe pas inaperçu.
            services.notify_password_changed(user, request)
    if invitation or not user.has_mfa:
        if invitation:
            security.log_event("invitation_accepted", request, user=user)
        start_pre_mfa(request, user)
        mark_pre_mfa_activation(request)
        messages.success(
            request, "Votre mot de passe est enregistré. Il reste une étape\u00a0: la double authentification."
        )
        return redirect("accounts:mfa_verify" if user.has_mfa else "accounts:mfa_setup")

    request.session.flush()  # aucune session ouverte dans ce navigateur n'est conservée
    messages.success(request, "Votre mot de passe a été modifié. Connectez-vous avec le nouveau mot de passe.")
    return redirect("accounts:login")


@never_cache
@sensitive_post_parameters("new_password1", "new_password2")
@require_http_methods(PAGE_METHODS)
def password_reset_confirm(request, uidb64, token):
    """Lien reçu par e-mail après « Mot de passe oublié »."""
    return _choose_password(request, uidb64, token, invitation=False)


def _cancel_link_user(uidb64, token):
    """Compte local actif désigné par un lien d'annulation encore valable, et l'heure d'envoi du lien ; sinon
    (None, None). Jeton propre à l'annulation (accounts/tokens.py), indépendant du mot de passe."""
    try:
        pk = int(force_str(urlsafe_base64_decode(uidb64)))
    except (TypeError, ValueError, OverflowError, UnicodeDecodeError):
        return None, None
    if not 0 < pk < 2**62:
        return None, None
    user = StaffUser.objects.filter(pk=pk, is_active=True, auth_source=StaffUser.AuthSource.LOCAL).first()
    if user is None or not cancel_token_generator.check_token(user, token):
        return None, None
    return user, cancel_token_generator.issued_at(token)


def _cancel_state(user, issued):
    """État du compte depuis l'envoi du lien d'annulation : « changed » (mot de passe modifié depuis),
    « revoked » (liens déjà annulés, ou remplacés par un envoi plus récent), sinon « confirm »."""
    if issued is None:
        return "confirm"
    # À la seconde près, comme l'heure du jeton : un mot de passe enregistré dans la seconde de l'envoi (création du
    # compte, par exemple) n'est pas un changement fait APRÈS l'envoi.
    changed = user.password_changed_at
    if changed is not None and changed.replace(microsecond=0) > issued:
        return "changed"
    revoked = user.links_revoked_at
    if revoked is not None and revoked.replace(microsecond=0) > issued:
        return "revoked"
    return "confirm"


@never_cache
@require_http_methods(PAGE_METHODS)
def password_reset_cancel(request, uidb64, token):
    """« Je ne suis pas à l'origine de cette demande » : second lien de l'e-mail de réinitialisation.

    L'ouverture du lien (GET) ne fait QUE montrer un bouton : les logiciels de sécurité de la messagerie
    (Mailinblack, antivirus…) ouvrent souvent les liens des e-mails, et ne doivent pas annuler à la place de
    l'agent. Le bouton (POST) rend inutilisables tous les liens envoyés à ce compte ; le mot de passe actuel
    reste valable.

    Le lien a son propre jeton (accounts/tokens.py), qui reste vérifiable après l'utilisation du lien de
    réinitialisation : si le mot de passe a été modifié depuis l'envoi de l'e-mail, la page le dit, avec la date
    (constat d'audit : elle affirmait à tort « votre mot de passe n'a pas été modifié »). Les e-mails envoyés avant
    cette mise à jour portent encore l'ancien lien (même jeton que la réinitialisation) : il reste accepté.
    """
    user, issued = _cancel_link_user(uidb64, token)
    if user is None:
        # Lien envoyé avant la mise à jour (jeton de réinitialisation suivi de « annuler/ », 3 jours au plus), ou lien
        # de réinitialisation actuel suivi de « annuler/ » : il ne permet que d'annuler, comme le lien d'annulation.
        user = user_from_link(uidb64, token, generators=(invitation_token_generator, reset_token_generator))
    if user is None:
        if not security.allow(f"link-invalid:{_ip(request)}", INVALID_LINK_LIMIT, RATE_WINDOW_SECONDS):
            return _too_many(request, "accounts/too_many.html", {}, "link")
        security.log_event("link_invalid", request, purpose="reset_cancel")
        return render(request, "accounts/password_reset_cancel.html", {"state": "inactive"})
    state = _cancel_state(user, issued)
    if state == "changed":
        context = {"state": state, "changed_at": user.password_changed_at, "has_mfa": user.has_mfa}
        return render(request, "accounts/password_reset_cancel.html", context)
    if state == "revoked":
        return render(request, "accounts/password_reset_cancel.html", {"state": state})
    if request.method != "POST":
        return render(request, "accounts/password_reset_cancel.html", {"state": "confirm"})
    services.revoke_links(user)
    security.log_event("password_reset_cancelled", request, user=user)
    return render(request, "accounts/password_reset_cancel.html", {"state": "done"})


@never_cache
@sensitive_post_parameters("new_password1", "new_password2")
@require_http_methods(PAGE_METHODS)
def invitation(request, uidb64, token):
    """Lien reçu par e-mail à la création du compte : mot de passe, puis activation de la double authentification."""
    return _choose_password(request, uidb64, token, invitation=True)


@never_cache
@sensitive_post_parameters("password")
@require_http_methods(PAGE_METHODS)
def mfa_activation(request, uidb64, token):
    """Lien reçu par e-mail pour enregistrer le téléphone d'un compte local (double authentification réinitialisée,
    ou demandé depuis la page de connexion) : mot de passe, puis code QR (mfa_setup).

    Le lien prouve la boîte e-mail, le mot de passe prouve la personne. Ouvert dans le navigateur où le mot de passe
    vient d'être vérifié (même compte, étape en cours), il mène directement au code QR. Le lien meurt à la première
    connexion complète, après 24 heures, ou si le mot de passe ou l'adresse changent (accounts/tokens.py).
    """
    user = user_from_link(uidb64, token, generators=(phone_token_generator,))
    if user is None or user.has_mfa:
        return _invalid_link(request, "mfa_activation", invitation=False)
    pending, _expired = pre_mfa_state(request)
    if pending is not None and pending.pk == user.pk and pre_mfa_proof_holds(request, pending):
        mark_pre_mfa_activation(request)
        return redirect("accounts:mfa_setup")

    template = "accounts/mfa_activation.html"
    # « Mot de passe oublié ? » : le même jeton pendant 1 heure (_password_link_user), ensuite la demande d'un lien de
    # réinitialisation (valable 1 heure, envoyé à la même adresse).
    if _young_enough_to_reset(token):
        reset_url = reverse("accounts:password_reset_confirm", kwargs={"uidb64": uidb64, "token": token})
    else:
        reset_url = reverse("accounts:password_reset_request")
    if request.method != "POST":
        return render(request, template, {"form": PhoneActivationForm(), "link_user": user, "reset_url": reset_url})

    form = PhoneActivationForm(request.POST)
    context = {"form": form, "link_user": user, "reset_url": reset_url}
    if not ip_limits.reserve(request, "login", LOGIN_IP_LIMIT, RATE_WINDOW_SECONDS, user=user):
        return _too_many(request, template, context, "login")
    if not security.allow(f"phone-activation:{user.pk}", PHONE_ACTIVATION_LIMIT, RATE_WINDOW_SECONDS):
        return _too_many(request, template, context, "phone-activation")
    if not form.is_valid():
        return render(request, template, context)

    # Mêmes règles que la page de connexion : verrouillage et échecs de l'appareil s'il est reconnu, sinon du compte.
    with devices.lock_as_seen_by(request, user):
        success, reason = check_password_safely(user, form.cleaned_data["password"])
    if not success:
        locked_now = devices.register_failure(request, user) if reason == "bad_password" else False
        security.log_event("login_failed", request, user=user, reason=reason, purpose="activation")
        if locked_now:
            security.log_event(
                "account_locked",
                request,
                user=user,
                minutes=lock_minutes_for(user.failed_logins),
                failures=user.failed_logins,
            )
        form.add_error("password", PHONE_ACTIVATION_REFUSED_MESSAGE)
        return render(request, template, context)

    ip_limits.refund(request, "login")
    start_pre_mfa(request, user)
    mark_pre_mfa_activation(request)  # lien reçu par e-mail ET mot de passe : le téléphone peut être enregistré
    security.log_event("login_password_ok", request, user=user, purpose="activation")
    messages.success(request, "Votre mot de passe est reconnu. Il reste une étape\u00a0: enregistrer votre téléphone.")
    return redirect("accounts:mfa_setup")


# ---------------------------------------------------------------------------
# Connexion avec l'annuaire de la collectivité (LDAP / Active Directory)
# ---------------------------------------------------------------------------


def directory_required(view):
    """Les pages de l'annuaire n'existent pas (404) tant que la fonction est désactivée (RESCO_LDAP_URI vide).

    Ce contrôle passe AVANT celui de la méthode : la réponse est celle d'une adresse inconnue, quelle que soit
    la requête (GET, POST, PUT…).
    """

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not services.directory_enabled():
            raise Http404
        return view(request, *args, **kwargs)

    return wrapper


@sensitive_variables("password")
def _dummy_password_check(password):
    """Empreinte factice (même coût qu'une vraie vérification) : un refus avant le code prend à peu près
    le même temps, quel qu'en soit le motif (section 4.4)."""
    check_password(password, dummy_password_hash())


def _ldap_account_refusal(user):
    """Étape E : motif (pour le journal) pour lequel ce compte ne peut pas se connecter sur la page de
    l'annuaire, ou None. Aucun échange avec l'annuaire."""
    if user is None:
        return "unknown_account"
    if not user.is_active:
        return "inactive_account"
    if is_locked(user):
        return "locked_account"  # trop de codes faux (politique locale, inchangée)
    if user.auth_source != StaffUser.AuthSource.LDAP:
        return "not_ldap_account"  # compte local saisi sur cette page
    if not user.has_mfa:
        return "ldap_not_activated"  # première connexion : par le lien d'activation reçu par e-mail
    return None


def recovery_login_message(request, user):
    """Après une connexion avec un code de secours : codes restants, et conseil s'il en reste peu."""
    left = recovery.remaining(user)
    if left > recovery.LOW_REMAINING:
        messages.success(request, f"Code de secours accepté. Il vous reste {left}\u00a0codes de secours.")
    else:
        remaining_text = (
            "Vous n'avez plus aucun code de secours"
            if left == 0
            else f"Il ne vous reste que {left}\u00a0code{'s' if left > 1 else ''} de secours"
        )
        messages.warning(
            request,
            f"Code de secours accepté. {remaining_text}\u00a0: dès que vous "
            "retrouvez votre téléphone, générez-en de nouveaux (page «\u00a0Codes de secours\u00a0»). "
            "Téléphone perdu\u00a0: demandez à votre administrateur de réinitialiser votre double authentification.",
        )


def _log_ldap_alert(kind, request, user, **detail):
    """Événement d'alerte de l'annuaire (ldap_unavailable…), au plus LDAP_ALERT_LIMIT par type et par fenêtre."""
    if security.allow(f"ldap-log:{kind}", LDAP_ALERT_LIMIT, RATE_WINDOW_SECONDS):
        security.log_event(kind, request, user=user, **detail)


@sensitive_variables("password")
def _check_directory_password(request, user, password, **log_detail):
    """Étapes G à J (section 4.2) : mot de passe d'annuaire, vérifié dans la limite du budget du compte.

    Appelée par la page de connexion commune (compte activé) ou par un lien d'activation valable. Journalise le refus
    (login_failed et, selon le cas, un événement d'alerte). Renvoie (issue, messages) : l'issue est une valeur de
    accounts.authentication.LDAP_OUTCOMES ; les messages à afficher, vide si le mot de passe est accepté. Quand ce
    refus vient de suspendre l'accès (N-ième mot de passe refusé), le message « suspendu jusqu'à HH:MM » suit.
    `log_detail` : détails ajoutés à login_failed (empreinte de l'adresse saisie).
    """
    if not password.strip():
        # G. Mot de passe vide ou fait d'espaces : refusé sans aucun échange avec l'annuaire.
        security.log_event("login_failed", request, user=user, reason="ldap_bad_password", source="ldap", **log_detail)
        return LDAP_BAD_PASSWORD, [LDAP_PASSWORD_REFUSED_MESSAGE]
    try:
        # H, I, J : bail, liaison, enregistrement du sort du mot de passe (accounts.authentication).
        attempt = check_ldap_password(user, password)
    except Exception as error:  # noqa: BLE001 — refus fermé, jamais d'erreur 500 (section 4.5)
        # L'échec compté d'avance reste compté, et le bail expire seul ou la suspension posée d'avance au N-ième
        # mot de passe reste (comptage pessimiste, section 8.3).
        # Seul le nom de la classe est journalisé, jamais le texte de l'exception.
        _log_ldap_alert("ldap_config_error", request, user, problem="exception", error=type(error).__name__)
        security.log_event("login_failed", request, user=user, reason="ldap_misconfigured", source="ldap", **log_detail)
        return LDAP_MISCONFIGURED, [LDAP_OUT_OF_SERVICE_MESSAGE]

    if attempt.outcome == LDAP_OK:
        return LDAP_OK, []

    result = attempt.result  # None si l'annuaire n'a pas été appelé (compte refusé, accès suspendu)
    if result is None:
        # Audit du 21/12/2026, AUT-07 : refus sans échange avec l'annuaire (bail en cours, suspension, compte modifié)
        # : même coût qu'une vérification, pour que le temps de réponse ne dise rien de l'état du compte.
        _dummy_password_check(password)
    detail = result.detail if result is not None else ""  # valeur d'une liste blanche (accounts.directory)
    if attempt.outcome == LDAP_REFUSED:
        # Compte désactivé ou modifié depuis la vérification du code (ou du lien).
        reason = "not_ldap_account" if user.is_active else "inactive_account"
    elif result is not None and result.status == directory.SERVICE_REJECTED:
        reason = "ldap_service_rejected"
        _log_ldap_alert("ldap_service_rejected", request, user, step=detail.split("_")[0])
    else:
        reason = LDAP_FAILURE_REASONS.get(attempt.outcome, "ldap_misconfigured")
        if attempt.outcome == LDAP_UNAVAILABLE:
            _log_ldap_alert("ldap_unavailable", request, user, cause=detail)
        elif attempt.outcome == LDAP_IDENTITY_MISMATCH:
            _log_ldap_alert("ldap_identity_mismatch", request, user)
        elif reason == "ldap_misconfigured":
            _log_ldap_alert("ldap_config_error", request, user, problem=detail)
    if detail:
        log_detail["detail"] = detail
    security.log_event("login_failed", request, user=user, reason=reason, source="ldap", **log_detail)
    errors = [ldap_attempt_message(attempt)]
    if attempt.locked_now:
        # N-ième mot de passe refusé : l'accès par l'annuaire est suspendu (budget du compte, section 8.3).
        security.log_event(
            "account_locked",
            request,
            user=user,
            minutes=directory.lock_policy()[1],
            failures=user.ldap_failures,
            source="ldap",
        )
        errors.append(ldap_suspended_message(attempt.retry_at))
    return attempt.outcome, errors


def _show_directory_errors(form, outcome, errors):
    """Ajoute au formulaire les messages d'un refus de l'annuaire (après un code ou un lien valable).

    Le mot de passe refusé est relié au champ « Mot de passe de votre session » (accessibilité : le champ est
    marqué en erreur et le résumé d'erreurs mène à lui) ; les autres messages (suspension « jusqu'à HH:MM »,
    annuaire indisponible, compte plus reconnu…) restent généraux. Le message UNIQUE d'avant le code ne passe
    jamais par ici : il ne désigne aucun champ.
    """
    if outcome == LDAP_BAD_PASSWORD:
        form.add_error("password", errors[0])
        errors = errors[1:]
    for message in errors:
        form.add_error(None, message)


@directory_required
@require_safe
def ldap_login_view(request):
    """Ancienne page « Connexion avec l'annuaire » : la connexion se fait désormais sur la page commune à tous les
    agents (comptes locaux et comptes de l'annuaire). Les favoris et liens anciens y mènent, page de retour comprise."""
    return _to_common_login(request)


@directory_required
@require_safe
def ldap_recovery_login_view(request):
    """Ancienne page « code de secours » de l'annuaire : le code de secours se saisit après le mot de passe, sur la
    page commune (lien « Utiliser un code de secours » de l'étape du code)."""
    return _to_common_login(request)


def _to_common_login(request):
    target = reverse("accounts:login")
    next_url = safe_next_url(request, request.GET.get("suite"))
    if next_url:
        target += f"?suite={quote(next_url)}"
    return redirect(target)


@directory_required
@never_cache
@sensitive_post_parameters("password")
@require_http_methods(PAGE_METHODS)
def ldap_activation(request, uidb64, token):
    """Première connexion d'un compte de l'annuaire, par le lien reçu par e-mail (section 4.3).

    Le lien (jeton signé, valable 3 jours) prouve la possession de la boîte e-mail. Le mot de passe de session est
    ensuite vérifié par l'annuaire (mêmes étapes que la page de connexion : budget du compte, messages précis),
    puis l'agent active sa double authentification (mfa_setup), exactement comme après une invitation.
    C'est le SEUL chemin qui ouvre mfa_setup à un compte de l'annuaire. Le lien meurt à la première connexion
    complète (dernière connexion modifiée), après 3 jours, ou si l'adresse ou le mot de passe du compte changent.
    """
    user = user_from_link(uidb64, token, source=StaffUser.AuthSource.LDAP)
    if user is None or user.has_mfa:
        return _invalid_link(request, "ldap_activation", invitation=True)
    template = "accounts/ldap_activation.html"
    if request.method != "POST":
        return render(request, template, {"form": LdapActivationForm(), "link_user": user})

    form = LdapActivationForm(request.POST)
    context = {"form": form, "link_user": user}
    if not ip_limits.reserve(request, "login", LOGIN_IP_LIMIT, RATE_WINDOW_SECONDS, user=user):
        return _too_many(request, template, context, "login")
    if not security.allow(f"ldap-activation:{user.pk}", LDAP_ACTIVATION_LIMIT, RATE_WINDOW_SECONDS):
        return _too_many(request, template, context, "ldap-activation")
    if not form.is_valid():
        return render(request, template, context)

    outcome, errors = _check_directory_password(request, user, form.cleaned_data["password"])
    if outcome == LDAP_REFUSED:
        # Compte désactivé, relié à une autre entrée ou double authentification activée entre-temps :
        # ce lien ne vaut plus rien.
        return render(request, "accounts/link_invalid.html", {"invitation": True, "ldap_activation": True})
    if errors:
        _show_directory_errors(form, outcome, errors)
        return render(request, template, context)

    ip_limits.refund(request, "login")
    start_pre_mfa(request, user)
    mark_pre_mfa_activation(request)  # lien reçu par e-mail : seul chemin vers mfa_setup pour l'annuaire
    security.log_event("login_password_ok", request, user=user, source="ldap")
    messages.success(request, LDAP_ACTIVATION_OK_MESSAGE)
    return redirect("accounts:mfa_setup")
