"""Fonction absente tant que RESCO_OIDC_ISSUER est vide (docs/cadrage/06-connexion-oidc.md, O3) ; coexistence avec
l'annuaire ; régression des comptes locaux et de l'annuaire quand la fonction est activée."""

from django.contrib.auth.tokens import default_token_generator
from django.core import checks
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from accounts.tests.helpers import PASSWORD, make_agent
from accounts.tests.ldap_helpers import ldap_settings
from accounts.tests.oidc_helpers import OidcTestCase, make_oidc_agent
from accounts.tests.oidc_provider import TENANT_ID
from core.tests.factories import make_user

OIDC_WORDS = ("Microsoft", "OIDC", "Entra", "oidc")


@override_settings(RESCO_OIDC_ISSUER="")
class DisabledTests(TestCase):
    def test_les_pages_n_existent_pas(self):
        uid = urlsafe_base64_encode(force_bytes(1))
        for url in (
            reverse("accounts:oidc_login"),
            reverse("accounts:oidc_callback") + "?code=a&state=b",
            reverse("accounts:oidc_activation", kwargs={"uidb64": uid, "token": "abc-def"}),
        ):
            for method in ("get", "post", "put", "delete"):
                with self.subTest(url=url, method=method):
                    self.assertEqual(getattr(self.client, method)(url).status_code, 404)

    def test_aucun_texte_sur_les_pages_de_connexion(self):
        for name in ("accounts:login", "accounts:password_reset_request"):
            html = self.client.get(reverse(name)).content.decode()
            for word in OIDC_WORDS:
                with self.subTest(page=name, word=word):
                    self.assertNotIn(word, html)

    def test_rien_dans_sante(self):
        data = self.client.get(reverse("health")).json()
        self.assertFalse([key for key in data["checks"] if "oidc" in key])

    def test_aucun_mode_microsoft_a_la_creation_d_un_compte(self):
        from administration.forms_admin import AccountForm

        form = AccountForm()
        self.assertNotIn("auth_mode", form.fields)
        self.assertNotIn("oidc_subject", form.fields)

    def test_aucun_avertissement_django(self):
        from accounts.apps import check_oidc_configuration

        self.assertEqual(check_oidc_configuration(), [])

    def test_bascule_vers_microsoft_impossible(self):
        from accounts import services

        user = make_user()
        with self.assertRaisesMessage(ValueError, services.UNKNOWN_SOURCE):
            services.switch_auth_source(
                user, "oidc", external_id=f"oid:99999999-8888-4777-8666-555555555555@{TENANT_ID}"
            )

    def test_un_compte_reste_relie_peut_repasser_en_local(self):
        from accounts import services
        from core.models import StaffUser

        user = StaffUser.objects.create_user(
            email="reste@example.invalid",
            full_name="Resté relié",
            auth_source="oidc",
            external_id=f"oid:99999999-8888-4777-8666-555555555555@{TENANT_ID}",
        )
        services.switch_auth_source(user, "local")
        user.refresh_from_db()
        self.assertEqual((user.auth_source, user.external_id), ("local", ""))

    def test_aucune_activation_envoyee_pour_un_compte_reste_relie(self):
        from accounts import services
        from core.models import StaffUser

        user = StaffUser.objects.create_user(
            email="reste2@example.invalid",
            full_name="Resté relié",
            auth_source="oidc",
            external_id=f"oid:99999999-8888-4777-8666-555555555556@{TENANT_ID}",
        )
        with self.assertRaisesMessage(ValueError, services.OIDC_DISABLED):
            services.send_invitation(user)
        self.assertFalse(services.reset_mfa(user))
        self.assertFalse(services.activation_possible(user))


