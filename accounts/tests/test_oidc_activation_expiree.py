"""Activation d'un compte Microsoft expirée (plus de 20 minutes pour scanner le code QR) : le bon conseil (relecture C×D).

Avant : le message disait « reconnectez-vous avec votre compte Microsoft » ; l'agent suivait le conseil et la page de
connexion le refusait (« Votre accès n'est pas encore activé »), alors que le lien reçu par e-mail était toujours
valable. Désormais, pour un compte pas encore activé, le message dit de rouvrir le lien (comme pour l'annuaire) ; pour
un compte activé (connexion ordinaire), il ne change pas.
"""

from django.contrib.auth.tokens import default_token_generator
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.html import escape
from django.utils.http import urlsafe_base64_encode

from accounts.authentication import ENROLLMENT_SECONDS, SESSION_STARTED
from accounts.tests.oidc_helpers import OidcTestCase, make_oidc_agent
from accounts.tests.oidc_provider import TENANT_ID
from accounts.views import OIDC_ACTIVATION_EXPIRED_MESSAGE, OIDC_PRE_MFA_EXPIRED_MESSAGE
from core.models import StaffUser


class ExpiredStepMessageTests(OidcTestCase):
    def age_step(self, seconds=10 * 60):
        session = self.client.session
        session[SESSION_STARTED] -= seconds
        session.save()

    def activate(self, agent):
        uid = urlsafe_base64_encode(force_bytes(agent.pk))
        link = reverse(
            "accounts:oidc_activation", kwargs={"uidb64": uid, "token": default_token_generator.make_token(agent)}
        )
        response = self.come_back(self.client.post(link))
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("accounts:mfa_setup")).status_code, 200)
        return link

    def test_activation_expiree_conseille_de_rouvrir_le_lien(self):
        agent = make_oidc_agent(self.provider, with_mfa=False)
        link = self.activate(agent)
        self.age_step(ENROLLMENT_SECONDS + 60)  # délai de l'activation d'un téléphone (20 minutes) dépassé
        response = self.client.get(reverse("accounts:mfa_setup"))
        self.assertRedirects(response, reverse("accounts:oidc_login"), fetch_redirect_response=False)
        page = self.client.get(reverse("accounts:oidc_login"))
        self.assertContains(page, escape(OIDC_ACTIVATION_EXPIRED_MESSAGE))
        self.assertNotContains(page, escape(OIDC_PRE_MFA_EXPIRED_MESSAGE))
        # Le conseil est le bon : le lien rouvre l'activation.
        self.assertContains(self.client.get(link), "Continuer avec Microsoft")

    def test_connexion_ordinaire_expiree_message_inchange(self):
        agent = make_oidc_agent(self.provider)
        self.assertRedirects(self.full_login(), reverse("accounts:mfa_verify"), fetch_redirect_response=False)
        self.age_step()
        response = self.client.get(reverse("accounts:mfa_verify"))
        self.assertRedirects(response, reverse("accounts:oidc_login"), fetch_redirect_response=False)
        page = self.client.get(reverse("accounts:oidc_login"))
        self.assertContains(page, escape(OIDC_PRE_MFA_EXPIRED_MESSAGE))
        self.assertNotContains(page, escape(OIDC_ACTIVATION_EXPIRED_MESSAGE))
        self.assertTrue(agent.has_mfa)

    def test_etape_d_activation_qui_ne_vaut_plus_rien_meme_conseil(self):
        agent = make_oidc_agent(self.provider, with_mfa=False)
        self.activate(agent)
        # Identifiant épinglé changé sans fermer la session (la course que revérifie pre_mfa_proof_holds).
        StaffUser.objects.filter(pk=agent.pk).update(external_id=f"oid:12345678-1234-4234-8234-123456789012@{TENANT_ID}")
        response = self.client.get(reverse("accounts:mfa_setup"))
        self.assertRedirects(response, reverse("accounts:oidc_login"), fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse("accounts:oidc_login")), escape(OIDC_ACTIVATION_EXPIRED_MESSAGE))
