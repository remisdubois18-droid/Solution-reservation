"""Jetons des liens envoyés aux agents par e-mail (réinitialisation, invitation, activation annuaire ou Microsoft,
activation du téléphone).

Même calcul que le générateur de Django (mot de passe, dernière connexion, adresse e-mail, heure), plus la date
d'annulation des liens par l'agent (StaffUser.links_revoked_at, « je ne suis pas à l'origine de cette demande ») :
l'annulation rend inutilisables tous les liens déjà envoyés.

Durée de validité propre à chaque lien (constat d'audit AUT-09 : un seul délai de 3 jours servait à tout) :
- invitation, et activation d'un compte de l'annuaire ou Microsoft (invitation_token_generator) : 3 jours
  (PASSWORD_RESET_TIMEOUT de Django). Même sel que le générateur de Django : tant qu'aucune annulation n'a eu lieu, ces
  jetons sont identiques à ceux de Django, et les invitations envoyées avant une mise à jour restent valables ;
- réinitialisation du mot de passe (reset_token_generator) : RESET_LINK_SECONDS, 1 heure ;
- activation du téléphone d'un compte local (phone_token_generator) : PHONE_LINK_SECONDS, 24 heures.
Chaque sorte de lien a son PROPRE sel : un jeton de réinitialisation ne vaut pas sur l'adresse d'une invitation, et
inversement (accounts.views.user_from_link dit quelles sortes chaque page accepte).

Le second lien de l'e-mail de réinitialisation (« je ne suis pas à l'origine de cette demande ») a son PROPRE jeton
(cancel_token_generator) : effacer « annuler/ » de ce lien ne donne plus le lien qui permet de choisir un mot de passe.
"""

import datetime as dt

from django.contrib.auth.tokens import PasswordResetTokenGenerator, default_token_generator
from django.utils import timezone
from django.utils.http import base36_to_int

# Durées de validité (secondes). Plus courtes que PASSWORD_RESET_TIMEOUT (3 jours), qui reste la borne de Django.
RESET_LINK_SECONDS = 3600
PHONE_LINK_SECONDS = 24 * 3600


class LinkTokenGenerator(PasswordResetTokenGenerator):
    # Durée de validité propre (secondes) ; None : PASSWORD_RESET_TIMEOUT de Django (3 jours).
    timeout = None

    def _make_hash_value(self, user, timestamp):
        value = super()._make_hash_value(user, timestamp)
        revoked = getattr(user, "links_revoked_at", None)
        if revoked is not None:
            value += f"revoked:{revoked.replace(microsecond=0, tzinfo=None).isoformat()}"
        return value

    def _now(self):
        # L'heure vient du générateur de Django : les tests qui la simulent (expiration des liens) s'appliquent ici.
        return default_token_generator._now()

    def check_token(self, user, token):
        """Jeton de Django valable (signature, 3 jours au plus) ET plus récent que la durée propre de ce lien."""
        if not super().check_token(user, token):
            return False
        if self.timeout is None:
            return True
        try:
            issued = base36_to_int(token.split("-")[0])
        except (ValueError, IndexError, AttributeError):
            return False
        return self._num_seconds(self._now()) - issued <= self.timeout


def token_age_seconds(token):
    """Âge d'un jeton (secondes, d'après l'heure qu'il porte), ou None s'il est mal formé. À n'utiliser qu'après
    check_token : l'heure d'un jeton non vérifié ne prouve rien."""
    try:
        issued = base36_to_int(token.split("-")[0])
    except (ValueError, IndexError, AttributeError):
        return None
    return default_token_generator._num_seconds(default_token_generator._now()) - issued


class ResetTokenGenerator(LinkTokenGenerator):
    """Lien « Choisir un nouveau mot de passe » (« Mot de passe oublié », ou envoyé par un administrateur) : 1 heure."""

    key_salt = "resco.accounts.tokens.ResetTokenGenerator"
    timeout = RESET_LINK_SECONDS


class PhoneTokenGenerator(LinkTokenGenerator):
    """Lien d'activation du téléphone d'un compte local (mot de passe exigé en plus sur la page) : 24 heures."""

    key_salt = "resco.accounts.tokens.PhoneTokenGenerator"
    timeout = PHONE_LINK_SECONDS


class CancelTokenGenerator(PasswordResetTokenGenerator):
    """Jeton du lien « je ne suis pas à l'origine de cette demande » de l'e-mail de réinitialisation.

    - Autre sel et autre calcul que le jeton de réinitialisation : il ne permet jamais de choisir un mot de passe
      (constat d'audit : le lien d'annulation contenait le lien de réinitialisation lui-même).
    - Il ne dépend ni du mot de passe, ni de la dernière connexion, ni de la date d'annulation : il reste vérifiable
      après l'utilisation du lien de réinitialisation ou une annulation, pour dire la vérité à l'agent (« le mot de
      passe de ce compte a été modifié le … ») au lieu d'un message trompeur. Il ne donne aucun autre pouvoir : voir
      cet état, et annuler les liens encore valables. Il meurt si l'adresse change, et au bout de 3 jours.
    """

    key_salt = "resco.accounts.tokens.CancelTokenGenerator"

    def _make_hash_value(self, user, timestamp):
        return f"{user.pk}|{timestamp}|{user.email}"

    def _now(self):
        return default_token_generator._now()

    def issued_at(self, token):
        """Heure de création d'un jeton (datetime avec fuseau), ou None s'il est mal formé.

        Le générateur de Django compte en secondes depuis le 1er janvier 2001, en heure locale du serveur sans
        fuseau (datetime.now()) : on y rattache le fuseau du site (TIME_ZONE)."""
        try:
            seconds = base36_to_int(token.split("-")[0])
            naive = dt.datetime(2001, 1, 1) + dt.timedelta(seconds=seconds)  # noqa: DTZ001 — même origine que Django
        except (ValueError, IndexError, OverflowError, AttributeError):
            return None
        return timezone.make_aware(naive, timezone.get_default_timezone())


invitation_token_generator = LinkTokenGenerator()
reset_token_generator = ResetTokenGenerator()
phone_token_generator = PhoneTokenGenerator()
# Ancien nom (jetons de 3 jours, sel de Django) : celui des invitations.
link_token_generator = invitation_token_generator
cancel_token_generator = CancelTokenGenerator()
