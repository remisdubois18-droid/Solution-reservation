"""Audit du 21/12/2026, AUT-01 et AUT-07 : le mot de passe d'un compte de l'annuaire ne part vers l'annuaire qu'avec
un code valable (docs/cadrage/05-connexion-annuaire.md, §4.1, « règle d'or »), et le temps de réponse ne dit rien de
l'état du compte.

Avant la correction, la page de connexion commune envoyait le mot de passe à l'annuaire dès la première étape : depuis
Internet, on pouvait essayer des mots de passe Windows d'agents (un même mot de passe sur beaucoup de comptes) et faire
bloquer leur accès. Ces tests échouent sur la version 1.4.2 : sans code, l'annuaire y est appelé.
"""

import datetime as dt
from unittest import mock

from django.contrib.auth.hashers import check_password
from django.test import Client
from django.urls import reverse
from django.utils.html import escape

from accounts import directory, recovery
from accounts.directory import DirectoryResult
from accounts.forms import LOGIN_FAILED_MESSAGE
from accounts.tests.helpers import FIXED_TIME, PASSWORD, clock_at, code_for, make_agent
from accounts.tests.ldap_helpers import AGENT_PASSWORD, LdapTestCase, ldap_settings, make_ldap_agent
from accounts.views import RECOVERY_CODE_SPENT_MESSAGE
from core import timeutils
from core.models import OutboundEmail, SecurityEvent, StaffUser

ACCEPTED = DirectoryResult(directory.OK)
REFUSED = DirectoryResult(directory.BAD_CREDENTIALS, counts_as_failure=True, detail="password")


