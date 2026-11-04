"""Pages de connexion par l'annuaire : non-régression des corrections de la revue.

- InvalidActivationLinkPageTests : la page « lien non valable » d'un lien d'ACTIVATION de l'annuaire renvoie vers
  « Connexion avec l'annuaire » (et l'administrateur), jamais vers « Mot de passe oublié », qui n'envoie rien à un
  compte de l'annuaire ; les liens locaux (invitation, réinitialisation) gardent leur bouton.
- ActivationExpiryTests : si l'étape intermédiaire (5 minutes) expire sur la page du code QR, l'agent de l'annuaire
  est renvoyé vers la page de l'annuaire avec la consigne de rouvrir son lien d'activation, et non vers la page
  locale (où son mot de passe de session est refusé) ; comptes locaux inchangés.
- PasswordFieldErrorTests : un mot de passe refusé par l'annuaire (après un code ou un lien valable) est relié au
  champ « Mot de passe de votre session » (aria-invalid, aria-describedby, lien du résumé d'erreurs), sur les deux
  pages ; les autres messages restent généraux, et le message unique d'avant le code ne désigne aucun champ.
"""

import datetime as dt
import re
from unittest import mock

from django.contrib.auth.tokens import default_token_generator
from django.test import Client
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from accounts import directory, services, views
from accounts.authentication import ENROLLMENT_SECONDS, SESSION_SECRET, SESSION_STARTED, SESSION_USER
from accounts.directory import DirectoryResult
from accounts.forms import LDAP_LOGIN_FAILED_MESSAGE, LDAP_PASSWORD_REFUSED_MESSAGE
from accounts.tests.helpers import NEW_PASSWORD, code_for, last_email_link, make_invited_user, messages_of
from accounts.tests.ldap_helpers import ldap_settings
from accounts.tests.test_ldap_activation import ActivationTestCase
from accounts.tests.test_login_ldap import LdapLoginTestCase
from accounts.tests.test_pages import inline_code_problems
from core.models import StaffUser

REFUSED = DirectoryResult(directory.BAD_CREDENTIALS, counts_as_failure=True, detail="password")
UNAVAILABLE = DirectoryResult(directory.UNAVAILABLE, detail="network")


# ---------------------------------------------------------------------------
# Page « lien non valable » d'un lien d'activation
# ---------------------------------------------------------------------------


