"""Code de secours d'un compte de l'annuaire, sur la page de connexion commune (version 0.7.0-rc10).

Le compte de l'annuaire saisit d'abord le mot de passe de sa session (vérifié par l'annuaire, budget d'échecs du
compte), puis, téléphone indisponible, un code de secours sur la même page « code de secours » qu'un compte local.
On compte les appels au faux `directory.authenticate`.
"""

from unittest import mock

from django.test import Client
from django.urls import reverse

from accounts import directory, recovery
from accounts.authentication import FAILURES_PER_LEVEL
from accounts.directory import DirectoryResult
from accounts.tests.helpers import messages_of
from accounts.tests.ldap_helpers import AGENT_PASSWORD, LdapTestCase, ldap_settings, make_ldap_agent
from core.models import OutboundEmail, SecurityEvent, StaffUser

OLD_URL = "/gestion/connexion-annuaire/secours"
ACCEPTED = DirectoryResult(directory.OK)


class LdapRecoveryTestCase(LdapTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_ldap_agent()
        self.codes = recovery.generate(self.agent)
        self.authenticate = self.enterContext(mock.patch.object(directory, "authenticate", return_value=ACCEPTED))

    def password_step(self, client=None):
        response = (client or self.client).post(
            reverse("accounts:login"), {"email": self.agent.email, "password": AGENT_PASSWORD}
        )
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)

    def recovery_step(self, code=None, client=None):
        return (client or self.client).post(
            reverse("accounts:mfa_recovery"), {"recovery_code": self.codes[0] if code is None else code}
        )

    def events(self, kind):
        return SecurityEvent.objects.filter(kind=kind)


class LdapRecoveryLoginTests(LdapRecoveryTestCase):
    def test_lien_depuis_la_page_du_code(self):
        self.password_step()
        response = self.client.get(reverse("accounts:mfa_verify"))
        self.assertContains(response, f'href="{reverse("accounts:mfa_recovery")}"')

    def test_connexion_reussie(self):
        self.password_step()
        response = self.recovery_step()
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        session = self.client.session
        self.assertEqual(session["_auth_user_id"], str(self.agent.pk))
        self.assertIs(session["mfa_verified"], True)
        self.assertEqual(self.authenticate.call_count, 1)
        self.assertEqual(recovery.remaining(self.agent), 9)
        self.assertEqual(self.events("recovery_code_used").get().detail, {"remaining": 9})
        self.assertTrue(OutboundEmail.objects.filter(kind="staff_recovery_code_used").exists())
        self.assertTrue(any("Il vous reste 9" in text for text in messages_of(response)))

    def test_code_faux(self):
        self.password_step()
        response = self.recovery_step(code="AAAAA-AAAAA")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(StaffUser.objects.get(pk=self.agent.pk).failed_logins, 1)
        self.assertEqual(recovery.remaining(self.agent), 10)
        self.assertEqual(self.authenticate.call_count, 1)  # le seul mot de passe envoyé

    def test_code_d_un_autre_agent_refuse(self):
        other = make_ldap_agent()
        other_code = recovery.generate(other)[0]
        self.password_step()
        self.recovery_step(code=other_code)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(recovery.remaining(other), 10)

    def test_budget_de_l_annuaire_respecte(self):
        """Accès par l'annuaire suspendu : aucun mot de passe envoyé, aucune étape du code de secours."""
        StaffUser.objects.filter(pk=self.agent.pk).update(ldap_locked_until="2100-01-01T00:00:00Z")
        response = self.client.post(reverse("accounts:login"), {"email": self.agent.email, "password": AGENT_PASSWORD})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertNotIn("pre_mfa_user_id", self.client.session)

    def test_codes_faux_verrouillent_le_compte(self):
        self.password_step()
        for _ in range(FAILURES_PER_LEVEL):
            self.recovery_step(code="AAAAA-AAAAA")
        self.assertIsNotNone(StaffUser.objects.get(pk=self.agent.pk).locked_until)
        response = Client().post(reverse("accounts:login"), {"email": self.agent.email, "password": AGENT_PASSWORD})
        self.assertEqual(response.status_code, 200)  # compte verrouillé : refusé avant l'annuaire
        self.assertEqual(self.authenticate.call_count, 1)
        self.assertEqual(recovery.remaining(self.agent), 10)


class OldAddressTests(LdapRecoveryTestCase):
    def test_ancienne_adresse_renvoyee_vers_la_page_commune(self):
        self.assertRedirects(self.client.get(OLD_URL), reverse("accounts:login"), fetch_redirect_response=False)

    def test_adresse_absente_si_l_annuaire_est_desactive(self):
        with ldap_settings(RESCO_LDAP_URI=""):
            self.assertEqual(self.client.get(OLD_URL).status_code, 404)