class CodeAvantAnnuaireTests(LdapTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_ldap_agent()
        self.authenticate = self.enterContext(mock.patch.object(directory, "authenticate", return_value=ACCEPTED))
        self.enterContext(clock_at())

    def post(self, user=None, password=AGENT_PASSWORD, code="", client=None, **extra):
        user = user or self.agent
        data = {"email": user.email, "password": password, "code": code, **extra}
        return (client or self.client).post(reverse("accounts:login"), data)

    def wrong_code(self):
        valid = {code_for(self.agent, FIXED_TIME + delta) for delta in (-30, 0, 30)}
        return next(code for code in ("123456", "654321", "111111") if code not in valid)

    def reason(self):
        return SecurityEvent.objects.filter(kind="login_failed").order_by("pk").last().detail["reason"]

    def assertLoggedIn(self, client=None):
        session = (client or self.client).session
        self.assertEqual(session.get("_auth_user_id"), str(self.agent.pk))
        self.assertIs(session.get("mfa_verified"), True)

    def test_sans_code_aucun_envoi_a_l_annuaire(self):
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, escape(LOGIN_FAILED_MESSAGE))
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertEqual(self.reason(), "ldap_code_missing")
        self.assertNotIn("pre_mfa_user_id", self.client.session)
        self.assertEqual(StaffUser.objects.get(pk=self.agent.pk).ldap_failures, 0)

    def test_code_faux_aucun_envoi_et_echec_compte(self):
        response = self.post(code=self.wrong_code())
        self.assertContains(response, escape(LOGIN_FAILED_MESSAGE))
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertEqual(self.reason(), "ldap_bad_code")
        user = StaffUser.objects.get(pk=self.agent.pk)
        self.assertEqual((user.failed_logins, user.ldap_failures), (1, 0))
        self.assertEqual(SecurityEvent.objects.filter(kind="mfa_failed").count(), 1)

    def test_texte_qui_n_est_pas_un_code(self):
        self.post(code="pas-un-code")
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertEqual(self.reason(), "ldap_bad_code")

    def test_pulverisation_d_un_mot_de_passe_courant_sur_beaucoup_de_comptes(self):
        """Un même mot de passe courant essayé sur 30 comptes de l'annuaire, depuis 30 adresses : rien ne part vers
        l'annuaire, aucun compte n'est approché du seuil de blocage de l'annuaire."""
        agents = [make_ldap_agent() for _ in range(30)]
        for number, agent in enumerate(agents):
            self.post(agent, password="Montlucon2026!", client=Client(REMOTE_ADDR=f"203.0.113.{number + 1}"))
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertFalse(StaffUser.objects.filter(ldap_failures__gt=0).exists())

    def test_code_juste_connexion_en_un_envoi(self):
        response = self.post(code=code_for(self.agent))
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.authenticate.assert_called_once_with(self.agent.external_id, AGENT_PASSWORD)
        self.assertLoggedIn()
        # Code consommé : le même code ne sert pas deux fois, et le second essai ne part pas vers l'annuaire.
        second = self.post(code=code_for(self.agent), client=Client())
        self.assertContains(second, escape(LOGIN_FAILED_MESSAGE))
        self.assertEqual(self.authenticate.call_count, 1)

    def test_mot_de_passe_refuse_avec_un_code_juste(self):
        self.authenticate.return_value = REFUSED
        response = self.post(code=code_for(self.agent))
        self.assertContains(response, escape(LOGIN_FAILED_MESSAGE))
        self.assertEqual(self.authenticate.call_count, 1)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(StaffUser.objects.get(pk=self.agent.pk).ldap_failures, 1)

    def test_un_code_un_seul_mot_de_passe_envoye(self):
        """Relecture : un code valable ne permet qu'un seul envoi à l'annuaire, même si le mot de passe est refusé."""
        self.authenticate.return_value = REFUSED
        code = code_for(self.agent)
        self.post(code=code)
        self.post(code=code, password="Autre-essai-2", client=Client())
        self.assertEqual(self.authenticate.call_count, 1)
        codes = recovery.generate(self.agent)
        self.post(code=codes[0], client=Client())
        self.post(code=codes[0], password="Autre-essai-3", client=Client())
        self.assertEqual(self.authenticate.call_count, 2)

    def test_codes_faux_ne_bloquent_pas_le_bon_code_par_le_compteur_du_compte(self):
        """Relecture : des codes faux envoyés par un tiers (verrou levé entre deux salves) ne font pas refuser par le
        compteur du compte (429) la connexion de l'agent avec le bon code."""
        for number in range(12):
            StaffUser.objects.filter(pk=self.agent.pk).update(failed_logins=0, locked_until=None)
            self.post(code=self.wrong_code(), client=Client(REMOTE_ADDR=f"198.51.100.{number + 1}"))
        StaffUser.objects.filter(pk=self.agent.pk).update(failed_logins=0, locked_until=None)
        from core.models import RateLimitBucket

        RateLimitBucket.objects.filter(key__contains="login-email").delete()  # l'appareil reconnu y échappe
        response = self.post(code=code_for(self.agent))
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)

    def test_code_de_secours(self):
        codes = recovery.generate(self.agent)
        response = self.post(code=codes[0])
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assertLoggedIn()
        self.assertEqual(recovery.remaining(StaffUser.objects.get(pk=self.agent.pk)), len(codes) - 1)
        self.assertEqual(SecurityEvent.objects.filter(kind="recovery_code_used").count(), 1)

    def test_code_de_secours_note_et_signale_meme_si_la_connexion_n_aboutit_pas(self):
        for result, told in ((REFUSED, False), (DirectoryResult(directory.UNAVAILABLE), True)):
            with self.subTest(result=result.status):
                SecurityEvent.objects.all().delete()
                OutboundEmail.objects.all().delete()
                self.authenticate.return_value = result
                codes = recovery.generate(self.agent)
                response = self.post(code=codes[0], client=Client())
                self.assertEqual(response.status_code, 200)
                self.assertEqual(recovery.remaining(StaffUser.objects.get(pk=self.agent.pk)), len(codes) - 1)
                self.assertEqual(SecurityEvent.objects.filter(kind="recovery_code_used", user=self.agent).count(), 1)
                self.assertEqual(OutboundEmail.objects.filter(kind="staff_recovery_code_used").count(), 1)
                # Annuaire en panne : l'agent sait qu'il lui faut un autre code. Mot de passe refusé : message unique.
                self.assertEqual(escape(RECOVERY_CODE_SPENT_MESSAGE) in response.content.decode(), told)

    def test_code_de_secours_deja_utilise(self):
        codes = recovery.generate(self.agent)
        recovery.consume(self.agent, codes[0])
        self.post(code=codes[0])
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertEqual(self.reason(), "ldap_bad_code")

    def test_refus_sans_reseau_meme_cout_aut_07(self):
        """Bail ou suspension en cours (code juste) : empreinte factice calculée, comme pour les autres refus."""
        StaffUser.objects.filter(pk=self.agent.pk).update(ldap_locked_until=timeutils.now() + dt.timedelta(minutes=5))
        with mock.patch("accounts.views.check_password", wraps=check_password) as spy:
            self.post(code=code_for(self.agent))
        self.assertEqual(self.authenticate.call_count, 0)
        self.assertEqual(spy.call_count, 1)

    def test_champ_code_affiche_seulement_avec_l_annuaire(self):
        self.assertContains(self.client.get(reverse("accounts:login")), 'name="code"')
        with ldap_settings(RESCO_LDAP_URI=""):
            self.assertNotContains(Client().get(reverse("accounts:login")), 'name="code"')


class CompteLocalAvecCodeTests(LdapTestCase):
    """Un compte local peut donner son code sur la page de connexion (champ affiché avec l'annuaire)."""

    def setUp(self):
        super().setUp()
        self.enterContext(clock_at())
        self.local = make_agent()

    def test_code_juste_connexion_directe(self):
        response = self.client.post(
            reverse("accounts:login"), {"email": self.local.email, "password": PASSWORD, "code": code_for(self.local)}
        )
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assertIs(self.client.session.get("mfa_verified"), True)

    def test_code_faux_page_du_code(self):
        valid = {code_for(self.local, FIXED_TIME + delta) for delta in (-30, 0, 30)}
        wrong = next(code for code in ("123456", "654321", "111111") if code not in valid)
        response = self.client.post(
            reverse("accounts:login"), {"email": self.local.email, "password": PASSWORD, "code": wrong}
        )
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)
        self.assertNotIn("mfa_verified", self.client.session)
        self.assertEqual(StaffUser.objects.get(pk=self.local.pk).failed_logins, 1)

    def test_code_vide_inchange(self):
        response = self.client.post(reverse("accounts:login"), {"email": self.local.email, "password": PASSWORD})
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)
