"""Page « Connexion avec l'annuaire et un code de secours » (accounts.views.ldap_recovery_login_view).

Règle d'or (docs/cadrage/05-connexion-annuaire.md, D4/D5) : AUCUN mot de passe ne part vers l'annuaire sans
second facteur valable. Le code de secours est vérifié ET consommé avant toute liaison : un code = un seul essai
de mot de passe d'annuaire. On le vérifie en comptant les appels au faux `directory.authenticate`.
"""

from unittest import mock

from django.urls import reverse

from accounts import directory, recovery
from accounts.authentication import FAILURES_PER_LEVEL
from accounts.directory import DirectoryResult
from accounts.forms import LDAP_LOGIN_FAILED_MESSAGE, LDAP_PASSWORD_REFUSED_MESSAGE
from accounts.tests.helpers import make_agent, messages_of
from accounts.tests.ldap_helpers import AGENT_PASSWORD, LdapTestCase, ldap_settings, make_ldap_agent
from core.models import OutboundEmail, SecurityEvent, StaffUser

URL = "/gestion/connexion-annuaire/secours"
ACCEPTED = DirectoryResult(directory.OK)
REFUSED = DirectoryResult(directory.BAD_CREDENTIALS, counts_as_failure=True, detail="password")


class LdapRecoveryTestCase(LdapTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_ldap_agent()
        self.codes = recovery.generate(self.agent)
        self.authenticate = self.enterContext(mock.patch.object(directory, "authenticate", return_value=ACCEPTED))

    def post(self, code=None, password=AGENT_PASSWORD, user=None, **extra):
        user = user or self.agent
        data = {"email": user.email, "password": password, "code": self.codes[0] if code is None else code}
        data.update(extra)
        return self.client.post(URL, data)

    def events(self, kind):
        return SecurityEvent.objects.filter(kind=kind)


class LdapRecoveryLoginTests(LdapRecoveryTestCase):
    def test_lien_depuis_la_page_de_l_annuaire(self):
        response = self.client.get(reverse("accounts:ldap_login"))
        self.assertContains(response, f'href="{URL}"')

    def test_page_accessible(self):
        response = self.client.get(URL)
        html = response.content.decode()
        for name in ("email", "password", "code"):
            self.assertIn(f'id="id_{name}"', html)
        self.assertIn('<label for="id_code">Code de secours</label>', html)
        self.assertIn("Chaque code ne sert qu'une fois, même si le mot de passe est refusé", html)

    def test_connexion_reussie(self):
        response = self.post()
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        session = self.client.session
        self.assertEqual(session["_auth_user_id"], str(self.agent.pk))
        self.assertIs(session["mfa_verified"], True)
        self.assertEqual(self.authenticate.call_count, 1)
        self.assertEqual(recovery.remaining(self.agent), 9)
        self.assertEqual(self.events("recovery_code_used").get().detail, {"remaining": 9})
        self.assertTrue(OutboundEmail.objects.filter(kind="staff_recovery_code_used").exists())
        self.assertTrue(any("Il vous reste 9" in text for text in messages_of(response)))

    def test_code_faux_aucun_mot_de_passe_vers_l_annuaire(self):
        response = self.post(code="AAAAA-AAAAA")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertContains(response, "Identifiants incorrects")
        self.assertEqual(self.events("login_failed").get().detail["reason"], "ldap_bad_recovery_code")
        self.assertEqual(StaffUser.objects.get(pk=self.agent.pk).failed_logins, 1)
        self.assertEqual(recovery.remaining(self.agent), 10)

    def test_code_deja_utilise_aucun_mot_de_passe_vers_l_annuaire(self):
        recovery.consume(self.agent, self.codes[0])
        self.post()
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertEqual(self.events("login_failed").get().detail["reason"], "ldap_recovery_replay")

    def test_code_d_un_autre_agent_refuse(self):
        other = make_ldap_agent()
        other_code = recovery.generate(other)[0]
        self.post(code=other_code)
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertEqual(recovery.remaining(other), 10)

    def test_le_code_est_consomme_meme_si_le_mot_de_passe_est_refuse(self):
        """Un code de secours ne vaut qu'un essai de mot de passe : sinon, un code volé servirait sans fin."""
        self.authenticate.return_value = REFUSED
        response = self.post()
        self.assertContains(response, LDAP_PASSWORD_REFUSED_MESSAGE.replace("'", "&#x27;"))
        self.assertEqual(recovery.remaining(self.agent), 9)
        self.authenticate.return_value = ACCEPTED
        self.post()  # même code : refusé AVANT l'annuaire
        self.assertEqual(self.authenticate.call_count, 1)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_budget_de_l_annuaire_inchange(self):
        """Le code de secours ne contourne pas la suspension de l'accès par l'annuaire (ldap_failures)."""
        StaffUser.objects.filter(pk=self.agent.pk).update(ldap_locked_until="2100-01-01T00:00:00Z")
        self.post()
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_compte_local_refuse_message_unique(self):
        local = make_agent()
        local_code = recovery.generate(local)[0]
        response = self.post(user=local, code=local_code)
        self.assertContains(response, LDAP_LOGIN_FAILED_MESSAGE.replace("'", "&#x27;"))
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertEqual(recovery.remaining(local), 10)

    def test_cinq_codes_faux_verrouillent_le_compte(self):
        for _ in range(FAILURES_PER_LEVEL):
            self.post(code="AAAAA-AAAAA")
        self.assertIsNotNone(StaffUser.objects.get(pk=self.agent.pk).locked_until)
        self.post()  # bon code, compte verrouillé
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertEqual(recovery.remaining(self.agent), 10)

    def test_format_invalide(self):
        response = self.post(code="123456")
        self.assertContains(response, "Un code de secours comporte 10")
        self.assertEqual(self.authenticate.call_count, 0)


class DisabledTests(LdapRecoveryTestCase):
    def test_page_absente_si_l_annuaire_est_desactive(self):
        with ldap_settings(RESCO_LDAP_URI=""):
            self.assertEqual(self.client.get(URL).status_code, 404)
            self.assertEqual(self.post().status_code, 404)
        self.assertEqual(recovery.remaining(self.agent), 10)
