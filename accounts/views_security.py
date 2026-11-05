"""Vues de la sécurité des comptes : codes de secours de la double authentification.

- mfa_recovery    : étape 2 d'une connexion avec un compte LOCAL ou après le retour de Microsoft (compte OIDC) :
                    un code de secours à la place du code TOTP (téléphone perdu, cassé ou oublié). Même étape
                    intermédiaire revérifiée (accounts.views._pre_mfa_user), mêmes limites de débit, mêmes compteurs
                    d'échecs et même verrouillage que le code TOTP (accounts.views.mfa_verify).
- recovery_codes  : page « Codes de secours » de l'agent connecté : nombre de codes restants, nouveaux codes
                    après un code TOTP valable, et affichage UNIQUE des codes générés à l'activation.
- mfa_change_phone : page « Changer de téléphone » de l'agent connecté (nouveau téléphone ou second téléphone),
                    après une preuve récente de double authentification ; les codes de secours ne changent pas.
La page « Connexion avec l'annuaire et un code de secours » est dans accounts/views.py (ldap_recovery_login_view),
car elle partage tout le déroulé de la page avec le code TOTP.
Logique des codes : accounts/recovery.py.
"""

from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from accounts import devices, recent_proof, recovery, services, totp
from accounts.authentication import clear_pre_mfa, complete_login, consume_code, lock_minutes_for, safe_next_url
from accounts.forms import TOO_MANY_ATTEMPTS_MESSAGE, RecoveryCodeForm, TotpCodeForm
from accounts.views import (
    BAD_CODE_MESSAGE,
    MFA_IP_LIMIT,
    MFA_USER_LIMIT,
    PAGE_METHODS,
    RATE_WINDOW_SECONDS,
    _ip,
    _pre_mfa_user,
    _too_many,
    agent_required,
    login_page_for,
    qr_code_svg,
    recovery_login_message,
)
from core import security, timeutils
from core.models import SiteSettings, StaffUser

BAD_RECOVERY_CODE_MESSAGE = (
    "Ce code de secours n'est pas valable ou a déjà été utilisé. Vérifiez votre saisie\u00a0; chaque code ne sert "
    "qu'une fois."
)
CODES_GENERATED_MESSAGE = "Vos nouveaux codes de secours sont prêts. Les anciens ne fonctionnent plus."


def _mfa_limits_reached(request, user):
    """Mêmes compteurs que le code TOTP (accounts.views.mfa_verify) : par adresse IP, par compte, verrouillage."""
    return (
        not security.allow(f"mfa-ip:{_ip(request)}", MFA_IP_LIMIT, RATE_WINDOW_SECONDS)
        or not security.allow(f"mfa-user:{user.pk}", MFA_USER_LIMIT, RATE_WINDOW_SECONDS)
        or devices.is_locked(request, user)
    )


def _log_lock(request, user, locked_now):
    if locked_now:
        security.log_event(
            "account_locked",
            request,
            user=user,
            minutes=lock_minutes_for(user.failed_logins),
            failures=user.failed_logins,
        )


@never_cache
@sensitive_post_parameters("recovery_code")
@require_http_methods(PAGE_METHODS)
def mfa_recovery(request):
    """Étape 2 avec un code de secours : après le mot de passe (compte local) ou le retour de Microsoft (compte OIDC).

    Toujours par _pre_mfa_user : l'étape intermédiaire est revérifiée comme pour le code TOTP (un compte basculé ou
    relié ailleurs entre-temps n'y entre pas)."""
    template = "accounts/mfa_recovery.html"
    user, redirection = _pre_mfa_user(request)
    if user is None:
        return redirection
    if not user.has_mfa:
        return redirect("accounts:mfa_setup")
    restart_url = login_page_for(user.auth_source)
    if request.method != "POST":
        return render(request, template, {"form": RecoveryCodeForm(), "pending_user": user, "restart_url": restart_url})

    form = RecoveryCodeForm(request.POST)
    context = {"form": form, "pending_user": user, "restart_url": restart_url}
    if _mfa_limits_reached(request, user):
        return _too_many(request, template, context, "mfa")
    if not form.is_valid():
        return render(request, template, context)

    result = recovery.consume(user, form.cleaned_data["recovery_code"])
    if result == recovery.OK:
        recovery.record_use(request, user)
        next_url = complete_login(request, user)
        recovery_login_message(request, user)
        return redirect(next_url or "staff:home")

    # Un échec compte comme un échec de code TOTP (même compteur, même verrouillage progressif).
    locked_now = devices.register_failure(request, user)
    kind = "mfa_replay" if result == recovery.REPLAY else "mfa_failed"
    security.log_event(kind, request, user=user, method="recovery_code")
    _log_lock(request, user, locked_now)
    if locked_now:
        clear_pre_mfa(request)
        messages.error(request, TOO_MANY_ATTEMPTS_MESSAGE)
        return redirect(restart_url)
    form.add_error("recovery_code", BAD_RECOVERY_CODE_MESSAGE)
    return render(request, template, context)