class InvalidActivationLinkPageTests(ActivationTestCase):
    def assertDirectoryAdvice(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/link_invalid.html")
        self.assertContains(response, f'href="{reverse("accounts:ldap_login")}"')
        self.assertContains(response, "renvoyer l'e-mail d'activation")
        self.assertNotContains(response, reverse("accounts:password_reset_request"))
        self.assertNotContains(response, "Recevoir un nouveau lien")
        self.assertEqual(inline_code_problems(response.content.decode()), [])

    def assertLocalAdvice(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/link_invalid.html")
        self.assertContains(response, f'href="{reverse("accounts:password_reset_request")}"')
        self.assertNotContains(response, reverse("accounts:ldap_login"))
        self.assertNotContains(response, "annuaire")

    def test_lien_deja_servi_apres_l_activation(self):
        self.activate()
        self.enroll()  # connexion complète : le lien est mort (beaucoup d'agents le réutilisent pour se connecter)
        self.assertDirectoryAdvice(Client().get(self.link))
        self.assertDirectoryAdvice(Client().post(self.link, {"password": "x"}))

    def test_lien_expire(self):
        real_now = default_token_generator._now()
        later = real_now + dt.timedelta(days=3, hours=1)
        with mock.patch.object(default_token_generator, "_now", return_value=later):
            self.assertDirectoryAdvice(Client().get(self.link))

    def test_compte_desactive_pendant_l_echange(self):
        def deactivated_meanwhile(external_id, password):
            StaffUser.objects.filter(pk=self.agent.pk).update(is_active=False)
            return DirectoryResult(directory.OK)

        self.authenticate.side_effect = deactivated_meanwhile
        self.assertDirectoryAdvice(self.activate())

    def test_liens_locaux_inchanges(self):
        local = make_invited_user()
        uid = urlsafe_base64_encode(force_bytes(local.pk))
        for route in ("accounts:invitation", "accounts:password_reset_confirm"):
            with self.subTest(route), ldap_settings(RESCO_LDAP_URI=""):
                self.assertLocalAdvice(Client().get(reverse(route, args=[uid, "dgjjb5-0123456789abcdef"])))
            with self.subTest(route, fonction="activée"):
                self.assertLocalAdvice(Client().get(reverse(route, args=[uid, "dgjjb5-0123456789abcdef"])))


# ---------------------------------------------------------------------------
# Étape intermédiaire expirée pendant l'activation
# ---------------------------------------------------------------------------


class ActivationExpiryTests(ActivationTestCase):
    def open_qr_page(self, client=None):
        client = client or self.client
        response = self.activate(client=client)
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        self.assertEqual(client.get(reverse("accounts:mfa_setup")).status_code, 200)

    def expire(self, client=None):
        """Plus de ENROLLMENT_SECONDS (délai de l'activation d'un téléphone) se sont écoulées depuis le mot de passe."""
        session = (client or self.client).session
        session[SESSION_STARTED] -= ENROLLMENT_SECONDS + 60
        session.save()

    def assertSentBackToDirectoryPage(self, response, client=None):
        self.assertRedirects(response, reverse("accounts:ldap_login"), fetch_redirect_response=False)
        self.assertIn(views.LDAP_ACTIVATION_EXPIRED_MESSAGE, messages_of(response))
        self.assertNotIn(views.PRE_MFA_EXPIRED_MESSAGE, messages_of(response))
        self.assertNotIn(SESSION_USER, (client or self.client).session)
        self.assertFalse(self.fresh().has_mfa)

    def test_code_envoye_apres_l_expiration(self):
        self.open_qr_page()
        secret = self.client.session[SESSION_SECRET]
        self.expire()
        response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret)})
        self.assertSentBackToDirectoryPage(response)
        # Ce que dit le message fonctionne : le lien, rouvert, est toujours valable.
        self.assertEqual(self.client.get(self.link).status_code, 200)
        self.assertTemplateUsed(self.client.get(self.link), "accounts/ldap_activation.html")

    def test_page_du_code_qr_rouverte_apres_l_expiration(self):
        self.open_qr_page()
        self.expire()
        self.assertSentBackToDirectoryPage(self.client.get(reverse("accounts:mfa_setup")))

    def test_fonction_desactivee_entre_temps(self):
        self.open_qr_page()
        self.expire()
        with ldap_settings(RESCO_LDAP_URI=""):
            response = self.client.get(reverse("accounts:mfa_setup"))
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertIn(views.PRE_MFA_EXPIRED_MESSAGE, messages_of(response))

    def test_invitation_locale_inchangee(self):
        local = make_invited_user()
        services.send_invitation(local)
        client = Client()
        link = last_email_link(local.email)
        response = client.post(link, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        self.expire(client)
        response = client.get(reverse("accounts:mfa_setup"))
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertIn(views.PRE_MFA_EXPIRED_MESSAGE, messages_of(response))


# ---------------------------------------------------------------------------
# Mot de passe refusé : relié au champ (accessibilité)
# ---------------------------------------------------------------------------


def password_input(html):
    return re.search(r'<input[^>]*name="password"[^>]*>', html).group(0)


class PasswordFieldErrorMixin:
    def assertPasswordFieldMarked(self, response):
        html = response.content.decode()
        field = password_input(html)
        self.assertIn('aria-invalid="true"', field)
        self.assertIn("erreur-password", re.search(r'aria-describedby="([^"]*)"', field).group(1))
        self.assertIn('id="erreur-password"', html)
        self.assertIn('href="#id_password"', html)  # le résumé d'erreurs mène au champ
        self.assertEqual(response.context["form"].errors["password"], [LDAP_PASSWORD_REFUSED_MESSAGE])

    def assertNoFieldMarked(self, response):
        html = response.content.decode()
        self.assertNotIn("aria-invalid", html)
        self.assertNotIn('href="#id_', html)


class PasswordFieldErrorTests(PasswordFieldErrorMixin, LdapLoginTestCase):
    def test_mot_de_passe_refuse_par_l_annuaire(self):
        self.authenticate.return_value = REFUSED
        self.assertPasswordFieldMarked(self.post())

    def test_mot_de_passe_fait_d_espaces(self):
        self.assertPasswordFieldMarked(self.post(password="   "))
        self.assertEqual(self.authenticate.call_count, 0)

    def test_n_ieme_refus_la_suspension_reste_un_message_general(self):
        self.authenticate.return_value = REFUSED
        for _ in range(3):
            response = self.post(client=Client())
        self.assertPasswordFieldMarked(response)
        general = response.context["form"].non_field_errors()
        self.assertEqual(len(general), 1)
        self.assertIn("suspendu jusqu'à", general[0])

    def test_autres_issues_messages_generaux(self):
        self.authenticate.return_value = UNAVAILABLE
        self.assertNoFieldMarked(self.post())

    def test_refus_avant_le_code_aucun_champ_designe(self):
        response = self.post(code=self.wrong_code())
        self.assertContains(response, "Identifiants incorrects")
        self.assertEqual(response.context["form"].non_field_errors(), [LDAP_LOGIN_FAILED_MESSAGE])
        self.assertNoFieldMarked(response)


class ActivationPasswordFieldErrorTests(PasswordFieldErrorMixin, ActivationTestCase):
    def test_mot_de_passe_refuse_par_l_annuaire(self):
        self.authenticate.return_value = REFUSED
        self.assertPasswordFieldMarked(self.activate())

    def test_n_ieme_refus(self):
        self.authenticate.return_value = REFUSED
        for _ in range(3):
            response = self.activate()
        self.assertPasswordFieldMarked(response)
        self.assertIn("suspendu jusqu'à", response.context["form"].non_field_errors()[0])

    def test_annuaire_indisponible_message_general(self):
        self.authenticate.return_value = UNAVAILABLE
        self.assertNoFieldMarked(self.activate())
