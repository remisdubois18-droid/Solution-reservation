"""Courses et rejeux autour de la connexion par le compte Microsoft (relecture des régressions et de la concurrence).

Un administrateur peut basculer un compte pendant qu'un agent revient de Microsoft : l'étape intermédiaire ouverte
par ce retour ne doit plus rien valoir (accounts.authentication.pre_mfa_proof_holds)."""

import time
from unittest import mock

from django.contrib.auth.tokens import default_token_generator
from django.db import IntegrityError
from django.test import override_settings
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from accounts import services, views_oidc
from accounts.tests.helpers import clock_at, code_for
from accounts.tests.oidc_helpers import OidcTestCase, events, make_oidc_agent, query_of
from accounts.tests.oidc_provider import TENANT_ID
from core.models import StaffUser
from core.tests.factories import with_profile

OTHER_ID = f"oid:12345678-1234-4234-8234-123456789012@{TENANT_ID}"


class SwitchDuringReturnTests(OidcTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_oidc_agent(self.provider)

    def come_back_while(self, action):
        """Retour de Microsoft pendant lequel `action()` (geste d'un administrateur) a lieu, juste avant l'ouverture
        de l'étape intermédiaire : la session de cette étape n'est pas encore en base, end_sessions ne la voit pas."""
        real = views_oidc.start_pre_mfa

        def racing(request, user, next_url=None):
            action()
            real(request, user, next_url)

        start = self.start_login()
        with mock.patch.object(views_oidc, "start_pre_mfa", racing):
            return self.come_back(start)

    def assert_step_dead(self):
        for name in ("accounts:mfa_verify", "accounts:mfa_setup"):
            response = self.client.get(reverse(name))
            with self.subTest(page=name):
                self.assertEqual(response.status_code, 302)
                self.assertNotIn(response["Location"], (reverse("accounts:mfa_setup"),))
        with clock_at():
            self.client.post(reverse("accounts:mfa_verify"), {"code": code_for(self.agent)})
        self.assert_not_logged_in()

    def test_relie_a_un_autre_compte_microsoft(self):
        self.come_back_while(lambda: services.switch_auth_source(self.agent, "oidc", external_id=OTHER_ID))
        self.assert_step_dead()

    def test_repasse_en_local(self):
        self.come_back_while(lambda: services.switch_auth_source(self.agent, "local"))
        self.assert_step_dead()

    def test_double_authentification_reinitialisee(self):
        self.come_back_while(lambda: services.reset_mfa(self.agent))
        self.assertRedirects(
            self.client.get(reverse("accounts:mfa_setup")),
            reverse("accounts:oidc_login"),
            fetch_redirect_response=False,
        )
        self.assert_not_logged_in()

    @override_settings(RESCO_OIDC_TRUST_MFA="amr")
    def test_avec_la_dispense(self):
        self.provider.claims_override = {"amr": ["mfa"], "auth_time": int(time.time())}
        response = self.come_back_while(lambda: services.switch_auth_source(self.agent, "oidc", external_id=OTHER_ID))
        self.assertEqual(response.status_code, 200)
        self.assert_not_logged_in()

    def test_sans_geste_l_etape_reste_valable(self):
        self.come_back_while(lambda: None)
        with clock_at():
            response = self.client.post(reverse("accounts:mfa_verify"), {"code": code_for(self.agent)})
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)

    def test_une_etape_microsoft_sans_trace_est_refusee(self):
        # Étape intermédiaire d'un compte Microsoft qui ne vient pas du retour de Microsoft (session forgée, ancien code).
        session = self.client.session
        session["pre_mfa_user_id"] = self.agent.pk
        session["pre_mfa_at"] = int(time.time())
        session.save()
        self.assertEqual(self.client.get(reverse("accounts:mfa_verify")).status_code, 302)
        self.assert_not_logged_in()


