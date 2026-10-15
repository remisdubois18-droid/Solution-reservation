"""Opérations sur les comptes, utilisées par l'espace d'administration.

Contrat d'interface (ne pas changer les signatures sans prévenir les autres modules) :
- send_invitation(user, request=None)     : envoie le lien de création du mot de passe
- send_password_reset(user, request=None) : envoie le lien de réinitialisation
- reset_mfa(user, by=None, request=None)  : supprime la double authentification (perte du téléphone)
- unlock(user, by=None, request=None)     : lève un verrouillage après échecs de connexion
"""

import secrets

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.contrib.sessions.models import Session
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from core import security
from core.models import SiteSettings
from core.services import mail


def _link(route, user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    return settings.RESCO_SITE_URL + reverse(f"accounts:{route}", kwargs={"uidb64": uid, "token": token})


def _send(kind, user, link):
    context = {"site": SiteSettings.load(), "site_url": settings.RESCO_SITE_URL, "user": user, "link": link}
    # Chaque demande d'envoi est distincte (un nouveau lien remplace l'ancien) : la clé de
    # dédoublonnage de la file d'e-mails contient donc une part aléatoire.
    return mail.enqueue(kind, user.email, context, f"{kind}:{user.pk}:{secrets.token_hex(6)}")


def send_invitation(user, request=None):
    _send("staff_invitation", user, _link("invitation", user))
    security.log_event("invitation_sent", request, user=user)


def send_password_reset(user, request=None):
    _send("staff_password_reset", user, _link("password_reset_confirm", user))
    security.log_event("password_reset_sent", request, user=user)


def end_sessions(user, keep_session_key=None):
    """Ferme toutes les sessions ouvertes de l'agent (téléphone perdu, compte compromis, départ)."""
    closed = 0
    for session in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        if session.session_key == keep_session_key:
            continue
        try:
            data = session.get_decoded()
        except Exception:  # noqa: BLE001 — une session illisible est simplement supprimée
            session.delete()
            continue
        if str(data.get("_auth_user_id")) == str(user.pk):
            session.delete()
            closed += 1
    return closed


def reset_mfa(user, by=None, request=None):
    user.totp_secret = ""
    user.totp_confirmed_at = None
    user.totp_last_step = 0
    user.save(update_fields=["totp_secret", "totp_confirmed_at", "totp_last_step"])
    # Le téléphone est peut-être perdu ou volé : on déconnecte l'agent partout.
    closed = end_sessions(user)
    security.log_event("mfa_reset", request, user=user, by=getattr(by, "pk", None), sessions_closed=closed)


def unlock(user, by=None, request=None):
    user.failed_logins = 0
    user.locked_until = None
    user.save(update_fields=["failed_logins", "locked_until"])
    security.log_event("account_unlocked", request, user=user, by=getattr(by, "pk", None))
