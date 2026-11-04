"""Connexion par le compte Microsoft (chantier OIDC) et sécurité des comptes des agents (codes de secours, appareil
reconnu, déconnexion après inactivité, secret TOTP chiffré) : les deux chantiers réunis.

- RecoveryAfterMicrosoftTests : un code de secours remplace le code de l'application au retour de Microsoft, sur la
  même page que pour un compte local (accounts.views_security.mfa_recovery), en passant par la même revérification de
  l'étape intermédiaire (accounts.views._pre_mfa_user) ; échecs comptés et verrouillage comme pour le code TOTP ;
- DeviceAfterMicrosoftTests : verrouillage et échecs de code après Microsoft par accounts/devices.py ;
- CompleteLoginAfterMicrosoftTests : la connexion finale passe par complete_login (horodatages de l'inactivité, cookie
  « appareil reconnu »), avec le code comme avec la dispense RESCO_OIDC_TRUST_MFA ;
- EncryptedSecretTests : le secret d'un compte Microsoft est chiffré en base (core/totp_key.py) et sert normalement.
"""

import datetime as dt
import time
from unittest import mock

from django.contrib.auth.tokens import default_token_generator
from django.test import Client, override_settings
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from accounts import devices, recovery, services, views_oidc
from accounts.authentication import FAILURES_PER_LEVEL
from accounts.forms import TOO_MANY_ATTEMPTS_MESSAGE
from accounts.tests.helpers import FIXED_TIME, clock_at, code_for, messages_of
from accounts.tests.oidc_helpers import OidcTestCase, events, make_oidc_agent
from accounts.tests.oidc_provider import TENANT_ID
from accounts.tests.test_totp_key import raw_secret
from core import timeutils
from core.middleware import SESSION_ACTIVITY, SESSION_EXPIRED, SESSION_LOGIN_AT
from core.models import OutboundEmail, StaffUser

RECOVERY_URL = reverse("accounts:mfa_recovery")
OTHER_ID = f"oid:12345678-1234-4234-8234-123456789012@{TENANT_ID}"


def failed_reasons():
    return [event.detail.get("reason") for event in events("login_failed")]


class AfterMicrosoftTestCase(OidcTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_oidc_agent(self.provider)

    def back_from_microsoft(self, client=None):
        """Départ puis retour de Microsoft : l'étape du code est ouverte."""
        response = self.full_login(client)
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)
        return response

    def come_back_while(self, action):
        """Retour de Microsoft pendant lequel un administrateur agit (même procédé que test_oidc_concurrence.py)."""
        real = views_oidc.start_pre_mfa

        def racing(request, user, next_url=None):
            action()
            real(request, user, next_url)

        start = self.start_login()
        with mock.patch.object(views_oidc, "start_pre_mfa", racing):
            return self.come_back(start)

    def trusted_client(self):
        """Navigateur de l'agent après une connexion complète par Microsoft, puis déconnexion : il garde le cookie."""
        client = Client()
        self.back_from_microsoft(client)
        with clock_at():
            response = client.post(reverse("accounts:mfa_verify"), {"code": code_for(self.agent)})
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        client.post(reverse("accounts:logout"))
        self.assertIn(devices.COOKIE_NAME, client.cookies)
        return client

    def lock_account(self):
        StaffUser.objects.filter(pk=self.agent.pk).update(
            failed_logins=FAILURES_PER_LEVEL, locked_until=timeutils.now() + dt.timedelta(minutes=5)
        )


