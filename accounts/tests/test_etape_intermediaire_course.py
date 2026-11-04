"""Course entre la première étape d'une connexion et un geste de l'administrateur (comptes de l'annuaire et locaux).

La relecture de la connexion par le compte Microsoft avait trouvé cette course (accounts/tests/test_oidc_concurrence.py) :
un administrateur bascule un compte, le relie à une autre entrée ou réinitialise sa double authentification PENDANT la
requête qui ouvre l'étape intermédiaire. end_sessions ne voit pas encore cette session (elle n'est écrite en base qu'à
la fin de la requête) : sans revérification, l'ancienne preuve donnait accès au compte changé. La même course existait
pour la page d'activation de l'annuaire (enregistrer son propre téléphone sur un compte relié entre-temps à une autre
entrée), pour la page de connexion locale et pour l'invitation. La revérification est faite à chaque page de la double
authentification (accounts.authentication.pre_mfa_proof_holds, appelée par accounts.views._pre_mfa_user), y compris la
page des codes de secours (accounts.views_security.mfa_recovery).

Le geste de l'administrateur est joué juste avant start_pre_mfa, comme dans test_oidc_concurrence.py.
"""

import time
from unittest import mock

from django.urls import reverse

from accounts import recovery, services, views
from accounts.authentication import SESSION_SECRET
from accounts.tests.helpers import PASSWORD, clock_at, code_for, last_email_link, make_agent, make_invited_user
from accounts.tests.ldap_helpers import new_external_id
from accounts.tests.oidc_helpers import OidcTestCase
from accounts.tests.test_ldap_activation import ActivationTestCase
from core.models import StaffUser

RECOVERY_URL = reverse("accounts:mfa_recovery")


def racing_start(action):
    """Remplace start_pre_mfa dans accounts.views : `action()` (geste de l'administrateur) a lieu juste avant."""
    real = views.start_pre_mfa

    def racing(request, user, next_url=None):
        action()
        real(request, user, next_url)

    return mock.patch.object(views, "start_pre_mfa", racing)


class StepAssertions:
    def assert_step_dead(self, user, back_to, first_page="accounts:mfa_setup"):
        """La première page de la double authentification renvoie vers `back_to` (page où l'étape avait commencé) ;
        ensuite aucune page ne s'ouvre, et ni code ni enregistrement de téléphone ne connecte."""
        self.assertRedirects(self.client.get(reverse(first_page)), back_to, fetch_redirect_response=False)
        for name in ("accounts:mfa_verify", "accounts:mfa_setup", "accounts:mfa_recovery"):
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 302)
                self.assertNotIn(
                    response["Location"], [reverse("accounts:mfa_setup"), reverse("accounts:mfa_verify"), RECOVERY_URL]
                )
        user.refresh_from_db()
        with clock_at():
            if user.has_mfa:
                self.client.post(reverse("accounts:mfa_verify"), {"code": code_for(user)})
            self.client.post(reverse("accounts:mfa_setup"), {"code": "123456"})
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertNotEqual(self.client.session.get("mfa_verified"), True)


class LdapActivationRaceTests(StepAssertions, ActivationTestCase):
    """Page d'activation de l'annuaire (lien e-mail + mot de passe de session), puis mfa_setup."""

    def activate_while(self, action):
        with racing_start(action):
            response = self.activate()
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        return response

    def test_relie_a_une_autre_entree_pendant_l_activation(self):
        self.activate_while(
            lambda: services.switch_auth_source(self.agent, "ldap", external_id=new_external_id(), reset_mfa=True)
        )
        self.assert_step_dead(self.agent, reverse("accounts:ldap_login"))
        self.assertFalse(self.fresh().has_mfa)  # personne n'a enregistré son téléphone sur le compte relié ailleurs
        response = self.client.get(reverse("accounts:ldap_login"))
        self.assertContains(response, "Votre activation a expiré")

    def test_repasse_en_local_pendant_l_activation(self):
        self.activate_while(lambda: services.switch_auth_source(self.agent, "local"))
        self.assert_step_dead(self.agent, reverse("accounts:ldap_login"))
        self.assertFalse(self.fresh().has_mfa)

    def test_sans_geste_l_activation_aboutit(self):
        self.activate_while(lambda: None)
        page = self.client.get(reverse("accounts:mfa_setup"))
        self.assertEqual(page.status_code, 200)
        secret = self.client.session[SESSION_SECRET]
        response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret)})
        self.assertRedirects(response, reverse("accounts:recovery_codes"), fetch_redirect_response=False)
        self.assertTrue(self.fresh().has_mfa)

    def test_etape_sans_trace_refusee_pour_un_compte_de_l_annuaire(self):
        # Session forgée (ou ouverte avant la mise à jour) : pas de trace de la première étape.
        session = self.client.session
        session["pre_mfa_user_id"] = self.agent.pk
        session["pre_mfa_at"] = int(time.time())
        session.save()
        self.assertRedirects(
            self.client.get(reverse("accounts:mfa_setup")), reverse("accounts:ldap_login"), fetch_redirect_response=False
        )


