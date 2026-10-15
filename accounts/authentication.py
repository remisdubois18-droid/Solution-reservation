"""Étapes de la connexion d'un agent : mot de passe, verrouillage, double authentification.

Ce fichier regroupe la logique de sécurité pour que les vues (views.py) restent
courtes. Le déroulé complet d'une connexion est :

1. L'agent saisit son e-mail et son mot de passe. S'ils sont corrects, la session
   ne contient que `pre_mfa_user_id` et un horodatage (valables 5 minutes).
   À ce stade l'agent n'est PAS connecté : aucune page de /gestion/ n'est ouverte.
2. Il saisit un code de son application d'authentification (ou, la première
   fois, il l'active en scannant un code QR).
3. Seulement alors : `login()` de Django, changement de la clé de session et
   `session["mfa_verified"] = True`. C'est ce drapeau que contrôle
   core.middleware.StaffAreaMiddleware pour chaque page de /gestion/.

Évolution possible (EF-10, connexion par l'annuaire de la collectivité) : un module SSO
n'aurait qu'à identifier l'agent puis appeler `start_pre_mfa()` (ou `complete_login()` si
l'annuaire impose déjà sa propre double authentification) ; rien d'autre ne change.
"""

import datetime as dt
import functools
import hashlib

from django.contrib.auth import login
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils.http import url_has_allowed_host_and_scheme

from accounts import totp
from core import security, timeutils
from core.models import StaffUser

# Clés de la session pendant l'étape intermédiaire (mot de passe correct, code pas encore saisi).
SESSION_USER = "pre_mfa_user_id"
SESSION_STARTED = "pre_mfa_at"
SESSION_NEXT = "pre_mfa_next"
SESSION_SECRET = "pre_mfa_secret"  # secret en cours d'activation, pas encore confirmé

# Délai pour passer de l'étape « mot de passe » à l'étape « code ».
PRE_MFA_SECONDS = 5 * 60

# Verrouillage progressif : tous les 5 échecs consécutifs, le compte est suspendu
# 1, puis 5, puis 15, puis 60 minutes (60 minutes ensuite).
FAILURES_PER_LEVEL = 5
LOCK_MINUTES = (1, 5, 15, 60)

BACKEND = "django.contrib.auth.backends.ModelBackend"


# ---------------------------------------------------------------------------
# Adresse de retour (?suite=)
# ---------------------------------------------------------------------------


