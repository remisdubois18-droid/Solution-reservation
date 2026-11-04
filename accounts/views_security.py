"""Vues de la sécurité des comptes : codes de secours de la double authentification.

- mfa_recovery    : étape 2 d'une connexion avec un compte LOCAL ou après le retour de Microsoft (compte OIDC) :
                    un code de secours à la place du code TOTP (téléphone perdu, cassé ou oublié). Même étape
                    intermédiaire revérifiée (accounts.views._pre_mfa_user), mêmes limites de débit, mêmes compteurs
                    d'échecs et même verrouillage que le code TOTP (accounts.views.mfa_verify).
- recovery_codes  : page « Codes de secours » de l'agent connecté : nombre de codes restants, nouveaux codes
                    après un code TOTP valable, et affichage UNIQUE des codes générés à l'activation.
La page « Connexion avec l'annuaire et un code de secours » est dans accounts/views.py (ldap_recovery_login_view),
car elle partage tout le déroulé de la page avec le code TOTP.
Logique des codes : accounts/recovery.py.
"""

from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from accounts import devices, recovery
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
    recovery_login_message,
)
from core import security, timeutils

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
