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

Opérations protégées : pages « Données personnelles (RGPD) », export complet des données, création d'un
administrateur ou d'un compte qui voit toutes les coordonnées (et modification qui donne ces droits), changement de
l'adresse e-mail d'un compte, réinitialisation de la double authentification d'un autre agent, envoi d'un lien
personnel à un autre agent (lien de mot de passe, invitation ou e-mail d'activation renvoyé, lien d'activation du
téléphone) : chacun de ces liens permet de choisir un mot de passe ou d'enregistrer un téléphone ; suppression
définitive d'un compte désactivé (rien ne la défait). Pour une action
lancée par un simple bouton, `step_up_page` affiche « Confirmez avec le code de votre application » et renvoie le
formulaire tel quel (champs cachés) avec le code : sans JavaScript, sans perdre la saisie.
"""

from django.shortcuts import render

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


# ---------------------------------------------------------------------------
# Confirmation par un code avant une opération sensible (formulaire ou bouton)
# ---------------------------------------------------------------------------

# Nom du champ du code ressaisi sur les pages qui n'ont pas leur propre formulaire (step_up_page, confirmations).
CODE_FIELD = "code_recent"
CODE_MESSAGES = {
    INVALID: "Code incorrect ou déjà utilisé. Attendez le code suivant de votre application, puis saisissez-le.",
    LIMITED: "Trop de codes saisis. Patientez un quart d'heure avant de réessayer.",
}
MISSING_CODE_MESSAGE = "Saisissez le code à 6 chiffres affiché par votre application d'authentification."


def verify_posted_code(request, context):
    """Preuve récente, ou code valable dans le champ CODE_FIELD de l'envoi. Renvoie (ok, message d'erreur ou "").

    Sans code dans l'envoi (première demande), aucun message : la page demande simplement le code."""
    if is_recent(request):
        return True, ""
    if CODE_FIELD not in request.POST:
        return False, ""
    code = (request.POST.get(CODE_FIELD) or "").strip()
    if not code:
        return False, MISSING_CODE_MESSAGE
    result = check_code(request, code, context)
    if result == OK:
        return True, ""
    return False, CODE_MESSAGES[result]


def step_up_page(request, *, title, lead, submit_label, cancel_url, error="", nav_section="admin", danger=False):
    """Page « Confirmez avec le code de votre application » : le formulaire envoyé est renvoyé tel quel (champs cachés,
    jeton CSRF renouvelé), avec le code, à la même adresse. Pour une action déclenchée par un bouton ou un formulaire
    déjà rempli : rien n'est perdu, et la page fonctionne sans JavaScript."""
    hidden = [
        (name, value)
        for name, values in request.POST.lists()
        if name not in ("csrfmiddlewaretoken", CODE_FIELD)
        for value in values
    ]
    context = {
        "nav_section": nav_section,
        "step_title": title,
        "lead": lead,
        "submit_label": submit_label,
        "cancel_url": cancel_url,
        "hidden_fields": hidden,
        "code_field": CODE_FIELD,
        "error": error,
        "can_enter_code": can_enter_code(request.user),
        "danger": danger,
        "action": request.get_full_path(),
    }
    return render(request, "accounts/recent_proof_confirm.html", context)
