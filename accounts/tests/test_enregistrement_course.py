"""Course dans la requête qui FERME l'étape intermédiaire : l'enregistrement du téléphone (relecture C×D).

mfa_setup revérifie l'étape (accounts.views._pre_mfa_user, pre_mfa_proof_holds), puis enregistre le secret
(accounts.authentication.enroll). Si un administrateur relie le compte à une autre entrée de l'annuaire ou à un autre
compte Microsoft (double authentification réinitialisée) ENTRE ces deux instants, l'écriture ne vérifiait que
« pas encore de téléphone » : le secret de la personne qui avait prouvé l'ancienne identité était enregistré sur le
compte relié ailleurs, avec ses 10 codes de secours, et le titulaire de la nouvelle identité trouvait un lien mort.
Désormais l'écriture n'a lieu que si le compte est encore tel qu'il a été revérifié ; sinon l'étape est fermée.

Le geste de l'administrateur est joué juste avant enroll (comme racing_start dans test_etape_intermediaire_course.py).
"""

from unittest import mock

from django.contrib.auth.tokens import default_token_generator
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.html import escape
from django.utils.http import urlsafe_base64_encode

from accounts import authentication, recovery, services, totp, views
from accounts.authentication import SESSION_SECRET
from accounts.tests.helpers import clock_at, code_for
from accounts.tests.ldap_helpers import new_external_id
from accounts.tests.oidc_helpers import OidcTestCase, make_oidc_agent
from accounts.tests.oidc_provider import TENANT_ID
from accounts.tests.test_ldap_activation import ActivationTestCase
from core.models import StaffUser

OTHER_OID = f"oid:12345678-1234-4234-8234-123456789012@{TENANT_ID}"


def racing_enroll(action):
    """Remplace enroll dans accounts.views : `action()` (geste de l'administrateur) a lieu juste avant."""
    real = authentication.enroll

    def racing(user, secret, code):
        action()
        return real(user, secret, code)

    return mock.patch.object(views, "enroll", racing)


class DirectoryEnrollRaceTests(ActivationTestCase):
    def open_setup(self):
        self.assertRedirects(self.activate(), reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("accounts:mfa_setup")).status_code, 200)
        return self.client.session[SESSION_SECRET]

    def test_relie_a_une_autre_entree_pendant_l_envoi_du_code(self):
        secret = self.open_setup()
        other = new_external_id()
        with racing_enroll(lambda: services.switch_auth_source(self.agent, "ldap", external_id=other, reset_mfa=True)):
            response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret)})
        self.assertRedirects(response, reverse("accounts:ldap_login"), fetch_redirect_response=False)
        fresh = self.fresh()
        self.assertEqual(fresh.external_id, other)
        self.assertFalse(fresh.has_mfa)  # personne n'a enregistré son téléphone sur le compte relié ailleurs
        self.assertFalse(recovery.has_codes(fresh))
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertContains(self.client.get(reverse("accounts:ldap_login")), "Votre activation a expiré")

    def test_repasse_en_local_pendant_l_envoi_du_code(self):
        secret = self.open_setup()
        with racing_enroll(lambda: services.switch_auth_source(self.agent, "local")):
            response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret)})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(self.fresh().has_mfa)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_sans_geste_l_activation_aboutit(self):
        secret = self.open_setup()
        with racing_enroll(lambda: None):
            response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret)})
        self.assertRedirects(response, reverse("accounts:recovery_codes"), fetch_redirect_response=False)
        self.assertTrue(self.fresh().has_mfa)
        self.assertTrue(recovery.has_codes(self.fresh()))

    def test_code_faux_sans_geste_message_habituel(self):
        self.open_setup()
        response = self.client.post(reverse("accounts:mfa_setup"), {"code": "000000"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, escape(views.BAD_SETUP_CODE_MESSAGE))

    def test_enroll_refuse_un_compte_change_depuis_la_lecture(self):
        stale = StaffUser.objects.get(pk=self.agent.pk)
        services.switch_auth_source(self.agent, "ldap", external_id=new_external_id(), reset_mfa=True)
        secret = totp.generate_secret()
        self.assertFalse(authentication.enroll(stale, secret, code_for(secret)))
        self.assertFalse(self.fresh().has_mfa)


class MicrosoftEnrollRaceTests(OidcTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_oidc_agent(self.provider, with_mfa=False)
        uid = urlsafe_base64_encode(force_bytes(self.agent.pk))
        self.link = reverse(
            "accounts:oidc_activation", kwargs={"uidb64": uid, "token": default_token_generator.make_token(self.agent)}
        )

    def open_setup(self):
        response = self.come_back(self.client.post(self.link))
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("accounts:mfa_setup")).status_code, 200)
        return self.client.session[SESSION_SECRET]

    def test_relie_a_un_autre_compte_microsoft_pendant_l_envoi_du_code(self):
        secret = self.open_setup()
        with (
            racing_enroll(lambda: services.switch_auth_source(self.agent, "oidc", external_id=OTHER_OID)),
            clock_at(),
        ):
            response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret)})
        self.assertRedirects(response, reverse("accounts:oidc_login"), fetch_redirect_response=False)
        fresh = StaffUser.objects.get(pk=self.agent.pk)
        self.assertEqual(fresh.external_id, OTHER_OID)
        self.assertFalse(fresh.has_mfa)
        self.assertFalse(recovery.has_codes(fresh))
        self.assert_not_logged_in()
        page = self.client.get(reverse("accounts:oidc_login"))
        self.assertContains(page, escape(views.OIDC_ACTIVATION_EXPIRED_MESSAGE))

    def test_sans_geste_l_activation_aboutit(self):
        secret = self.open_setup()
        with racing_enroll(lambda: None), clock_at():
            response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret)})
        self.assertRedirects(response, reverse("accounts:recovery_codes"), fetch_redirect_response=False)
        self.assert_logged_in(self.agent)