class ReplayAndLinkTests(OidcTestCase):
    def test_state_a_usage_unique_meme_sur_un_refus(self):
        start = self.start_login()
        state = query_of(start["Location"])["state"]
        url = reverse("accounts:oidc_callback")
        self.client.get(url, {"error": "access_denied", "state": state})
        self.client.get(url, {"error": "access_denied", "state": state})
        reasons = [event.detail["reason"] for event in events("login_failed")]
        self.assertEqual(reasons, ["oidc_provider_error", "oidc_no_flow"])

    def test_lien_d_activation_d_un_compte_deja_active(self):
        agent = make_oidc_agent(self.provider)
        uid = urlsafe_base64_encode(force_bytes(agent.pk))
        url = reverse(
            "accounts:oidc_activation", kwargs={"uidb64": uid, "token": default_token_generator.make_token(agent)}
        )
        self.assertContains(self.client.get(url), "plus valable")
        self.assertContains(self.client.post(url), "plus valable")
        self.assertNotIn("oidc_flows", self.client.session)


class AdminRaceTests(OidcTestCase):
    def setUp(self):
        super().setUp()
        from administration.tests.admin_helpers import login
        from core.tests.factories import make_user

        self.admin = make_user(role="admin", contacts="all")
        login(self.client, self.admin)
        self.agent = make_user()

    def test_meme_identifiant_relie_au_meme_instant(self):
        with mock.patch.object(services, "switch_auth_source", side_effect=IntegrityError("staffuser_external_id")):
            response = self.client.post(
                reverse("administration:user_oidc_link", kwargs={"pk": self.agent.pk}),
                {"subject": "99999999-8888-4777-8666-555555555555"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertIn(services.OIDC_ID_ALREADY_LINKED, response.context["form"].errors["subject"])

    def test_creation_simultanee_avec_le_meme_identifiant(self):
        make_oidc_agent(self.provider)  # relié pendant que le formulaire était vérifié
        data = {
            "email": "nouveau@example.invalid",
            "full_name": "Nouveau",
            "role": "reader",
            "contacts_scope": "none",
            "all_teachers": "on",
            "auth_mode": "oidc",
            "oidc_subject": self.provider.oid,
        }
        with (
            mock.patch("administration.forms_admin.find_oidc_id", return_value=self.provider.external_id()),
            mock.patch.object(services, "switch_auth_source", side_effect=IntegrityError("staffuser_external_id")),
        ):
            response = self.client.post(reverse("administration:user_create"), with_profile(data))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"].errors["oidc_subject"], [services.OIDC_ID_ALREADY_LINKED])
        self.assertFalse(StaffUser.objects.filter(email="nouveau@example.invalid").exists())

    def test_meme_identifiant_rien_n_est_touche(self):
        services.switch_auth_source(self.agent, "oidc", external_id=self.provider.external_id())
        self.agent.refresh_from_db()
        before = StaffUser.objects.filter(pk=self.agent.pk).values().get()
        response = self.client.post(
            reverse("administration:user_oidc_link", kwargs={"pk": self.agent.pk}), {"subject": self.provider.oid}
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(StaffUser.objects.filter(pk=self.agent.pk).values().get(), before)
        self.assertFalse(events("admin_oidc_relinked"))

    def test_la_page_de_l_annuaire_ne_repasse_pas_un_compte_microsoft(self):
        services.switch_auth_source(self.agent, "oidc", external_id=self.provider.external_id())
        url = reverse("administration:user_ldap_unlink", kwargs={"pk": self.agent.pk})
        self.assertContains(self.client.get(url), "pas relié à l&#x27;annuaire")
        self.client.post(url)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.auth_source, "oidc")


class MessagesTests(OidcTestCase):
    def test_changement_de_mot_de_passe_d_un_compte_microsoft(self):
        from accounts.tests.helpers import messages_of

        agent = make_oidc_agent(self.provider)
        self.full_login()
        with clock_at():
            self.client.post(reverse("accounts:mfa_verify"), {"code": code_for(agent)})
        response = self.client.get(reverse("accounts:password_change"))
        self.assertIn("compte Microsoft", " ".join(messages_of(response)))

    def test_resetmfa_en_ligne_de_commande(self):
        import io

        from django.core.management import call_command

        agent = make_oidc_agent(self.provider)
        out = io.StringIO()
        call_command("resetmfa", email=agent.email, stdout=out)
        self.assertIn("Compte Microsoft", out.getvalue())

    @override_settings(RESCO_OIDC_ISSUER="")
    def test_pas_de_microsoft_dans_les_messages_si_desactive(self):
        self.assertNotIn("Microsoft", services.last_local_admin_message())
