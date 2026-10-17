"""Connexion des agents par le fournisseur d'identité de la collectivité (OpenID Connect, Microsoft Entra ID).

Référence : docs/cadrage/06-connexion-oidc.md (parcours en section 1). Fonction FACULTATIVE : toutes ces pages
répondent 404 tant que RESCO_OIDC_ISSUER est vide.

- oidc_login      : page « Connexion avec le compte Microsoft » ; le bouton (POST, CSRF) ouvre une tentative et
                    envoie le navigateur chez Microsoft ;
- oidc_callback   : retour de Microsoft (code d'autorisation) : tentative vérifiée et retirée de la session, code
                    échangé, jeton validé par accounts/oidc.py (le SEUL fichier qui parle au fournisseur), compte
                    retrouvé par son identifiant épinglé (jamais par l'adresse e-mail), puis la double
                    authentification de l'application (mfa_verify, ou un code de secours sur mfa_recovery :
                    mêmes pages que pour un compte local, étape intermédiaire revérifiée à chaque page) ;
- oidc_activation : première connexion par le lien reçu par e-mail : connexion Microsoft, qui doit donner
                    l'identifiant épinglé du compte et avoir eu lieu pendant cette tentative (Microsoft redemande le
                    mot de passe : une session Microsoft déjà ouverte ne suffit pas), puis enregistrement du téléphone
                    (mfa_setup), comme une invitation.

Règles de ce fichier :
- aucun compte n'est connecté ici sans second facteur : soit le code de l'application (mfa_verify), soit, avec
  RESCO_OIDC_TRUST_MFA seulement, la preuve d'une authentification multifacteur lue dans le jeton validé ;
- avant un jeton valable, message générique ; après, message précis (la personne est authentifiée par Microsoft) ;
- refus fermé, jamais d'erreur 500 ; la page de connexion locale (accounts.views.login_view) n'est pas touchée ;
- jamais journalisés : code, jetons, state, nonce, identifiant complet, nom ou adresse reçus de Microsoft.
"""

import hmac
from functools import wraps

from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from accounts import devices, oidc, services
from accounts.authentication import (
    clear_pre_mfa,
    complete_login,
    is_fully_logged_in,
    mark_pre_mfa_activation,
    pre_mfa_proof_holds,
    safe_next_url,
    start_pre_mfa,
)
from accounts.forms import TOO_MANY_ATTEMPTS_MESSAGE, AccessibleForm
from accounts.views import PAGE_METHODS, RATE_WINDOW_SECONDS, _invalid_link, _ip, _too_many, user_from_link
from core import security, timeutils
from core.middleware import SecurityHeadersMiddleware
from core.models import StaffUser

# Tentatives en cours, dans la session (côté serveur) : {state: {...}}. Trois au plus (plusieurs onglets).
SESSION_FLOWS = "oidc_flows"
MAX_FLOWS = 3

# Compteur par adresse IP : un départ ET un retour par connexion (agents derrière la même adresse de la mairie).
OIDC_IP_LIMIT = 80
# Activation par lien : départs par compte.
OIDC_ACTIVATION_LIMIT = 10
# Événements d'alerte (oidc_unavailable…) : au plus 3 par type et par fenêtre de 10 minutes.
OIDC_ALERT_LIMIT = 3

