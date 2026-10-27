"""Jetons des liens envoyés aux agents par e-mail (réinitialisation, invitation, activation annuaire ou Microsoft).

Même calcul que le générateur de Django (mot de passe, dernière connexion, adresse e-mail, heure ; valable
PASSWORD_RESET_TIMEOUT, 3 jours), plus la date d'annulation des liens par l'agent (StaffUser.links_revoked_at,
« je ne suis pas à l'origine de cette demande ») : l'annulation rend inutilisables tous les liens déjà envoyés.
Tant qu'aucune annulation n'a eu lieu, les jetons sont identiques à ceux de Django : les liens envoyés avant la
mise à jour qui a ajouté ce module restent valables.
"""

from django.contrib.auth.tokens import PasswordResetTokenGenerator, default_token_generator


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


link_token_generator = LinkTokenGenerator()