class RecoveryAfterMicrosoftTests(AfterMicrosoftTestCase):
    def setUp(self):
        super().setUp()
        self.codes = recovery.generate(self.agent)

    def test_lien_vers_les_codes_de_secours_et_retour_vers_microsoft(self):
        self.back_from_microsoft()
        page = self.client.get(reverse("accounts:mfa_verify"))
        self.assertContains(page, f'href="{RECOVERY_URL}"')
        self.assertContains(page, f'href="{reverse("accounts:oidc_login")}">Recommencer la connexion')
        page = self.client.get(RECOVERY_URL)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, f'href="{reverse("accounts:oidc_login")}">Recommencer la connexion')

    def test_connexion_avec_un_code_de_secours(self):
        self.back_from_microsoft()
        response = self.client.post(RECOVERY_URL, {"recovery_code": self.codes[0]})
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assert_logged_in(self.agent)
        self.assertEqual(recovery.remaining(self.agent), 9)
        self.assertEqual(len(events("recovery_code_used")), 1)
        self.assertTrue(OutboundEmail.objects.filter(kind="staff_recovery_code_used", to_address=self.agent.email))
        self.assertTrue(any("Il vous reste 9" in text for text in messages_of(response)))

    def test_pas_de_code_de_secours_sans_retour_de_microsoft(self):
        # Étape intermédiaire d'un compte Microsoft qui ne vient pas du retour de Microsoft (session forgée).
        session = self.client.session
        session["pre_mfa_user_id"] = self.agent.pk
        session["pre_mfa_at"] = int(time.time())
        session.save()
        response = self.client.post(RECOVERY_URL, {"recovery_code": self.codes[0]})
        self.assertEqual(response.status_code, 302)
        self.assert_not_logged_in()
        self.assertEqual(recovery.remaining(self.agent), 10)

    def test_course_avec_une_bascule_le_code_de_secours_ne_sert_a_rien(self):
        # Relié à un autre compte Microsoft pendant le retour : la page des codes de secours revérifie l'étape.
        self.come_back_while(lambda: services.switch_auth_source(self.agent, "oidc", external_id=OTHER_ID))
        response = self.client.post(RECOVERY_URL, {"recovery_code": self.codes[0]})
        self.assertRedirects(response, reverse("accounts:oidc_login"), fetch_redirect_response=False)
        self.assert_not_logged_in()
        self.assertFalse(recovery.has_codes(self.agent))  # supprimés avec la double authentification

    def test_course_avec_un_retour_en_local(self):
        self.come_back_while(lambda: services.switch_auth_source(self.agent, "local"))
        response = self.client.post(RECOVERY_URL, {"recovery_code": self.codes[0]})
        self.assertEqual(response.status_code, 302)
        self.assert_not_logged_in()
        self.assertEqual(recovery.remaining(self.agent), 10)  # double authentification conservée, code non consommé

    def test_codes_faux_comptes_et_verrouillage_puis_page_microsoft(self):
        self.back_from_microsoft()
        for _attempt in range(FAILURES_PER_LEVEL):
            response = self.client.post(RECOVERY_URL, {"recovery_code": "AAAAA-BBBBB"})
        self.assertRedirects(response, reverse("accounts:oidc_login"), fetch_redirect_response=False)
        self.assertIn(TOO_MANY_ATTEMPTS_MESSAGE, messages_of(response))
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.failed_logins, FAILURES_PER_LEVEL)
        self.assertIsNotNone(self.agent.locked_until)
        self.assertEqual(
            [event.detail.get("method") for event in events("mfa_failed")], ["recovery_code"] * FAILURES_PER_LEVEL
        )
        # Nouveau retour de Microsoft : refusé tant que le verrouillage dure.
        self.full_login()
        self.assertEqual(failed_reasons()[-1], "locked_account")

    def test_codes_faux_du_code_totp_ramenent_aussi_a_la_page_microsoft(self):
        self.back_from_microsoft()
        with clock_at():
            for _attempt in range(FAILURES_PER_LEVEL):
                response = self.client.post(reverse("accounts:mfa_verify"), {"code": "000000"})
        self.assertRedirects(response, reverse("accounts:oidc_login"), fetch_redirect_response=False)

    def test_codes_generes_a_l_activation_par_microsoft(self):
        agent = make_oidc_agent(self.provider, with_mfa=False, external_id=OTHER_ID)
        self.provider.oid = OTHER_ID.split(":")[1].split("@")[0]
        uid = urlsafe_base64_encode(force_bytes(agent.pk))
        token = default_token_generator.make_token(agent)
        url = reverse("accounts:oidc_activation", kwargs={"uidb64": uid, "token": token})
        response = self.come_back(self.client.post(url))
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        self.client.get(reverse("accounts:mfa_setup"))
        secret = self.client.session["pre_mfa_secret"]
        with clock_at():
            response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret)})
        self.assertRedirects(response, reverse("accounts:recovery_codes"), fetch_redirect_response=False)
        self.assertEqual(recovery.remaining(agent), recovery.CODE_COUNT)
        page = self.client.get(reverse("accounts:recovery_codes"))
        self.assertEqual(len(page.context["codes"]), recovery.CODE_COUNT)  # montrés une fois