class LocalLoginRaceTests(StepAssertions, ActivationTestCase):
    """Page de connexion locale (mot de passe), puis mfa_verify, mfa_recovery ou mfa_setup. Annuaire activé."""

    def setUp(self):
        super().setUp()
        self.local = make_agent()
        self.codes = recovery.generate(self.local)

    def login_while(self, action, user=None):
        user = user or self.local
        with racing_start(action):
            response = self.client.post(reverse("accounts:login"), {"email": user.email, "password": PASSWORD})
        self.assertEqual(response.status_code, 302)
        return response

    def test_relie_a_l_annuaire_double_authentification_conservee(self):
        # Sans la revérification : le mot de passe local (désormais inutilisable) et le code suffisaient encore.
        self.login_while(lambda: services.switch_auth_source(self.local, "ldap", external_id=new_external_id()))
        self.assert_step_dead(self.local, reverse("accounts:login"), first_page="accounts:mfa_verify")
        self.assertIn("expiré", self.client.get(reverse("accounts:login")).content.decode())

    def test_relie_a_l_annuaire_double_authentification_reinitialisee(self):
        # Sans la revérification : l'ancien titulaire du mot de passe local enregistrait son téléphone (mfa_setup).
        self.login_while(
            lambda: services.switch_auth_source(self.local, "ldap", external_id=new_external_id(), reset_mfa=True)
        )
        self.assert_step_dead(self.local, reverse("accounts:login"))
        self.assertFalse(StaffUser.objects.get(pk=self.local.pk).has_mfa)

    def test_code_de_secours_apres_la_bascule(self):
        # La page des codes de secours (chantier « sécurité des comptes ») revérifie l'étape comme celle du code TOTP.
        self.login_while(lambda: services.switch_auth_source(self.local, "ldap", external_id=new_external_id()))
        response = self.client.post(RECOVERY_URL, {"recovery_code": self.codes[1]})
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(recovery.remaining(self.local), 10)  # aucun code de secours consommé

    def test_sans_geste_la_connexion_aboutit(self):
        self.login_while(lambda: None)
        with clock_at():
            response = self.client.post(reverse("accounts:mfa_verify"), {"code": code_for(self.local)})
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)

    def test_code_de_secours_sans_geste(self):
        self.login_while(lambda: None)
        response = self.client.post(RECOVERY_URL, {"recovery_code": self.codes[2]})
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)

    def test_compte_local_sans_double_authentification_garde_son_etape(self):
        # Un compte local sans double authentification garde son étape : la page lui envoie le lien d'activation
        # (le mot de passe seul ne suffit plus pour enregistrer un téléphone : constat d'audit).
        user = make_agent(with_mfa=False)
        self.login_while(lambda: None, user=user)
        page = self.client.get(reverse("accounts:mfa_setup"))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "M'envoyer le lien d'activation")

    def test_double_authentification_reinitialisee_compte_local(self):
        # Réinitialisée pendant la connexion : pas de code QR après le seul mot de passe, mais le lien par e-mail.
        self.login_while(lambda: services.reset_mfa(self.local))
        page = self.client.get(reverse("accounts:mfa_setup"))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "qr-code")


class InvitationRaceTests(StepAssertions, ActivationTestCase):
    """Invitation (compte local : lien, mot de passe choisi), puis mfa_setup. Annuaire activé."""

    def test_relie_a_l_annuaire_pendant_l_invitation(self):
        invited = make_invited_user()
        services.send_invitation(invited)
        link = last_email_link(invited.email)
        new_password = "Un-mot-de-passe-solide-42"  # noqa: S105 — mot de passe de test
        with racing_start(lambda: services.switch_auth_source(invited, "ldap", external_id=new_external_id())):
            response = self.client.post(link, {"new_password1": new_password, "new_password2": new_password})
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        self.assert_step_dead(invited, reverse("accounts:login"))
        self.assertFalse(StaffUser.objects.get(pk=invited.pk).has_mfa)


class LocalToMicrosoftRaceTests(StepAssertions, OidcTestCase):
    """Compte local relié à un compte Microsoft pendant sa connexion locale (règle déjà posée par le chantier OIDC)."""

    def test_relie_a_un_compte_microsoft_pendant_la_connexion_locale(self):
        local = make_agent()
        with racing_start(lambda: services.switch_auth_source(local, "oidc", external_id=self.provider.external_id())):
            self.client.post(reverse("accounts:login"), {"email": local.email, "password": PASSWORD})
        self.assert_step_dead(local, reverse("accounts:login"))
        self.assertFalse(StaffUser.objects.get(pk=local.pk).has_mfa)
