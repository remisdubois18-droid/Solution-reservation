"""Durée de validité propre à chaque lien envoyé aux agents (constat d'audit AUT-09).

Avant la correction, un seul délai de 3 jours (PASSWORD_RESET_TIMEOUT) servait à la réinitialisation du mot de passe, à
l'invitation et à l'activation du téléphone, et un même jeton valait sur toutes ces adresses. Désormais :
réinitialisation 1 heure, activation du téléphone 24 heures, invitation 3 jours, et chaque sorte a son propre jeton.
"""

import datetime as dt
from unittest import mock

from django.contrib.auth.tokens import default_token_generator
from django.urls import reverse
from django.utils import timezone

from accounts import services
from accounts.tests.helpers import AccountsTestCase, last_email_link, make_agent, make_invited_user
from core.models import OutboundEmail

INVALID = "Ce lien n'est plus valable"


def later(**delta):
    """Heure simulée des jetons (heure locale sans fuseau, comme le générateur de Django)."""
    return mock.patch.object(default_token_generator, "_now", return_value=dt.datetime.now() + dt.timedelta(**delta))


class LinkLifetimeTests(AccountsTestCase):
    def reset_link(self, user=None):
        user = user or self.user
        services.send_password_reset(user)
        return last_email_link(user.email)

    def test_reinitialisation_valable_une_heure(self):
        link = self.reset_link()
        with later(minutes=59):
            self.assertContains(self.client.get(link), "new_password1")
        with later(minutes=61):
            self.assertContains(self.client.get(link), INVALID)
        with later(days=2):
            self.assertContains(self.client.get(link), INVALID)

    def test_activation_du_telephone_valable_24_heures(self):
        agent = make_agent(with_mfa=False)
        services.send_mfa_activation(agent, origin="administrateur")
        link = last_email_link(agent.email)
        with later(hours=23):
            self.assertContains(self.client.get(link), 'name="password"')
        with later(hours=25):
            self.assertContains(self.client.get(link), INVALID)

    def test_invitation_toujours_valable_3_jours(self):
        invited = make_invited_user()
        services.send_invitation(invited)
        link = last_email_link(invited.email)
        with later(days=2, hours=23):
            self.assertContains(self.client.get(link), "new_password1")
        with later(days=3, minutes=1):
            self.assertContains(self.client.get(link), INVALID)

    def test_un_lien_de_reinitialisation_n_ouvre_pas_l_invitation(self):
        link = self.reset_link()
        uid, token = link.rstrip("/").split("/")[-2:]
        invitation = reverse("accounts:invitation", kwargs={"uidb64": uid, "token": token})
        self.assertContains(self.client.get(invitation), INVALID)

    def test_une_invitation_n_ouvre_pas_la_reinitialisation(self):
        invited = make_invited_user()
        services.send_invitation(invited)
        uid, token = last_email_link(invited.email).rstrip("/").split("/")[-2:]
        reset = reverse("accounts:password_reset_confirm", kwargs={"uidb64": uid, "token": token})
        self.assertContains(self.client.get(reset), INVALID)

    def test_le_lien_du_telephone_permet_de_choisir_un_mot_de_passe_sans_telephone_enregistre(self):
        """La page d'activation propose « Mot de passe oublié ? » avec le même jeton : il reste accepté (24 heures)."""
        agent = make_agent(with_mfa=False)
        services.send_mfa_activation(agent, origin="administrateur")
        page = self.client.get(last_email_link(agent.email))
        reset_url = page.context["reset_url"]
        self.assertContains(self.client.get(reset_url), "new_password1")
        # Une fois un téléphone enregistré, ce jeton n'ouvre plus la réinitialisation.
        agent.totp_secret = "JBSWY3DPEHPK3PXP"
        agent.totp_confirmed_at = timezone.now()
        agent.save(update_fields=["totp_secret", "totp_confirmed_at"])
        self.assertContains(self.client.get(reset_url), INVALID)

    def test_textes_des_e_mails_et_des_pages(self):
        self.reset_link()
        body = OutboundEmail.objects.filter(kind="staff_password_reset").latest("pk").body_text
        self.assertIn("valable 1 heure", body)
        self.assertNotIn("3 jours", body)
        agent = make_agent(with_mfa=False)
        services.send_mfa_activation(agent, origin="administrateur")
        body = OutboundEmail.objects.filter(kind="staff_mfa_activation").latest("pk").body_text
        self.assertIn("valable 24 heures", body)
        sent = self.client.get(reverse("accounts:password_reset_sent"))
        self.assertContains(sent, "valable 1&nbsp;heure")

    def test_le_lien_du_telephone_n_ouvre_la_reinitialisation_qu_une_heure(self):
        """Relecture du chantier 9 : sur la page de réinitialisation, ce jeton permet de choisir un mot de passe sans
        connaître l'actuel ; il n'y vaut donc pas plus qu'un lien de réinitialisation (1 heure)."""
        agent = make_agent(with_mfa=False)
        services.send_mfa_activation(agent, origin="administrateur")
        link = last_email_link(agent.email)
        uid, token = link.rstrip("/").split("/")[-3:-1]
        reset = reverse("accounts:password_reset_confirm", kwargs={"uidb64": uid, "token": token})
        with later(minutes=59):
            self.assertContains(self.client.get(reset), "new_password1")
        with later(minutes=61):
            self.assertContains(self.client.get(reset), INVALID)
            page = self.client.get(link)
            self.assertContains(page, 'name="password"')  # la page d'activation reste valable 24 heures
            self.assertEqual(page.context["reset_url"], reverse("accounts:password_reset_request"))