OIDC_FAILED_MESSAGE = (
    "La connexion avec votre compte Microsoft n'a pas abouti. Recommencez avec le bouton ci-dessous ; si cela "
    "dure, prévenez votre administrateur."
)
OIDC_EXPIRED_MESSAGE = (
    "Cette tentative de connexion a expiré ou a été remplacée par une autre. Recommencez avec le bouton ci-dessous."
)
OIDC_UNAVAILABLE_MESSAGE = (
    "Le service de connexion de Microsoft ne répond pas pour le moment. Réessayez dans quelques minutes ; si cela "
    "dure, prévenez votre administrateur. Les administrateurs peuvent toujours se connecter avec leur compte local."
)
OIDC_OUT_OF_SERVICE_MESSAGE = (
    "La connexion par le compte Microsoft est momentanément indisponible. Prévenez votre administrateur."
)
OIDC_NOT_LINKED_MESSAGE = (
    "Votre compte Microsoft n'est relié à aucun compte actif de cet espace. Contactez votre administrateur."
)
OIDC_NOT_ACTIVATED_MESSAGE = (
    "Votre accès n'est pas encore activé. Première connexion : utilisez le lien reçu par e-mail. S'il n'est plus "
    "valable, demandez un nouvel e-mail à votre administrateur."
)
OIDC_MISMATCH_MESSAGE = (
    "Le compte Microsoft avec lequel vous venez de vous connecter n'est pas celui prévu pour cet accès. "
    "Rouvrez le lien reçu par e-mail ou utilisez le bouton ci-dessous, puis connectez-vous avec votre propre compte "
    "professionnel (sur un poste partagé, déconnectez d'abord l'autre compte). Si c'est bien le vôtre, contactez "
    "votre administrateur."
)
OIDC_ACTIVATION_OK_MESSAGE = (
    "Votre compte Microsoft est reconnu. Il reste une étape : la double authentification."
)

# Statut de accounts.oidc → (motif du journal login_failed, événement d'alerte, message affiché).
_REFUSALS = {
    oidc.UNAVAILABLE: ("oidc_unavailable", "oidc_unavailable", OIDC_UNAVAILABLE_MESSAGE),
    oidc.MISCONFIGURED: ("oidc_misconfigured", "oidc_config_error", OIDC_OUT_OF_SERVICE_MESSAGE),
    oidc.PROVIDER_REFUSED: ("oidc_provider_refused", "", OIDC_FAILED_MESSAGE),
    oidc.INVALID_TOKEN: ("oidc_token_invalid", "oidc_token_invalid", OIDC_FAILED_MESSAGE),
}
# Nom du détail de chaque événement d'alerte (liste blanche de accounts.oidc dans tous les cas).
_ALERT_DETAIL = {"oidc_unavailable": "cause", "oidc_config_error": "problem", "oidc_token_invalid": "check"}


class OidcStartForm(AccessibleForm):
    """Bouton « Se connecter avec Microsoft » : aucun champ. Le formulaire ne porte que les erreurs générales
    (résumé d'erreurs commun des pages de connexion)."""


def _form():
    """Formulaire vide, déjà validé : les vues peuvent y ajouter des erreurs générales (add_error)."""
    form = OidcStartForm({})
    form.is_valid()
    return form


def oidc_required(view):
    """Ces pages n'existent pas (404) tant que la fonction est désactivée, quelle que soit la méthode."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not services.oidc_enabled():
            raise Http404
        return view(request, *args, **kwargs)

    return wrapper


def _log_alert(kind, request, user=None, detail=""):
    """Événement d'alerte, au plus OIDC_ALERT_LIMIT par type et par fenêtre (une panne ne remplit pas le journal)."""
    if security.allow(f"oidc-log:{kind}", OIDC_ALERT_LIMIT, RATE_WINDOW_SECONDS):
        security.log_event(kind, request, user=user, **{_ALERT_DETAIL.get(kind, "detail"): detail})


def _allow_provider_form_action(response):
    """Élargit la directive CSP form-action de cette page à l'hôte du fournisseur.

    Le bouton envoie un formulaire (POST) dont la réponse redirige vers Microsoft : Chrome applique alors la
    directive form-action DE LA PAGE QUI CONTIENT LE FORMULAIRE à la redirection, et la bloquerait avec
    « form-action 'self' ». Seules les pages du bouton sont concernées ; le middleware ne remplace pas un en-tête
    déjà posé. Configuration fautive : aucune origine ajoutée (le départ affichera de toute façon un refus).
    """
    origin = oidc.authorization_origin()
    if origin:
        policy = SecurityHeadersMiddleware.BASE_POLICY.replace("form-action 'self'", f"form-action 'self' {origin}")
        response["Content-Security-Policy"] = f"{policy}; frame-ancestors 'none'"
    return response


