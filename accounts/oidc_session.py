"""Étape intermédiaire ouverte par le retour de Microsoft (OIDC) : ce qu'elle a prouvé, et quand elle ne vaut plus.

Référence : docs/cadrage/06-connexion-oidc.md (O8, annexe B8). Après le retour de Microsoft, l'agent n'est pas encore
connecté : il lui reste le code de l'application (mfa_verify) ou, à l'activation, l'enregistrement du téléphone
(mfa_setup). Entre-temps, un administrateur peut relier le compte à un autre compte Microsoft, le repasser en local ou
réinitialiser sa double authentification : end_sessions ne voit pas toujours la session de cette étape (elle n'est
écrite en base qu'à la fin de la requête). Cette étape garde donc la trace de ce que Microsoft a prouvé, et elle est
revérifiée à chaque page de la double authentification :
- même compte, toujours relié au MÊME compte Microsoft, mot de passe inutilisable inchangé (toute bascule le change) ;
- mfa_setup (enregistrement d'un téléphone) seulement pour une étape ouverte par le lien d'activation.
"""

import hmac

from django.utils.crypto import salted_hmac

from core.models import StaffUser

SESSION_KEY = "pre_mfa_oidc"
LOGIN = "login"
ACTIVATION = "activation"


def _password_fingerprint(user):
    # Empreinte de l'empreinte : la session ne contient jamais la valeur de la colonne « password ».
    return salted_hmac("resco.oidc.pre_mfa", user.password).hexdigest()


def mark(request, user, purpose):
    """À appeler juste après start_pre_mfa, au retour de Microsoft."""
    request.session[SESSION_KEY] = {
        "pk": user.pk,
        "external_id": user.external_id,
        "password": _password_fingerprint(user),
        "purpose": purpose,
    }


def still_valid(request, user):
    """Faux si l'étape intermédiaire de `user` ne peut plus aboutir (compte basculé ou relié entre-temps).

    Un compte Microsoft sans cette trace n'a pas passé par le retour de Microsoft : refusé. Un autre compte sans
    trace (local, annuaire) n'est pas concerné.
    """
    marker = request.session.get(SESSION_KEY)
    if marker is None:
        return user.auth_source != StaffUser.AuthSource.OIDC
    if not isinstance(marker, dict) or marker.get("pk") != user.pk:
        return False
    if user.auth_source != StaffUser.AuthSource.OIDC:
        return False
    same_id = hmac.compare_digest(str(marker.get("external_id", "")), user.external_id)
    same_password = hmac.compare_digest(str(marker.get("password", "")), _password_fingerprint(user))
    if not (same_id and same_password):
        return False
    # Enregistrer un téléphone n'est permis qu'au bout du lien d'activation (preuve de la boîte e-mail).
    return user.has_mfa or marker.get("purpose") == ACTIVATION


def forget(request):
    request.session.pop(SESSION_KEY, None)
