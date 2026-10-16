"""« Appareil reconnu » : le verrouillage d'un compte ne doit pas pouvoir être provoqué par n'importe qui.

Le problème (limite n° 19 de docs/securite/mesures.md) : 5 mots de passe ou codes faux, envoyés par
n'importe qui connaissant l'adresse e-mail d'un agent, verrouillent son compte (1, puis 5, 15, 60 minutes).
Le verrouillage reste indispensable contre la force brute ; il ne doit simplement plus gêner l'agent sur
l'appareil qu'il utilise d'habitude.

La réponse retenue (OWASP, « Slow Down Online Guessing Attacks with Device Cookies ») :
- après une connexion COMPLÈTE réussie (mot de passe ET double authentification, accounts.authentication.
  complete_login), le navigateur reçoit un cookie signé « resco_appareil » (90 jours, HttpOnly, SameSite=Strict,
  limité à /gestion/). Il désigne ce compte et cet appareil, sans contenir aucun secret de l'agent ;
- un essai fait AVEC ce cookie, pour CE compte, n'est pas concerné par le verrouillage du compte ni par la limite
  de débit par adresse e-mail : il a son propre compteur, par appareil (DEVICE_FAILURES échecs par fenêtre de
  DEVICE_WINDOW_SECONDS). Au-delà, l'appareil redevient un inconnu pour le reste de la fenêtre : compteur du
  compte et verrouillage s'appliquent alors normalement ;
- un essai fait SANS ce cookie (cas de tout attaquant, qui n'a jamais réussi de connexion complète) suit les
  règles inchangées : 5 échecs, compte verrouillé pour tous les appareils inconnus.

Le cookie meurt seul quand le compte change : mot de passe local, double authentification réactivée ou
réinitialisée, mode de connexion, identifiant d'annuaire ou adresse e-mail (empreinte du compte signée dans le
cookie), compte désactivé, ou SECRET_KEY changée. La déconnexion ne le supprime pas : il désigne l'appareil,
pas la session. Un seul compte par navigateur (le dernier connecté).

Ce que le cookie ne change PAS : le mot de passe et la double authentification restent exigés à chaque
connexion ; le budget de mots de passe de l'annuaire (ldap_failures, accounts.authentication.check_ldap_password)
s'applique à tous, appareil reconnu ou non ; le compteur par adresse IP aussi.
"""

import secrets
from contextlib import contextmanager

from django.conf import settings
from django.core import signing
from django.utils.crypto import constant_time_compare, salted_hmac

from accounts import authentication
from core import security

COOKIE_NAME = "resco_appareil"
COOKIE_PATH = "/gestion/"
COOKIE_MAX_AGE = 90 * 24 * 3600
SIGNING_SALT = "resco.appareil"
# Échecs autorisés pour un appareil reconnu, par fenêtre, avant qu'il redevienne un inconnu.
DEVICE_FAILURES = 5
DEVICE_WINDOW_SECONDS = 15 * 60

# Attribut de la requête : cookie à poser sur la réponse (lu par accounts.middleware.AccountSecurityMiddleware).
REQUEST_ATTRIBUTE = "resco_new_device_cookie"


def fingerprint(user):
    """Empreinte de l'état du compte : elle change, et invalide les cookies, si un élément sensible change."""
    confirmed = user.totp_confirmed_at.isoformat() if user.totp_confirmed_at else ""
    state = "|".join([str(user.pk), user.password or "", confirmed, user.auth_source, user.external_id, user.email])
    return salted_hmac(SIGNING_SALT, state, algorithm="sha256").hexdigest()[:32]


def _failure_key(nonce):
    return f"device-fail:{nonce}"


def remember(request, user):
    """Après une connexion complète : un cookie neuf (nouvel identifiant d'appareil) sera posé sur la réponse."""
    payload = {"u": user.pk, "n": secrets.token_urlsafe(16), "f": fingerprint(user)}
    setattr(request, REQUEST_ATTRIBUTE, signing.dumps(payload, salt=SIGNING_SALT, compress=False))
    _cache(request).clear()


