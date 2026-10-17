"""Preuve RÉCENTE de double authentification avant une opération sensible (effacement, extrait RGPD…).

Être connecté ne suffit pas pour ces opérations : un poste resté ouvert ne doit pas permettre d'effacer les
données d'une famille. On exige donc une preuve de moins de RECENT_SECONDS (5 minutes) :

- la connexion elle-même (horodatage posé par accounts.authentication.complete_login, après la double
  authentification) ;
- ou un code de l'application d'authentification ressaisi sur la page de l'opération (`check_code`), qui est
  « consommé » comme à la connexion (un code déjà utilisé est refusé : anti-rejeu).

Un compte sans téléphone enregistré (compte Microsoft dispensé du code, RESCO_OIDC_TRUST_MFA) ne peut pas
ressaisir de code : il doit se reconnecter (`can_enter_code` est faux), ce qui refait la double authentification
chez Microsoft. Les codes de secours ne sont pas acceptés ici : ils sont réservés à la connexion.
"""

from accounts import authentication
from core import security, timeutils
from core.middleware import SESSION_LOGIN_AT
from core.models import StaffUser

RECENT_SECONDS = 5 * 60
SESSION_KEY = "staff_mfa_recent_at"
# Au plus 10 codes saisis par quart d'heure et par agent sur ces pages (au-delà : refus sans vérification).
# Chaque essai est compté AVANT la vérification : deux envois simultanés ne peuvent pas dépasser la limite.
ATTEMPTS_LIMIT = 10
ATTEMPTS_WINDOW = 15 * 60

OK = "ok"
INVALID = "invalid"
LIMITED = "limited"


def _now():
    return int(timeutils.now().timestamp())


def last_proof(request):
    """Horodatage (secondes Unix) de la dernière preuve de double authentification de la session, ou None."""
    values = [request.session.get(SESSION_LOGIN_AT), request.session.get(SESSION_KEY)]
    values = [value for value in values if isinstance(value, int) and not isinstance(value, bool)]
    return max(values) if values else None


def is_recent(request):
    proof = last_proof(request)
    return proof is not None and 0 <= _now() - proof <= RECENT_SECONDS


def can_enter_code(user):
    return bool(user.has_mfa)


def check_code(request, code, context):
    """Vérifie un code ressaisi. Renvoie OK, INVALID ou LIMITED. `context` (court) est noté dans le journal."""
    user = request.user
    if not security.allow(f"recent-proof:{user.pk}", ATTEMPTS_LIMIT, ATTEMPTS_WINDOW):
        security.log_event("privacy_mfa_failed", request, user=user, reason=LIMITED, context=context)
        return LIMITED
    # Relu en base : le dernier pas utilisé (anti-rejeu) a pu changer depuis le début de la requête.
    fresh = StaffUser.objects.filter(pk=user.pk, is_active=True).first()
    result = authentication.consume_code(fresh, (code or "").strip()) if fresh and fresh.has_mfa else INVALID
    if result == OK:
        request.session[SESSION_KEY] = _now()
        return OK
    security.log_event("privacy_mfa_failed", request, user=user, reason=result, context=context)
    return INVALID
