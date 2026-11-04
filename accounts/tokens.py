"""Jetons des liens envoyés aux agents par e-mail (réinitialisation, invitation, activation annuaire ou Microsoft).

Même calcul que le générateur de Django (mot de passe, dernière connexion, adresse e-mail, heure ; valable
PASSWORD_RESET_TIMEOUT, 3 jours), plus la date d'annulation des liens par l'agent (StaffUser.links_revoked_at,
« je ne suis pas à l'origine de cette demande ») : l'annulation rend inutilisables tous les liens déjà envoyés.
Tant qu'aucune annulation n'a eu lieu, les jetons sont identiques à ceux de Django : les liens envoyés avant la
mise à jour qui a ajouté ce module restent valables.

Le second lien de l'e-mail de réinitialisation (« je ne suis pas à l'origine de cette demande ») a son PROPRE jeton
(cancel_token_generator) : effacer « annuler/ » de ce lien ne donne plus le lien qui permet de choisir un mot de passe.
"""

import datetime as dt

from django.contrib.auth.tokens import PasswordResetTokenGenerator, default_token_generator
from django.utils import timezone
from django.utils.http import base36_to_int


class LinkTokenGenerator(PasswordResetTokenGenerator):
    def _make_hash_value(self, user, timestamp):
        value = super()._make_hash_value(user, timestamp)
        revoked = getattr(user, "links_revoked_at", None)
        if revoked is not None:
            value += f"revoked:{revoked.replace(microsecond=0, tzinfo=None).isoformat()}"
        return value

    def _now(self):
        # L'heure vient du générateur de Django : les tests qui la simulent (expiration des liens) s'appliquent ici.
        return default_token_generator._now()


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


link_token_generator = LinkTokenGenerator()
cancel_token_generator = CancelTokenGenerator()