@never_cache
@sensitive_post_parameters("code")
@require_http_methods(PAGE_METHODS)
@agent_required
def recovery_codes(request):
    """Page « Codes de secours » de l'agent connecté.

    GET : codes générés à l'activation (montrés une fois, puis retirés de la session), sinon le nombre de codes
    restants et le formulaire de régénération. POST : nouveaux codes, après un code TOTP valable (nouvelle preuve
    de possession du téléphone : une session volée ne suffit pas). Les codes s'affichent dans la réponse même,
    sans passer par la base ni par la session.
    """
    template = "accounts/recovery_codes.html"
    user = request.user
    next_url = safe_next_url(request, request.GET.get("suite"))
    context = {"next_url": next_url, "low_remaining": recovery.LOW_REMAINING}
    if request.method != "POST":
        codes = recovery.pop_pending(request)
        if codes:
            security.log_event("recovery_codes_shown", request, user=user)
            context.update(codes=codes, first_time=True, generated_at=timeutils.now())
            return render(request, template, context)
        return render(request, template, {**context, **_status(user), "form": TotpCodeForm()})

    form = TotpCodeForm(request.POST)
    context.update(_status(user), form=form)
    if _mfa_limits_reached(request, user):
        return _too_many(request, template, context, "mfa")
    if not form.is_valid():
        return render(request, template, context)
    result = consume_code(user, form.cleaned_data["code"])
    if result != "ok":
        locked_now = devices.register_failure(request, user)
        kind = "mfa_replay" if result == "replay" else "mfa_failed"
        security.log_event(kind, request, user=user, context="recovery_codes")
        _log_lock(request, user, locked_now)
        form.add_error("code", BAD_CODE_MESSAGE)
        return render(request, template, context)

    codes = recovery.generate(user)
    security.log_event("recovery_codes_generated", request, user=user, reason="regenerated")
    messages.success(request, CODES_GENERATED_MESSAGE)
    return render(
        request, template, {"codes": codes, "first_time": False, "next_url": None, "generated_at": timeutils.now()}
    )


def _status(user):
    return {"remaining": recovery.remaining(user), "has_codes": recovery.has_codes(user)}


# ---------------------------------------------------------------------------
# « Changer de téléphone » (audit ux-agents#6)
# ---------------------------------------------------------------------------

# Nouveau secret en attente de confirmation : gardé dans la session (chiffrée côté serveur, comme celui de
# l'activation, core/session_serializer.py), jamais dans un cookie lisible.
PHONE_SECRET = "phone_change_secret"
PHONE_SECRET_OWNER = "phone_change_owner"
PHONE_SECRET_AT = "phone_change_at"
# Le nouveau code QR reste valable 15 minutes (le temps d'installer l'application et de scanner).
PHONE_SECRET_SECONDS = 15 * 60
BAD_NEW_PHONE_CODE_MESSAGE = (
    "Ce code ne correspond pas au nouveau code QR. Vérifiez que vous avez bien ajouté le compte affiché sur cette "
    "page dans l'application du nouveau téléphone, puis saisissez le code qu'elle affiche maintenant."
)
PHONE_CHANGED_MESSAGE = (
    "Votre nouveau téléphone est enregistré : utilisez désormais ses codes pour vous connecter. Vos codes de "
    "secours ne changent pas."
)


def _pending_phone_secret(request, user):
    """Nouveau secret de cette session pour ce compte, s'il a moins de PHONE_SECRET_SECONDS ; sinon None."""
    if request.session.get(PHONE_SECRET_OWNER) != user.pk:
        return None
    created = request.session.get(PHONE_SECRET_AT)
    if not isinstance(created, (int, float)) or timeutils.now().timestamp() - created > PHONE_SECRET_SECONDS:
        return None
    return request.session.get(PHONE_SECRET) or None