def _page(request, errors=(), next_url=None, status=200):
    """Page « Connexion avec le compte Microsoft », avec d'éventuels messages d'erreur."""
    form = _form()
    for error in errors:
        form.add_error(None, error)
    context = {"form": form, "next_url": next_url}
    return _allow_provider_form_action(render(request, "accounts/oidc_login.html", context, status=status))


def _start(request, flow_extra, error_next_url=None, activation=None):
    """Ouvre une tentative et envoie le navigateur chez le fournisseur (ou réaffiche la page avec un message).

    `activation` : (compte, uidb64, jeton) pour une activation : c'est alors la page d'activation qui est réaffichée,
    et Microsoft doit redemander le mot de passe (accounts.oidc._check_fresh_authentication).
    """
    flow = oidc.new_flow()
    result = oidc.authorization_url(flow, reauthenticate=activation is not None)
    if result.status != oidc.OK:
        reason, alert, message = _REFUSALS.get(result.status, _REFUSALS[oidc.MISCONFIGURED])
        if alert:
            _log_alert(alert, request, detail=result.detail)
        if activation is not None:
            return _activation_page(request, *activation, errors=[message])
        return _page(request, [message], error_next_url)
    flows = request.session.get(SESSION_FLOWS)
    flows = dict(flows) if isinstance(flows, dict) else {}
    flows[flow["state"]] = {
        "nonce": flow["nonce"],
        "verifier": flow["verifier"],
        "at": int(timeutils.now().timestamp()),
        **flow_extra,
    }
    # Les plus anciennes tentatives (les premières insérées) sont oubliées au-delà de MAX_FLOWS.
    request.session[SESSION_FLOWS] = dict(list(flows.items())[-MAX_FLOWS:])
    return redirect(result.url)


@oidc_required
@never_cache
@require_http_methods(PAGE_METHODS)
def oidc_login(request):
    """Page « Connexion avec le compte Microsoft » ; le bouton (POST) envoie chez Microsoft."""
    next_url = safe_next_url(request, request.POST.get("suite") or request.GET.get("suite"))
    if is_fully_logged_in(request):
        return redirect(next_url or "staff:home")
    if request.method != "POST":
        return _page(request, next_url=next_url)
    if not security.allow(f"oidc-ip:{_ip(request)}", OIDC_IP_LIMIT, RATE_WINDOW_SECONDS):
        context = {"form": _form(), "next_url": next_url}
        return _allow_provider_form_action(_too_many(request, "accounts/oidc_login.html", context, "oidc"))
    return _start(request, {"purpose": "login", "next": next_url or ""}, next_url)


@oidc_required
@never_cache
@require_http_methods(PAGE_METHODS)
def oidc_activation(request, uidb64, token):
    """Première connexion d'un compte Microsoft, par le lien reçu par e-mail (conception, section 1.2).

    Le lien prouve la boîte e-mail ; la connexion Microsoft qui suit doit donner l'identifiant épinglé du compte, et
    dater de cette tentative (mot de passe redemandé : la boîte Microsoft 365 et une session Microsoft déjà ouverte
    viennent souvent du même vol) ; l'agent enregistre ensuite son téléphone (mfa_setup). C'est le SEUL chemin qui
    ouvre mfa_setup à un compte Microsoft.
    """
    user = user_from_link(uidb64, token, source=StaffUser.AuthSource.OIDC)
    if user is None or user.has_mfa:
        return _invalid_link(request, "oidc_activation", invitation=True)
    template = "accounts/oidc_activation.html"
    if request.method != "POST":
        return _activation_page(request, user, uidb64, token)
    context = {"form": _form(), "link_user": user, "uidb64": uidb64, "token": token}
    if not security.allow(f"oidc-ip:{_ip(request)}", OIDC_IP_LIMIT, RATE_WINDOW_SECONDS):
        return _allow_provider_form_action(_too_many(request, template, context, "oidc"))
    if not security.allow(f"oidc-activation:{user.pk}", OIDC_ACTIVATION_LIMIT, RATE_WINDOW_SECONDS):
        return _allow_provider_form_action(_too_many(request, template, context, "oidc-activation"))
    return _start(request, {"purpose": "activation", "uid": uidb64, "token": token}, activation=(user, uidb64, token))