def _cache(request):
    cache = getattr(request, "_resco_trusted_devices", None)
    if cache is None:
        cache = {}
        request._resco_trusted_devices = cache
    return cache


def _payload(request):
    value = request.COOKIES.get(COOKIE_NAME)
    if not value or len(value) > 500:
        return None
    try:
        payload = signing.loads(value, salt=SIGNING_SALT, max_age=COOKIE_MAX_AGE)
    except signing.BadSignature:  # signature fausse ou cookie trop ancien (SignatureExpired en hérite)
        return None
    expected_types = (("u", int), ("n", str), ("f", str))
    if not isinstance(payload, dict) or not all(isinstance(payload.get(k), t) for k, t in expected_types):
        return None
    return payload


def trusted(request, user):
    """Vrai si la requête vient d'un appareil reconnu pour CE compte, et que cet appareil n'a pas épuisé ses essais."""
    if request is None or user is None or not user.pk or not user.is_active:
        return False
    cache = _cache(request)
    if user.pk not in cache:
        payload = _payload(request)
        cache[user.pk] = bool(
            payload is not None
            and payload["u"] == user.pk
            and constant_time_compare(payload["f"], fingerprint(user))
            and security.count(_failure_key(payload["n"]), DEVICE_WINDOW_SECONDS) < DEVICE_FAILURES
        )
    return cache[user.pk]


def is_locked(request, user):
    """Remplace accounts.authentication.is_locked dans les vues : un appareil reconnu passe outre le verrouillage
    du compte (provoqué, peut-être, par quelqu'un d'autre). Journalise ce passage une fois par fenêtre."""
    if user is None or not authentication.is_locked(user):
        return False
    if trusted(request, user):
        if security.allow(f"device-bypass-log:{user.pk}", 1, DEVICE_WINDOW_SECONDS):
            security.log_event("trusted_device_bypass", request, user=user)
        return False
    return True


@contextmanager
def lock_as_seen_by(request, user):
    """Pendant le bloc, le compte paraît non verrouillé si l'appareil est reconnu (accounts.authentication.
    check_password_safely et la page de l'annuaire lisent user.locked_until). Rien n'est enregistré : la valeur
    d'origine est remise en mémoire à la sortie du bloc. Ces fonctions n'enregistrent jamais locked_until."""
    if user is None or not authentication.is_locked(user) or is_locked(request, user):
        yield  # compte non verrouillé, ou verrouillage qui s'applique à cet appareil : rien à changer
        return
    saved = user.locked_until
    user.locked_until = None
    try:
        yield
    finally:
        user.locked_until = saved


def register_failure(request, user):
    """Remplace accounts.authentication.register_failure dans les vues.

    Appareil reconnu : l'échec est compté pour CET appareil seulement (le compte n'est pas verrouillé) ; renvoie
    False. Sinon : compteur et verrouillage du compte, inchangés (renvoie True si cet échec vient de le verrouiller).
    """
    if trusted(request, user):
        nonce = _payload(request)["n"]
        failures = security.hit(_failure_key(nonce), DEVICE_WINDOW_SECONDS)
        _cache(request).pop(user.pk, None)
        if failures == DEVICE_FAILURES:
            security.log_event("device_locked", request, user=user, minutes=DEVICE_WINDOW_SECONDS // 60)
        return False
    return authentication.register_failure(user)


def bypasses_email_limit(request, email):
    """Vrai si l'adresse saisie est celle du compte de cet appareil reconnu : la limite de débit par adresse
    e-mail (que n'importe qui peut épuiser) ne s'applique pas. Aucune requête en base sans cookie."""
    if not request.COOKIES.get(COOKIE_NAME):
        return False
    return trusted(request, authentication.find_user(email))


def set_cookie(request, response):
    """Pose le cookie préparé par remember() (appelé par le middleware sur la réponse)."""
    value = getattr(request, REQUEST_ATTRIBUTE, None)
    if value:
        response.set_cookie(
            COOKIE_NAME,
            value,
            max_age=COOKIE_MAX_AGE,
            path=COOKIE_PATH,
            secure=settings.SESSION_COOKIE_SECURE,
            httponly=True,
            samesite="Strict",
        )
    return response
