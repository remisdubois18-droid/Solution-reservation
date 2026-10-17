"""Déconnexion après inactivité : l'agent est renvoyé vers la page de connexion de SON mode (relecture C×D).

Avant : StaffIdleTimeoutMiddleware renvoyait toujours vers la page LOCALE (e-mail et mot de passe), inutilisable pour un
agent de l'annuaire ou Microsoft ; un agent Microsoft y était même invité à taper son mot de passe Microsoft dans un
formulaire de l'application. Le message « expiré par inactivité » était consommé sur cette page, et n'apparaissait
jamais sur la page de l'annuaire ou de Microsoft. Désormais : page du mode du compte si la fonction est activée
(core.middleware.login_url_for), aussi au rechargement qui suit l'ouverture d'un rendez-vous par script.
"""

from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.tests.helpers import make_agent
from accounts.tests.ldap_helpers import ldap_settings, make_ldap_agent
from accounts.tests.oidc_helpers import OidcTestCase, make_oidc_agent
from core import timeutils
from core.middleware import SESSION_ACTIVITY, SESSION_EXPIRED, SESSION_EXPIRED_SOURCE, SESSION_LOGIN_AT

MESSAGE = "Votre session a expiré par inactivité"
APPOINTMENT = "/gestion/reservations/123/"


class IdleMixin:
    def idle_session(self, user, minutes=31):
        """Agent connecté (double authentification faite), sans activité depuis `minutes` minutes."""
        self.client.force_login(user)
        session = self.client.session
        now = int(timeutils.now().timestamp())
        session["mfa_verified"] = True
        session[SESSION_LOGIN_AT] = now - minutes * 60
        session[SESSION_ACTIVITY] = now - minutes * 60
        session.save()

    def assert_sent_to(self, response, page, path="/gestion/agenda"):
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], reverse(page) + f"?suite={path}")
        self.assertNotIn("_auth_user_id", self.client.session)


class DirectoryAgentIdleTests(IdleMixin, TestCase):
    def setUp(self):
        self.enterContext(ldap_settings())
        self.agent = make_ldap_agent()

    def test_renvoye_vers_la_page_de_l_annuaire_avec_le_message(self):
        self.idle_session(self.agent)
        response = self.client.get(reverse("staff:agenda"))
        self.assert_sent_to(response, "accounts:ldap_login")
        page = self.client.get(response["Location"])
        self.assertContains(page, MESSAGE)
        self.assertNotIn(SESSION_EXPIRED, self.client.session)
        self.assertNotIn(SESSION_EXPIRED_SOURCE, self.client.session)
        # Une seule fois.
        self.assertNotContains(self.client.get(response["Location"]), MESSAGE)

    def test_annuaire_desactive_entre_temps_page_locale(self):
        self.idle_session(self.agent)
        with override_settings(RESCO_LDAP_URI=""):
            response = self.client.get(reverse("staff:agenda"))
        self.assert_sent_to(response, "accounts:login")

    def test_compte_local_toujours_vers_la_page_locale(self):
        self.idle_session(make_agent())
        self.assert_sent_to(self.client.get(reverse("staff:agenda")), "accounts:login")


class MicrosoftAgentIdleTests(IdleMixin, OidcTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_oidc_agent(self.provider)

    def test_renvoye_vers_la_page_microsoft_avec_le_message(self):
        self.idle_session(self.agent)
        response = self.client.get(reverse("staff:agenda"))
        self.assert_sent_to(response, "accounts:oidc_login")
        page = self.client.get(response["Location"])
        self.assertContains(page, MESSAGE)
        self.assertNotContains(page, 'name="password"')  # jamais de champ de mot de passe pour un compte Microsoft

    def test_rechargement_apres_l_ouverture_d_un_rendez_vous_par_script(self):
        self.idle_session(self.agent)
        fetched = self.client.get(APPOINTMENT, headers={"X-Requested-With": "fetch"})
        self.assert_sent_to(fetched, "accounts:oidc_login", APPOINTMENT)
        # Le script suit la redirection (en-tête conservé), puis recharge la page entière.
        self.client.get(fetched["Location"], headers={"X-Requested-With": "fetch"})
        reloaded = self.client.get(APPOINTMENT)
        self.assertEqual(reloaded["Location"], reverse("accounts:oidc_login") + f"?suite={APPOINTMENT}")
        self.assertContains(self.client.get(reloaded["Location"]), MESSAGE)

    def test_fonction_desactivee_avant_le_rechargement_page_locale(self):
        self.idle_session(self.agent)
        self.client.get(APPOINTMENT, headers={"X-Requested-With": "fetch"})
        with override_settings(RESCO_OIDC_ISSUER=""):
            reloaded = self.client.get(APPOINTMENT)
            self.assertEqual(reloaded["Location"], reverse("accounts:login") + f"?suite={APPOINTMENT}")
            self.assertContains(self.client.get(reloaded["Location"]), MESSAGE)

    def test_duree_maximale_meme_page(self):
        self.client.force_login(self.agent)
        session = self.client.session
        now = int(timeutils.now().timestamp())
        session["mfa_verified"] = True
        session[SESSION_LOGIN_AT] = now - 9 * 3600
        session[SESSION_ACTIVITY] = now
        session.save()
        response = self.client.get(reverse("staff:agenda"))
        self.assert_sent_to(response, "accounts:oidc_login")
        self.assertContains(self.client.get(response["Location"]), "durée maximale")