def _activation_page(request, user, uidb64, token, errors=()):
    """Page d'activation (bouton « Continuer avec Microsoft »), avec d'éventuels messages d'erreur. Le formulaire
    vise explicitement l'adresse du lien : cette page s'affiche aussi au retour de Microsoft (adresse de retour)."""
    form = _form()
    for error in errors:
        form.add_error(None, error)
    context = {"form": form, "link_user": user, "uidb64": uidb64, "token": token}
    return _allow_provider_form_action(render(request, "accounts/oidc_activation.html", context))


def _pop_flow(request, state):
    """Retire de la session et renvoie la tentative désignée par `state` (comparaison à temps constant), ou None.

    Une tentative ne sert qu'une fois : elle est retirée avant toute autre vérification. Une tentative trop ancienne
    est oubliée.
    """
    flows = request.session.get(SESSION_FLOWS)
    if not isinstance(flows, dict) or not isinstance(state, str) or not 0 < len(state) <= 200:
        return None
    found = None
    for key in list(flows):
        if hmac.compare_digest(key.encode(), state.encode()):
            found = flows.pop(key)
    request.session[SESSION_FLOWS] = flows
    now = int(timeutils.now().timestamp())
    if not isinstance(found, dict) or not 0 <= now - found.get("at", -10**9) <= oidc.FLOW_SECONDS:
        return None
    return found


def _refuse(request, reason, message, user=None, next_url=None, flow=None, **detail):
    """Journalise le refus et réaffiche la page d'où venait la tentative : la page d'activation si le lien reçu par
    e-mail est toujours valable (sinon l'agent tomberait sur la page de connexion, où son compte n'est pas encore
    activé), la page de connexion sinon."""
    security.log_event("login_failed", request, user=user, reason=reason, source="oidc", **detail)
    if flow is not None and flow.get("purpose") == "activation":
        uidb64, token = flow.get("uid", ""), flow.get("token", "")
        link_user = user_from_link(uidb64, token, source=StaffUser.AuthSource.OIDC)
        if link_user is None or link_user.has_mfa:
            return _invalid_link(request, "oidc_activation", invitation=True)
        return _activation_page(request, link_user, uidb64, token, errors=[message])
    return _page(request, [message], next_url)


@oidc_required
@never_cache
@require_safe
def oidc_callback(request):
    """Retour de Microsoft : …/retour?code=…&state=… (ou ?error=…&state=…)."""
    if not security.allow(f"oidc-ip:{_ip(request)}", OIDC_IP_LIMIT, RATE_WINDOW_SECONDS):
        return _too_many(request, "accounts/too_many.html", {}, "oidc")
    if is_fully_logged_in(request):
        return redirect("staff:home")
    params = request.GET
    had_flows = bool(request.session.get(SESSION_FLOWS))
    flow = _pop_flow(request, params.get("state"))
    # Avant un jeton valable : message générique, et aucun échange avec le fournisseur sans tentative valable.
    if flow is None:
        return _refuse(request, "oidc_no_flow" if not had_flows else "oidc_state", OIDC_EXPIRED_MESSAGE)
    next_url = flow.get("next") or None
    # RFC 9207 : si le fournisseur indique son identité dans le retour, elle doit être la sienne (jamais exigé).
    if "iss" in params and params.get("iss") != oidc.configured_issuer():
        return _refuse(request, "oidc_state", OIDC_FAILED_MESSAGE, next_url=next_url, flow=flow, detail="iss")
    if "error" in params:
        error = oidc.provider_error(params.get("error"))
        return _refuse(request, "oidc_provider_error", OIDC_FAILED_MESSAGE, next_url=next_url, flow=flow, detail=error)

    # Activation (seul chemin vers l'enregistrement d'un téléphone) : authentification Microsoft de CETTE tentative.
    result = oidc.redeem(params.get("code"), flow, reauthenticate=flow.get("purpose") == "activation")
    if result.status != oidc.OK:
        reason, alert, message = _REFUSALS.get(result.status, _REFUSALS[oidc.MISCONFIGURED])
        if alert:
            _log_alert(alert, request, detail=result.detail)
        return _refuse(request, reason, message, next_url=next_url, flow=flow, detail=result.detail)

    # Le jeton est valable : la personne est authentifiée par Microsoft. Messages précis désormais.
    if flow.get("purpose") == "activation":
        return _finish_activation(request, flow, result)
    return _finish_login(request, result, next_url)


