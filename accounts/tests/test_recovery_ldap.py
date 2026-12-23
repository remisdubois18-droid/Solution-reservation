"""Code de secours d'un compte de l'annuaire, sur la page de connexion commune (version 0.7.0-rc10).

Depuis l'audit du 21/12/2026 (AUT-01), le compte de l'annuaire se connecte en UN SEUL ENVOI sur la page commune :
adresse, mot de passe de sa session et, téléphone indisponible, un code de secours dans le champ du code. Le code de
secours est vérifié (sans être consommé) AVANT tout échange avec l'annuaire : faux, il est refusé sans appel à
l'annuaire et compte comme un échec de code ; juste, le mot de passe est vérifié par l'annuaire (budget d'échecs du
compte), puis le code est consommé et l'agent connecté. La page « code de secours » n'est plus atteinte par un compte
de l'annuaire. On compte les appels au faux `directory.authenticate`.
"""

from unittest import mock

from django.test import Client
from django.urls import reverse
from django.utils.html import escape

from accounts import directory, recovery
from accounts.authentication import FAILURES_PER_LEVEL
from accounts.directory import DirectoryResult
from accounts.forms import LOGIN_FAILED_MESSAGE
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

    def login(self, code=None, client=None):
        """L'envoi unique de la page commune, avec un code de secours dans le champ du code."""
        data = {"email": self.agent.email, "password": AGENT_PASSWORD, "code": self.codes[0] if code is None else code}
        return (client or self.client).post(reverse("accounts:login"), data)

    def assertRefusedBeforeDirectory(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, escape(LOGIN_FAILED_MESSAGE))
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertNotIn("pre_mfa_user_id", self.client.session)
        self.assertEqual(self.authenticate.call_count, 0)

    def events(self, kind):
        return SecurityEvent.objects.filter(kind=kind)


class LdapRecoveryLoginTests(LdapRecoveryTestCase):
    def test_champ_du_code_sur_la_page_de_connexion(self):
        """Plus de détour par la page du code (et son lien vers le code de secours) : le code de secours se saisit
        sur la page de connexion, dans le champ du code."""
        response = self.client.get(reverse("accounts:login"))
        self.assertContains(response, 'name="code"')
        self.assertContains(response, "ou un code de secours")

    def test_connexion_reussie(self):
        response = self.login()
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
        response = self.login(code="AAAAA-AAAAA")
        self.assertRefusedBeforeDirectory(response)  # aucun mot de passe envoyé
        self.assertEqual(StaffUser.objects.get(pk=self.agent.pk).failed_logins, 1)
        self.assertEqual(recovery.remaining(self.agent), 10)
        self.assertEqual(self.events("login_failed").get().detail["reason"], "ldap_bad_code")
        self.assertEqual(self.events("mfa_failed").count(), 1)

    def test_code_d_un_autre_agent_refuse(self):
        other = make_ldap_agent()
        other_code = recovery.generate(other)[0]
        response = self.login(code=other_code)
        self.assertRefusedBeforeDirectory(response)
        self.assertEqual(recovery.remaining(other), 10)
        self.assertEqual(recovery.remaining(self.agent), 10)

    def test_budget_de_l_annuaire_respecte(self):
        """Accès par l'annuaire suspendu : aucun mot de passe envoyé. Le code de secours est consommé : un code ne
        sert qu'à un seul essai (relecture de AUT-01)."""
        StaffUser.objects.filter(pk=self.agent.pk).update(ldap_locked_until="2100-01-01T00:00:00Z")
        response = self.login()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertNotIn("pre_mfa_user_id", self.client.session)
        self.assertEqual(recovery.remaining(self.agent), 9)

    def test_codes_faux_verrouillent_le_compte(self):
        for _ in range(FAILURES_PER_LEVEL):
            self.assertRefusedBeforeDirectory(self.login(code="AAAAA-AAAAA", client=Client()))
        self.assertIsNotNone(StaffUser.objects.get(pk=self.agent.pk).locked_until)
        response = self.login(client=Client())  # bon code de secours, bon mot de passe
        self.assertEqual(response.status_code, 200)  # compte verrouillé : refusé avant l'annuaire
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertEqual(recovery.remaining(self.agent), 10)


class OldAddressTests(LdapRecoveryTestCase):
    def test_ancienne_adresse_renvoyee_vers_la_page_commune(self):
        self.assertRedirects(self.client.get(OLD_URL), reverse("accounts:login"), fetch_redirect_response=False)

    def test_adresse_absente_si_l_annuaire_est_desactive(self):
        with ldap_settings(RESCO_LDAP_URI=""):
            self.assertEqual(self.client.get(OLD_URL).status_code, 404)
