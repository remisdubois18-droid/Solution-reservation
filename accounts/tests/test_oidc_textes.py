"""Textes de la connexion par le compte Microsoft : typographie française et parcours d'activation après un refus."""

import re

from django.contrib.auth.tokens import default_token_generator
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.html import escape
from django.utils.http import urlsafe_base64_encode

from accounts import services, views_oidc
from accounts.tests.oidc_helpers import OidcTestCase, make_oidc_agent
from administration import forms_admin
from core.models import OutboundEmail

NBSP = " "


def assert_french(test, text):
    """Espace insécable avant « : ; ? ! » et à l'intérieur des guillemets « »."""
    test.assertNotRegex(text, r"[A-Za-zÀ-ÿ0-9)»] [:;?!]")
    test.assertNotRegex(text, "«(?! )")
    test.assertNotRegex(text, "(?<! )»")


class TypographyTests(OidcTestCase):
    def test_messages(self):
        names = [name for name in dir(views_oidc) if name.startswith("OIDC_") and name.endswith("_MESSAGE")]
        self.assertGreaterEqual(len(names), 8)
        for name in names:
            with self.subTest(name):
                assert_french(self, getattr(views_oidc, name))
        for text in (
            services.last_local_admin_message(),
            services.OIDC_DISABLED,
            services.OIDC_ID_ALREADY_LINKED,
            services.BAD_OIDC_ID,
            forms_admin.OIDC_ID_INVALID,
            forms_admin.OIDC_ID_HELP,
        ):
            assert_french(self, text)

    def test_e_mail_d_activation(self):
        agent = make_oidc_agent(self.provider, with_mfa=False)
        services.send_invitation(agent)
        mail = OutboundEmail.objects.get(kind="staff_oidc_welcome")
        # Le pied de page commun des e-mails (emails/_footer.txt, partagé avec les familles) n'est pas propre à cet
        # e-mail : seul le texte qui le précède est contrôlé ici.
        own = mail.body_text.split("cette application ne le modifie pas.")[0]
        body = re.sub(r"https?://\S+", "", own)
        assert_french(self, mail.subject)
        assert_french(self, body)
        self.assertIn("/gestion/connexion-oidc/activation/", mail.body_text)

    def test_e_mail_sans_lien_si_deja_active(self):
        agent = make_oidc_agent(self.provider)
        services.send_invitation(agent)
        mail = OutboundEmail.objects.get(kind="staff_oidc_welcome")
        self.assertNotIn("/activation/", mail.body_text)
        self.assertIn("/gestion/connexion-oidc", mail.body_text)

    def test_pages_d_administration(self):
        from administration.tests.admin_helpers import login
        from core.tests.factories import make_user

        admin = make_user(role="admin", contacts="all")
        login(self.client, admin)
        target = make_user()
        for name in ("user_oidc_link", "user_oidc_unlink"):
            html = self.client.get(reverse(f"administration:{name}", kwargs={"pk": target.pk})).content.decode()
            main = html.split('id="main-content"', 1)[1]
            text = re.sub(r"<[^>]+>", " ", main).replace("&nbsp;", NBSP)
            text = re.sub(r"https?://\S+", "", text)
            with self.subTest(page=name):
                self.assertNotRegex(text, r"[A-Za-zÀ-ÿ0-9)»] [;?!]")
                self.assertNotRegex(text, r"[A-Za-zÀ-ÿ0-9)] :(?!//)")


class ActivationRefusalPageTests(OidcTestCase):
    """Un refus pendant l'activation réaffiche la page d'ACTIVATION (pas celle de connexion, où le compte, pas encore
    activé, serait refusé : impasse)."""

    def setUp(self):
        super().setUp()
        self.agent = make_oidc_agent(self.provider, with_mfa=False)
        uid = urlsafe_base64_encode(force_bytes(self.agent.pk))
        self.url = reverse(
            "accounts:oidc_activation", kwargs={"uidb64": uid, "token": default_token_generator.make_token(self.agent)}
        )

    def test_autre_compte_microsoft(self):
        start = self.client.post(self.url)
        self.provider.oid = "12345678-1234-4234-8234-123456789012"
        response = self.come_back(start)
        self.assertContains(response, escape(views_oidc.OIDC_MISMATCH_MESSAGE))
        self.assertContains(response, "Continuer avec Microsoft")
        self.assertContains(response, f'action="{self.url}"')
        # Recommencer depuis cette page relance bien une activation.
        self.provider.oid = "99999999-8888-4777-8666-555555555555"
        again = self.client.post(self.url)
        self.assertEqual(again.status_code, 302)
        self.assertRedirects(self.come_back(again), reverse("accounts:mfa_setup"), fetch_redirect_response=False)

    def test_jeton_invalide_pendant_l_activation(self):
        start = self.client.post(self.url)
        self.provider.signing_key = "pirate"
        response = self.come_back(start)
        self.assertContains(response, escape(views_oidc.OIDC_FAILED_MESSAGE))
        self.assertContains(response, f'action="{self.url}"')

    def test_fournisseur_en_panne_au_depart(self):
        self.provider.status_override = {"openid-configuration": 500}
        response = self.client.post(self.url)
        self.assertContains(response, escape(views_oidc.OIDC_UNAVAILABLE_MESSAGE))
        self.assertContains(response, "Continuer avec Microsoft")

    def test_la_page_d_activation_autorise_le_fournisseur(self):
        response = self.client.get(self.url)
        self.assertIn(
            f"form-action 'self' https://login.microsoftonline.com:{self.provider.port}",
            response["Content-Security-Policy"],
        )