class DeviceAfterMicrosoftTests(AfterMicrosoftTestCase):
    def test_appareil_reconnu_passe_le_verrouillage_au_retour_de_microsoft(self):
        client = self.trusted_client()
        self.lock_account()
        response = self.full_login(client)
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)
        with clock_at(FIXED_TIME + 60):
            # Deux pas de code plus tard que la première connexion (anti-rejeu du code TOTP).
            response = client.post(reverse("accounts:mfa_verify"), {"code": code_for(self.agent, at=FIXED_TIME + 60)})
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assert_logged_in(self.agent, client)
        self.assertTrue(events("trusted_device_bypass"))

    def test_navigateur_inconnu_reste_bloque(self):
        self.trusted_client()
        self.lock_account()
        response = self.full_login()
        self.assertContains(response, "Trop de tentatives")
        self.assertEqual(failed_reasons()[-1], "locked_account")
        self.assert_not_logged_in()

    def test_codes_faux_d_un_appareil_reconnu_ne_verrouillent_pas_le_compte(self):
        client = self.trusted_client()
        self.back_from_microsoft(client)
        for _attempt in range(FAILURES_PER_LEVEL):
            client.post(RECOVERY_URL, {"recovery_code": "AAAAA-BBBBB"})
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.failed_logins, 0)
        self.assertIsNone(self.agent.locked_until)

    @override_settings(RESCO_OIDC_TRUST_MFA="amr")
    def test_dispense_et_appareil_reconnu_malgre_le_verrouillage(self):
        client = self.trusted_client()
        self.lock_account()
        self.provider.claims_override = {"amr": ["mfa"], "auth_time": int(time.time())}
        response = self.full_login(client)
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assert_logged_in(self.agent, client)

    @override_settings(RESCO_OIDC_TRUST_MFA="amr")
    def test_dispense_jamais_pour_un_navigateur_inconnu_verrouille(self):
        self.lock_account()
        self.provider.claims_override = {"amr": ["mfa"], "auth_time": int(time.time())}
        self.full_login()
        self.assert_not_logged_in()
        self.assertEqual(failed_reasons()[-1], "locked_account")


class CompleteLoginAfterMicrosoftTests(AfterMicrosoftTestCase):
    def assert_complete_login(self, response, client=None):
        session = (client or self.client).session
        self.assertIsInstance(session.get(SESSION_LOGIN_AT), int)
        self.assertIsInstance(session.get(SESSION_ACTIVITY), int)
        self.assertIn(devices.COOKIE_NAME, response.cookies)
        self.assertTrue(events("login_success"))

    def test_avec_le_code_de_l_application(self):
        self.back_from_microsoft()
        with clock_at():
            response = self.client.post(reverse("accounts:mfa_verify"), {"code": code_for(self.agent)})
        self.assert_complete_login(response)

    @override_settings(RESCO_OIDC_TRUST_MFA="amr")
    def test_avec_la_dispense(self):
        self.provider.claims_override = {"amr": ["mfa"], "auth_time": int(time.time())}
        response = self.full_login()
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assert_complete_login(response)

    def test_deconnexion_apres_inactivite(self):
        self.back_from_microsoft()
        with clock_at():
            self.client.post(reverse("accounts:mfa_verify"), {"code": code_for(self.agent)})
        session = self.client.session
        session[SESSION_ACTIVITY] = int(timeutils.now().timestamp()) - 31 * 60
        session.save()
        response = self.client.get(reverse("staff:home"))
        self.assertEqual(response.status_code, 302)
        self.assert_not_logged_in()
        self.assertEqual(events("session_expired")[-1].detail["reason"], "inactivite")

    def test_message_d_inactivite_aussi_sur_la_page_microsoft(self):
        session = self.client.session
        session[SESSION_EXPIRED] = "inactivite"
        session.save()
        self.assertContains(self.client.get(reverse("accounts:oidc_login")), "expiré par inactivité")


class EncryptedSecretTests(AfterMicrosoftTestCase):
    def test_secret_d_un_compte_microsoft_chiffre_en_base(self):
        raw = raw_secret(self.agent)
        self.assertTrue(raw.startswith("t1:"))
        self.assertNotIn(self.agent.totp_secret, raw)
        self.back_from_microsoft()
        with clock_at():
            response = self.client.post(reverse("accounts:mfa_verify"), {"code": code_for(self.agent)})
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)

    def test_nouvel_identifiant_microsoft_supprime_secret_et_codes_de_secours(self):
        recovery.generate(self.agent)
        services.switch_auth_source(self.agent, "oidc", external_id=OTHER_ID)
        self.assertEqual(raw_secret(self.agent), "")
        self.assertFalse(recovery.has_codes(self.agent))