class EnabledPagesTests(OidcTestCase):
    def test_lien_sur_la_page_locale(self):
        html = self.client.get(reverse("accounts:login")).content.decode()
        self.assertIn(reverse("accounts:oidc_login"), html)
        self.assertIn("Connexion avec le compte Microsoft", html)

    def test_suite_transmise_par_le_lien(self):
        html = self.client.get(reverse("accounts:login") + "?suite=/gestion/reservations").content.decode()
        self.assertIn(reverse("accounts:oidc_login") + "?suite=/gestion/reservations", html)

    def test_aide_sur_mot_de_passe_oublie(self):
        self.assertContains(self.client.get(reverse("accounts:password_reset_request")), "compte Microsoft")

    def test_sante_compte_les_incidents_sans_changer_l_etat(self):
        from core import security

        security.log_event("oidc_unavailable", None, cause="network")
        data = self.client.get(reverse("health")).json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["checks"]["oidc_incidents_15min"], 1)
        self.assertNotIn("oidc_secret_days_left", data["checks"])

    def test_sante_jours_avant_expiration_du_secret(self):
        import datetime as dt

        with override_settings(RESCO_OIDC_SECRET_EXPIRES=(dt.date.today() + dt.timedelta(days=12)).isoformat()):
            data = self.client.get(reverse("health")).json()
        self.assertIn(data["checks"]["oidc_secret_days_left"], (11, 12, 13))

    def test_avertissement_django_si_configuration_fautive(self):
        from accounts.apps import check_oidc_configuration

        self.assertEqual(check_oidc_configuration(), [])
        with override_settings(RESCO_OIDC_CLIENT_SECRET="", RESCO_OIDC_TRUST_MFA="oui"):
            warnings = check_oidc_configuration()
        self.assertEqual(len(warnings), 2)
        self.assertTrue(all(isinstance(w, checks.Warning) and w.id == "resco.W104" for w in warnings))
        # Jamais une erreur : migrate et le démarrage ne sont pas bloqués.
        self.assertFalse([w for w in warnings if w.level >= checks.ERROR])

    def test_lien_d_activation_invalide_mene_a_la_page_microsoft(self):
        agent = make_oidc_agent(self.provider)
        uid = urlsafe_base64_encode(force_bytes(agent.pk))
        response = self.client.get(reverse("accounts:oidc_activation", kwargs={"uidb64": uid, "token": "x-y"}))
        self.assertContains(response, reverse("accounts:oidc_login"))
        self.assertNotContains(response, reverse("accounts:password_reset_request"))


class LocalAccountsUnchangedTests(OidcTestCase):
    """Fonction activée : un compte local se connecte exactement comme avant, sans aucun échange avec Microsoft."""

    def test_connexion_locale(self):
        from accounts.tests.helpers import clock_at, code_for

        agent = make_agent()
        response = self.client.post(reverse("accounts:login"), {"email": agent.email, "password": PASSWORD})
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)
        with clock_at():
            response = self.client.post(reverse("accounts:mfa_verify"), {"code": code_for(agent)})
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assertEqual(self.provider.requests, [])

    def test_invitation_locale(self):
        from accounts.tests.helpers import make_invited_user

        user = make_invited_user()
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        url = reverse("accounts:invitation", kwargs={"uidb64": uid, "token": default_token_generator.make_token(user)})
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_compte_microsoft_sur_la_page_commune_annuaire_active(self):
        agent = make_oidc_agent(self.provider)
        with ldap_settings():
            response = self.client.post(reverse("accounts:login"), {"email": agent.email, "password": "x"})
        self.assertContains(response, "Identifiants incorrects")


class CoexistenceTests(OidcTestCase):
    def test_lien_microsoft_avec_l_annuaire_active(self):
        """Annuaire activé : ses comptes se connectent sur la page commune ; seul le lien Microsoft s'y ajoute."""
        with ldap_settings():
            html = self.client.get(reverse("accounts:login")).content.decode()
        self.assertIn(reverse("accounts:oidc_login"), html)
        self.assertNotIn("/gestion/connexion-annuaire", html)

    def test_un_compte_de_l_annuaire_ne_peut_pas_entrer_par_microsoft(self):
        from accounts.tests.ldap_helpers import make_ldap_agent

        with ldap_settings():
            make_ldap_agent(external_id=f"objectGUID:{self.provider.oid}")
        response = self.full_login()
        self.assertContains(response, "relié à aucun compte actif")