def safe_next_url(request, value):
    """Renvoie `value` si c'est une page de l'espace agents (jamais un site extérieur), sinon None.

    Sans ce contrôle, un lien piégé « /gestion/connexion?suite=https://pirate.example »
    renverrait l'agent vers un faux site juste après sa vraie connexion.
    Le middleware n'écrit que des adresses commençant par « /gestion/ » : on n'accepte rien d'autre.
    """
    if not value or not isinstance(value, str) or len(value) > 500:
        return None
    # Pas de retour à la ligne ni d'autre caractère de contrôle (injection d'en-têtes HTTP).
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        return None
    allowed = url_has_allowed_host_and_scheme(
        value, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    return value if allowed and value.startswith("/gestion/") else None


# ---------------------------------------------------------------------------
# Identification de l'agent par e-mail et mot de passe
# ---------------------------------------------------------------------------


@functools.cache
def dummy_password_hash():
    """Empreinte factice, calculée une fois, avec le même algorithme que les vrais comptes."""
    return make_password("mot-de-passe-factice-pour-egaliser-les-durees")


def email_fingerprint(email):
    """Empreinte courte d'une adresse : sert de clé de limitation de débit et de trace dans le journal.

    On ne journalise pas l'adresse saisie : une faute de frappe pourrait contenir un mot de passe.
    """
    # .upper().lower() : même équivalence de casse que la recherche en base (UPPER de PostgreSQL), sinon
    # des variantes Unicode (« ſ » ~ « s », « ı » ~ « i ») désignent le même compte avec une autre empreinte.
    return hashlib.sha256(email.strip().upper().lower().encode("utf-8")).hexdigest()[:24]


def find_user(email):
    return StaffUser.objects.filter(email__iexact=email.strip()).order_by("pk").first()


def is_locked(user):
    return bool(user.locked_until and user.locked_until > timeutils.now())


def check_password_safely(user, password):
    """Vérifie le mot de passe SANS rien révéler.

    Que le compte n'existe pas, soit inactif, verrouillé ou sans mot de passe
    (invitation non acceptée), on calcule une empreinte factice : la réponse
    prend le même temps dans tous les cas. Renvoie (réussite, raison) ; la
    raison ne sert qu'au journal de sécurité, jamais à l'affichage.
    """
    if user is None:
        check_password(password, dummy_password_hash())
        return False, "unknown_account"
    if not user.is_active:
        check_password(password, dummy_password_hash())
        return False, "inactive_account"
    if is_locked(user):
        check_password(password, dummy_password_hash())
        return False, "locked_account"
    if not user.has_usable_password():
        check_password(password, dummy_password_hash())
        return False, "no_password_yet"
    if user.check_password(password):
        return True, "ok"
    return False, "bad_password"


def lock_minutes_for(failures):
    """Durée du verrouillage (en minutes) décidé après `failures` échecs consécutifs (multiple de 5)."""
    level = min(failures // FAILURES_PER_LEVEL, len(LOCK_MINUTES)) - 1
    return LOCK_MINUTES[max(level, 0)]


def register_failure(user):
    """Compte un échec (mot de passe ou code) et verrouille le compte tous les 5 échecs.

    Renvoie True si cet échec vient de verrouiller le compte. Le compteur est lu
    sous verrou de ligne pour que deux tentatives simultanées ne se perdent pas.
    """
    with transaction.atomic():
        fresh = StaffUser.objects.select_for_update().get(pk=user.pk)
        fresh.failed_logins += 1
        locked_now = fresh.failed_logins % FAILURES_PER_LEVEL == 0
        if locked_now:
            fresh.locked_until = timeutils.now() + dt.timedelta(minutes=lock_minutes_for(fresh.failed_logins))
        fresh.save(update_fields=["failed_logins", "locked_until"])
    user.failed_logins, user.locked_until = fresh.failed_logins, fresh.locked_until
    return locked_now


def clear_failures(user):
    if user.failed_logins or user.locked_until:
        StaffUser.objects.filter(pk=user.pk).update(failed_logins=0, locked_until=None)
        user.failed_logins, user.locked_until = 0, None


# ---------------------------------------------------------------------------
# Étape intermédiaire (mot de passe correct, double authentification à faire)
# ---------------------------------------------------------------------------


def clear_pre_mfa(request):
    for key in (SESSION_USER, SESSION_STARTED, SESSION_NEXT, SESSION_SECRET):
        request.session.pop(key, None)


def start_pre_mfa(request, user, next_url=None):
    """Ouvre l'étape intermédiaire. La session est entièrement renouvelée (anti « fixation de session »)."""
    request.session.flush()
    request.session[SESSION_USER] = user.pk
    request.session[SESSION_STARTED] = int(timeutils.now().timestamp())
    if next_url:
        request.session[SESSION_NEXT] = next_url


def pre_mfa_state(request):
    """Renvoie (agent, expirée). `agent` est None si l'étape n'existe pas, a expiré ou si le compte est désactivé."""
    user_id = request.session.get(SESSION_USER)
    started = request.session.get(SESSION_STARTED)
    if user_id is None:
        return None, False
    now = int(timeutils.now().timestamp())
    if not isinstance(started, int) or not 0 <= now - started <= PRE_MFA_SECONDS:
        clear_pre_mfa(request)
        return None, True
    user = StaffUser.objects.filter(pk=user_id, is_active=True).first()
    if user is None:
        clear_pre_mfa(request)
        return None, True
    return user, False


# ---------------------------------------------------------------------------
# Codes de double authentification
# ---------------------------------------------------------------------------


def consume_code(user, code):
    """Vérifie le code d'un agent déjà inscrit et le « consomme » (anti-rejeu).

    Renvoie "ok", "replay" (code juste mais déjà utilisé) ou "invalid". La
    distinction ne sert qu'au journal de sécurité : l'agent voit le même message.
    L'enregistrement du dernier pas utilisé se fait par un UPDATE conditionnel :
    si deux requêtes présentent le même code au même instant, une seule gagne.
    """
    step = totp.verify(user.totp_secret, code, last_step=user.totp_last_step)
    if step is None:
        was_valid = totp.verify(user.totp_secret, code) is not None
        return "replay" if was_valid else "invalid"
    updated = StaffUser.objects.filter(pk=user.pk, totp_last_step__lt=step).update(totp_last_step=step)
    if not updated:
        return "replay"
    user.totp_last_step = step
    return "ok"


def enroll(user, secret, code):
    """Premier code de l'inscription : si juste, le secret est enregistré et confirmé. Renvoie True si accepté."""
    step = totp.verify(secret, code)
    if step is None:
        return False
    updated = StaffUser.objects.filter(pk=user.pk, totp_confirmed_at__isnull=True).update(
        totp_secret=secret, totp_confirmed_at=timeutils.now(), totp_last_step=step
    )
    if updated:
        user.refresh_from_db(fields=["totp_secret", "totp_confirmed_at", "totp_last_step"])
    return bool(updated)


# ---------------------------------------------------------------------------
# Fin de la connexion
# ---------------------------------------------------------------------------


def complete_login(request, user):
    """Connecte vraiment l'agent. Renvoie l'adresse de retour demandée au départ (ou None)."""
    next_url = request.session.get(SESSION_NEXT)
    clear_pre_mfa(request)
    login(request, user, backend=BACKEND)
    request.session.cycle_key()
    request.session["mfa_verified"] = True
    clear_failures(user)
    security.log_event("login_success", request, user=user)
    return safe_next_url(request, next_url)


def is_fully_logged_in(request):
    user = request.user
    return bool(user.is_authenticated and user.is_active and request.session.get("mfa_verified") is True)