def _forget_phone_secret(request):
    for key in (PHONE_SECRET, PHONE_SECRET_OWNER, PHONE_SECRET_AT):
        request.session.pop(key, None)


def _save_new_phone(user, secret, step):
    """Enregistre le nouveau secret. Seulement si la double authentification est TOUJOURS active : une
    réinitialisation par l'administrateur faite pendant ce temps n'est jamais annulée par cette page."""
    return StaffUser.objects.filter(pk=user.pk, is_active=True, totp_confirmed_at__isnull=False).update(
        totp_secret=secret, totp_last_step=step, totp_confirmed_at=timeutils.now()
    )


@never_cache
@sensitive_post_parameters("code")
@require_http_methods(PAGE_METHODS)
@agent_required
def mfa_change_phone(request):
    """Page « Changer de téléphone » de l'agent connecté (nouveau téléphone, ou un second).

    1. Preuve récente de double authentification (accounts/recent_proof.py) : la connexion de moins de 5 minutes
       (avec un code de secours si l'ancien téléphone est perdu), sinon le code de l'application actuelle.
    2. Nouveau code QR et sa clé ; le premier code du nouveau téléphone confirme l'enregistrement.
    Les codes de secours ne changent pas. L'agent reçoit un e-mail d'information (sans lien), comme pour un mot de
    passe modifié. Avant cette page, il fallait demander à un administrateur une réinitialisation, qui supprime aussi
    les codes de secours (et l'administrateur ne peut pas la faire pour son propre compte).
    """
    user = request.user
    template = "accounts/mfa_change_phone.html"
    context = {"can_enter_code": recent_proof.can_enter_code(user), "minutes": PHONE_SECRET_SECONDS // 60}
    if not user.has_mfa:
        # Compte sans code d'application (compte Microsoft dispensé du code) : rien à changer ici.
        return render(request, template, {**context, "no_app": True})

    proven = recent_proof.is_recent(request)
    if request.method == "POST" and request.POST.get("etape") == "preuve":
        form = TotpCodeForm(request.POST)
        if form.is_valid():
            result = recent_proof.check_code(request, form.cleaned_data["code"], "phone_change")
            if result == recent_proof.OK:
                return redirect("accounts:mfa_change_phone")
            message = (
                BAD_CODE_MESSAGE
                if result == recent_proof.INVALID
                else "Trop de codes saisis. Patientez un quart d'heure avant de réessayer."
            )
            form.add_error("code", message)
        return render(request, template, {**context, "step": "proof", "form": form})

    secret = _pending_phone_secret(request, user)
    if secret is None:
        if not proven:
            return render(request, template, {**context, "step": "proof", "form": TotpCodeForm()})
        secret = totp.generate_secret()
        request.session[PHONE_SECRET] = secret
        request.session[PHONE_SECRET_OWNER] = user.pk
        request.session[PHONE_SECRET_AT] = timeutils.now().timestamp()

    form = TotpCodeForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        if not security.allow(f"mfa-user:{user.pk}", MFA_USER_LIMIT, RATE_WINDOW_SECONDS):
            return _too_many(request, "accounts/too_many.html", {}, "mfa")
        if form.is_valid():
            step = totp.verify(secret, form.cleaned_data["code"])
            if step is not None and _save_new_phone(user, secret, step):
                _forget_phone_secret(request)
                security.log_event("mfa_phone_changed", request, user=user)
                services.notify_phone_changed(user)
                messages.success(request, PHONE_CHANGED_MESSAGE)
                return redirect("staff:home")
            if step is not None:
                # Double authentification réinitialisée entre-temps par un administrateur : rien n'est enregistré.
                _forget_phone_secret(request)
                messages.error(
                    request,
                    "Votre double authentification vient d'être réinitialisée par un administrateur : suivez "
                    "les instructions de l'e-mail qu'il vous a fait envoyer.",
                )
                return redirect("staff:home")
            form.add_error("code", BAD_NEW_PHONE_CODE_MESSAGE)
    site = SiteSettings.load()
    uri = totp.provisioning_uri(secret, user.email, site.organization_name)
    return render(
        request,
        template,
        {
            **context,
            "step": "scan",
            "form": form,
            "secret_text": totp.format_secret(secret),
            "secret_raw": secret,
            "otpauth_uri": uri,
            "qr_svg": qr_code_svg(uri),
        },
    )
