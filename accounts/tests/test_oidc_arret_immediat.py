"""Arrêt immédiat de la connexion Microsoft (RESCO_OIDC_ISSUER vidé) : les accès déjà obtenus sont fermés aussi.

docs/exploitation/connexion-oidc.md, §11, et incident.md, §9 bis : vider RESCO_OIDC_ISSUER puis redémarrer. Avant la
relecture C×D, seuls les nouveaux départs étaient coupés (pages /gestion/connexion-oidc* en 404) : une session ouverte
par Microsoft restait valable jusqu'à 8 heures, et une étape intermédiaire ouverte par le retour de Microsoft aboutissait
encore sur la page du code (ou des codes de secours). Désormais (core.middleware.auth_source_disabled) : un compte
Microsoft n'a plus ni session ni étape intermédiaire tant que la fonction est désactivée. Les comptes locaux (dont tous
les administrateurs) ne sont pas touchés.
"""

import time

from django.test import override_settings
from django.urls import reverse

from accounts import recovery
from accounts.tests.helpers import FIXED_TIME, PASSWORD, clock_at, code_for, make_agent
from accounts.tests.oidc_helpers import OidcTestCase, make_oidc_agent

STOPPED = override_settings(RESCO_OIDC_ISSUER="")


class KillSwitchSessionTests(OidcTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_oidc_agent(self.provider)

    def login_with_code(self):
        self.full_login()
        with clock_at():
            response = self.client.post(reverse("accounts:mfa_verify"), {"code": code_for(self.agent)})
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assert_logged_in(self.agent)

    def assert_closed(self):
        response = self.client.get(reverse("staff:agenda"))
        self.assertEqual(response.status_code, 302)
        # Page locale : la page Microsoft n'existe plus (404) tant que la fonction est désactivée.
        self.assertEqual(response["Location"], reverse("accounts:login") + "?suite=/gestion/agenda")
        self.assert_not_logged_in()

    def test_session_ouverte_avec_le_code_fermee_a_la_requete_suivante(self):
        self.login_with_code()
        self.assertEqual(self.client.get(reverse("staff:agenda")).status_code, 200)
        with STOPPED:
            self.assert_closed()

    @override_settings(RESCO_OIDC_TRUST_MFA="amr")
    def test_session_ouverte_avec_la_dispense_fermee_a_la_requete_suivante(self):
        self.provider.claims_override = {"amr": ["mfa"], "auth_time": int(time.time())}
        self.assertRedirects(self.full_login(), reverse("staff:home"), fetch_redirect_response=False)
        self.assert_logged_in(self.agent)
        with STOPPED:
            self.assert_closed()

    def test_fonction_reactivee_il_faut_se_reconnecter(self):
        self.login_with_code()
        with STOPPED:
            self.client.get(reverse("staff:agenda"))
        self.assert_not_logged_in()
        self.assertEqual(self.client.get(reverse("staff:agenda")).status_code, 302)

    def test_temoin_sans_arret_la_session_continue(self):
        self.login_with_code()
        self.assertEqual(self.client.get(reverse("staff:agenda")).status_code, 200)
        self.assert_logged_in(self.agent)

    def test_comptes_locaux_non_touches(self):
        local = make_agent()
        self.client.post(reverse("accounts:login"), {"email": local.email, "password": PASSWORD})
        with clock_at():
            self.client.post(reverse("accounts:mfa_verify"), {"code": code_for(local)})
        self.assert_logged_in(local)
        with STOPPED:
            self.assertEqual(self.client.get(reverse("staff:agenda")).status_code, 200)
        self.assert_logged_in(local)


class KillSwitchIntermediateStepTests(OidcTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_oidc_agent(self.provider)

    def back_from_microsoft(self):
        response = self.full_login()
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)

    def test_code_de_l_application_apres_l_arret(self):
        self.back_from_microsoft()
        with STOPPED, clock_at():
            response = self.client.post(reverse("accounts:mfa_verify"), {"code": code_for(self.agent)})
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assert_not_logged_in()
        self.assertNotIn("pre_mfa_user_id", self.client.session)

    def test_code_de_secours_apres_l_arret(self):
        codes = recovery.generate(self.agent)
        self.back_from_microsoft()
        with STOPPED:
            response = self.client.post(reverse("accounts:mfa_recovery"), {"recovery_code": codes[0]})
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assert_not_logged_in()
        self.assertEqual(recovery.remaining(self.agent), recovery.CODE_COUNT)  # code non consommé

    def test_temoin_sans_arret_le_code_connecte(self):
        self.back_from_microsoft()
        with clock_at():
            response = self.client.post(reverse("accounts:mfa_verify"), {"code": code_for(self.agent)})
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)


class KillSwitchActivationTests(OidcTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_oidc_agent(self.provider, with_mfa=False)

    def test_enregistrement_du_telephone_apres_l_arret(self):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode

        uid = urlsafe_base64_encode(force_bytes(self.agent.pk))
        url = reverse(
            "accounts:oidc_activation", kwargs={"uidb64": uid, "token": default_token_generator.make_token(self.agent)}
        )
        response = self.come_back(self.client.post(url))
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        self.client.get(reverse("accounts:mfa_setup"))
        secret = self.client.session["pre_mfa_secret"]
        with STOPPED, clock_at():
            response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret, at=FIXED_TIME)})
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.agent.refresh_from_db()
        self.assertFalse(self.agent.has_mfa)
        self.assert_not_logged_in()
