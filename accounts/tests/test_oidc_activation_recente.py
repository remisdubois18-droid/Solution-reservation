"""Activation d'un compte Microsoft : authentification Microsoft faite PENDANT la tentative (relecture C×D).

Le cas : un agent dont le compte est relié à Microsoft se fait voler son téléphone déverrouillé (Outlook et session
Microsoft ouverts), ou sa session Microsoft 365 par hameçonnage relayé. L'administrateur applique la procédure
« téléphone perdu ou volé » : « Réinitialiser la double authentification » envoie aussitôt le lien d'activation…
dans la boîte Microsoft 365 que le voleur lit. Sans contrôle, le voleur ouvrait le lien, Microsoft reprenait la session
déjà ouverte sans rien redemander, et il enregistrait SON téléphone. Désormais, pour une activation (seul chemin vers
mfa_setup pour un compte Microsoft) : la demande porte prompt=login et max_age, et le jeton doit prouver une
authentification faite après le départ de la tentative (« auth_time », accounts.oidc._check_fresh_authentication).
"""

import re
import time

from django.contrib.auth.tokens import default_token_generator
from django.test import Client
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.html import escape
from django.utils.http import urlsafe_base64_encode

from accounts import oidc, services
from accounts.authentication import SESSION_SECRET
from accounts.tests.helpers import clock_at, code_for
from accounts.tests.oidc_helpers import OidcTestCase, events, make_oidc_agent, path_of, query_of
from accounts.views_oidc import OIDC_FAILED_MESSAGE
from core.models import OutboundEmail


class FreshAuthenticationTestCase(OidcTestCase):
    def activation_url(self, user):
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        return reverse(
            "accounts:oidc_activation", kwargs={"uidb64": uid, "token": default_token_generator.make_token(user)}
        )

    def mailed_link(self, user):
        """Lien d'activation de l'e-mail mis en file (staff_oidc_welcome), comme le lirait la boîte de l'agent."""
        mail = OutboundEmail.objects.filter(to_address=user.email, kind="staff_oidc_welcome").latest("pk")
        return re.search(r"http://testserver(/gestion/connexion-oidc/activation/\S+/)", mail.body_text).group(1)

    def activate_with(self, url, auth_time, client=None):
        """Départ par le bouton de la page d'activation, puis retour de Microsoft avec ce « auth_time » (None :
        revendication absente). Renvoie (paramètres de la demande d'autorisation, réponse du retour)."""
        client = client or self.client
        start = client.post(url)
        self.assertEqual(start.status_code, 302, start.content[:300])
        params = query_of(start["Location"])
        self.provider.claims_override = {"auth_time": auth_time}
        return params, client.get(path_of(self.provider.authorize(params)))

    def assert_refused(self, response, client=None):
        client = client or self.client
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, escape(OIDC_FAILED_MESSAGE))
        self.assertContains(response, "Continuer avec Microsoft")  # page d'activation réaffichée
        self.assertNotIn("pre_mfa_user_id", client.session)
        self.assertRedirects(
            client.get(reverse("accounts:mfa_setup")), reverse("accounts:login"), fetch_redirect_response=False
        )
        failed = events("login_failed")[-1]
        self.assertEqual((failed.detail["reason"], failed.detail["detail"]), ("oidc_token_invalid", "auth_time"))
        self.assertEqual(events("oidc_token_invalid")[-1].detail, {"check": "auth_time"})


class ActivationRequestTests(FreshAuthenticationTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_oidc_agent(self.provider, with_mfa=False)

    def test_la_demande_d_activation_exige_une_nouvelle_authentification(self):
        params = query_of(self.client.post(self.activation_url(self.agent))["Location"])
        self.assertEqual(params["prompt"], "login")
        self.assertEqual(params["max_age"], str(oidc.MAX_TOKEN_AGE_SECONDS))
        self.assertEqual(params["max_age"], "600")
        self.assertNotIn("claims", params)  # la dispense (acrs) n'a rien à voir ici

    def test_la_connexion_ordinaire_garde_le_choix_du_compte(self):
        params = query_of(self.start_login()["Location"])
        self.assertEqual(params["prompt"], "select_account")
        self.assertNotIn("max_age", params)

    def test_authentification_recente_acceptee(self):
        _params, response = self.activate_with(self.activation_url(self.agent), int(time.time()))
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("accounts:mfa_setup")).status_code, 200)

    def test_session_microsoft_vieille_de_trois_jours_refusee(self):
        _params, response = self.activate_with(self.activation_url(self.agent), int(time.time()) - 3 * 86400)
        self.assert_refused(response)

    def test_jeton_sans_auth_time_refuse(self):
        _params, response = self.activate_with(self.activation_url(self.agent), None)
        self.assert_refused(response)

    def test_authentification_anterieure_au_depart_refusee(self):
        # Moins de 10 minutes, mais AVANT le clic sur « Continuer avec Microsoft » : session déjà ouverte.
        _params, response = self.activate_with(self.activation_url(self.agent), int(time.time()) - 5 * 60)
        self.assert_refused(response)

    def test_authentification_dans_le_futur_refusee(self):
        _params, response = self.activate_with(self.activation_url(self.agent), int(time.time()) + 3600)
        self.assert_refused(response)

    def test_auth_time_mal_forme_refuse(self):
        _params, response = self.activate_with(self.activation_url(self.agent), str(int(time.time())))
        self.assert_refused(response)

    def test_la_connexion_ordinaire_n_exige_pas_auth_time(self):
        self.agent.delete()
        active = make_oidc_agent(self.provider)
        self.provider.claims_override = {"auth_time": None}
        response = self.full_login()
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)
        self.assertEqual(self.client.session.get("pre_mfa_user_id"), active.pk)


class StolenSessionAfterResetTests(FreshAuthenticationTestCase):
    """Le parcours du constat : réinitialisation par l'administrateur, lien lu dans la boîte Microsoft 365 volée."""

    def setUp(self):
        super().setUp()
        self.agent = make_oidc_agent(self.provider)
        self.old_secret = self.agent.totp_secret
        self.assertTrue(services.reset_mfa(self.agent))
        self.link = self.mailed_link(self.agent)

    def test_le_voleur_ne_peut_pas_enregistrer_son_telephone(self):
        thief = Client()
        _params, response = self.activate_with(self.link, int(time.time()) - 3 * 86400, client=thief)
        self.assert_refused(response, client=thief)
        self.agent.refresh_from_db()
        self.assertFalse(self.agent.has_mfa)
        self.assertNotIn("_auth_user_id", thief.session)

    def test_le_vrai_agent_active_ensuite_avec_son_mot_de_passe(self):
        Client().post(self.link)  # le voleur part chez Microsoft, mais ne peut pas se réauthentifier
        _params, response = self.activate_with(self.link, int(time.time()))
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        self.client.get(reverse("accounts:mfa_setup"))
        secret = self.client.session[SESSION_SECRET]
        with clock_at():
            done = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret)})
        self.assertRedirects(done, reverse("accounts:recovery_codes"), fetch_redirect_response=False)
        self.agent.refresh_from_db()
        self.assertTrue(self.agent.has_mfa)
        self.assertNotEqual(self.agent.totp_secret, self.old_secret)