def _finish_login(request, result, next_url):
    """Compte retrouvé par son identifiant épinglé, puis second facteur de l'application (ou dispense)."""
    user = StaffUser.objects.filter(auth_source=StaffUser.AuthSource.OIDC, external_id=result.external_id).first()
    if user is None:
        return _refuse(request, "oidc_unknown_account", OIDC_NOT_LINKED_MESSAGE, next_url=next_url)
    if not user.is_active:
        return _refuse(request, "inactive_account", OIDC_NOT_LINKED_MESSAGE, user=user, next_url=next_url)
    if devices.is_locked(request, user):
        # Trop de codes faux (politique locale, inchangée) : la dispense ne lève jamais ce verrou. Seul un appareil
        # reconnu y échappe, comme sur les autres pages (accounts/devices.py) ; son cookie (SameSite=Strict) n'est
        # en général pas envoyé au retour de Microsoft : il compte surtout sur mfa_verify.
        return _refuse(request, "locked_account", TOO_MANY_ATTEMPTS_MESSAGE, user=user, next_url=next_url)
    if not user.has_mfa:
        return _refuse(request, "oidc_not_activated", OIDC_NOT_ACTIVATED_MESSAGE, user=user, next_url=next_url)

    # Session entièrement renouvelée (anti-fixation), puis la même étape intermédiaire que la page locale, qui garde
    # la trace de ce que Microsoft a prouvé (compte, identifiant épinglé : accounts.authentication.pre_mfa_proof_holds).
    start_pre_mfa(request, user, next_url)
    security.log_event("login_password_ok", request, user=user, source="oidc", mfa_trusted=result.mfa_trusted)
    if result.mfa_trusted:
        # Relu juste avant la connexion : un administrateur a pu basculer le compte pendant l'échange avec Microsoft.
        fresh = StaffUser.objects.filter(pk=user.pk, is_active=True).first()
        if fresh is None or devices.is_locked(request, fresh) or not pre_mfa_proof_holds(request, fresh):
            clear_pre_mfa(request)  # étape intermédiaire ouverte ci-dessus : elle ne vaut plus rien
            return _refuse(request, "oidc_state", OIDC_EXPIRED_MESSAGE, user=user, next_url=next_url)
        user = fresh
        # RESCO_OIDC_TRUST_MFA, et le jeton validé prouve un MFA de cette connexion : pas de code de l'application.
        next_url = complete_login(request, user)
        return redirect(next_url or "staff:home")
    return redirect("accounts:mfa_verify")


def _finish_activation(request, flow, result):
    """Activation : lien toujours valable, et compte Microsoft = celui épinglé par l'administrateur."""
    user = user_from_link(flow.get("uid", ""), flow.get("token", ""), source=StaffUser.AuthSource.OIDC)
    if user is None or user.has_mfa:
        # Lien mort entre-temps (compte désactivé, relié autrement, double authentification déjà activée).
        return _invalid_link(request, "oidc_activation", invitation=True)
    if not hmac.compare_digest(user.external_id.encode(), result.external_id.encode()):
        security.log_event(
            "oidc_identity_mismatch",
            request,
            user=user,
            expected=services.short_external_id(user.external_id),
            received=services.short_external_id(result.external_id),
        )
        return _refuse(request, "oidc_identity_mismatch", OIDC_MISMATCH_MESSAGE, user=user, flow=flow)
    start_pre_mfa(request, user)
    mark_pre_mfa_activation(request)  # lien reçu par e-mail : seul chemin vers mfa_setup pour un compte Microsoft
    security.log_event("login_password_ok", request, user=user, source="oidc", purpose="activation")
    messages.success(request, OIDC_ACTIVATION_OK_MESSAGE)
    return redirect("accounts:mfa_setup")
