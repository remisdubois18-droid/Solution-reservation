"""Verrouillage d'un compte provoqué par un tiers (limite n° 19) : « appareil reconnu », accounts/devices.py.

- CookieTests : cookie posé après une connexion COMPLÈTE seulement, attributs (HttpOnly, SameSite=Strict, chemin),
  aucun secret dedans ; refusé s'il est altéré, s'il désigne un autre compte, après changement de mot de passe,
  réinitialisation de la double authentification ou désactivation ;
- LocalLockTests : un inconnu verrouille le compte comme avant (force brute) ; l'agent sur son appareil reconnu se
  connecte malgré ce verrouillage ; ses propres échecs ont un compteur à part, limité ; la limite par adresse
  e-mail (épuisable par n'importe qui) ne le bloque pas ;
- LdapLockTests : page « Connexion avec l'annuaire » : même protection, sans affaiblir le budget de l'annuaire.
"""

import datetime as dt
from unittest import mock

from django.core import signing
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts import devices, directory, services, views
from accounts.authentication import FAILURES_PER_LEVEL
from accounts.directory import DirectoryResult
from accounts.tests.helpers import FIXED_TIME, NEW_PASSWORD, PASSWORD, AccountsTestCase, clock_at, code_for, make_agent
from accounts.tests.ldap_helpers import AGENT_PASSWORD, LdapTestCase, make_ldap_agent
from accounts.views import LOGIN_EMAIL_LIMIT
from core.models import RateLimitBucket, SecurityEvent, StaffUser

ACCEPTED = DirectoryResult(directory.OK)


WRONG_PASSWORD = "Mauvais-mot-de-passe-0"  # noqa: S105 — mot de passe de test


def lock_by_stranger(user):
    """Un inconnu (autre navigateur, sans cookie) envoie FAILURES_PER_LEVEL mots de passe faux."""
    stranger = Client()
    for _ in range(FAILURES_PER_LEVEL):
        stranger.post(reverse("accounts:login"), {"email": user.email, "password": WRONG_PASSWORD})
    return stranger


class DeviceTestCase(AccountsTestCase):
    def trusted_client(self, user=None, at=FIXED_TIME):
        """Navigateur de l'agent après une connexion complète, puis déconnexion : il garde le cookie."""
        client = Client()
        self.full_login(client=client, user=user, at=at)
        client.post(reverse("accounts:logout"))
        self.assertIn(devices.COOKIE_NAME, client.cookies)
        return client

    def is_locked(self, user=None):
        fresh = StaffUser.objects.get(pk=(user or self.user).pk)
        return fresh.locked_until is not None


class CookieTests(DeviceTestCase):
    def test_pose_apres_une_connexion_complete_seulement(self):
        response = self.post_password()
        self.assertNotIn(devices.COOKIE_NAME, response.cookies)
        with clock_at():
            response = self.post_code(code_for(self.user))
        cookie = response.cookies[devices.COOKIE_NAME]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Strict")
        self.assertEqual(cookie["path"], "/gestion/")
        self.assertEqual(int(cookie["max-age"]), devices.COOKIE_MAX_AGE)
        payload = signing.loads(cookie.value, salt=devices.SIGNING_SALT)
        self.assertEqual(set(payload), {"u", "n", "f"})
        self.assertNotIn(self.user.email, cookie.value)

    def test_pas_de_cookie_apres_un_mot_de_passe_faux(self):
        response = self.post_password(password="faux")
        self.assertNotIn(devices.COOKIE_NAME, response.cookies)

    def test_cookie_altere_ignore(self):
        client = self.trusted_client()
        value = client.cookies[devices.COOKIE_NAME].value
        client.cookies[devices.COOKIE_NAME] = value[:-2] + ("AA" if not value.endswith("AA") else "BB")
        lock_by_stranger(self.user)
        response = self.post_password(client=client)
        self.assertEqual(response.status_code, 200)  # verrouillé : refus

    def test_cookie_d_un_autre_compte_ignore(self):
        other = make_agent()
        client = self.trusted_client(user=other)
        lock_by_stranger(self.user)
        self.assertEqual(self.post_password(client=client).status_code, 200)

    def test_invalide_apres_changement_de_mot_de_passe(self):
        client = self.trusted_client()
        self.user.set_password(NEW_PASSWORD)
        self.user.save()
        lock_by_stranger(self.user)
        self.assertEqual(self.post_password(client=client, password=NEW_PASSWORD).status_code, 200)

    def test_invalide_apres_reinitialisation_de_la_double_authentification(self):
        client = self.trusted_client()
        services.reset_mfa(self.user)
        lock_by_stranger(self.user)
        self.assertEqual(self.post_password(client=client).status_code, 200)

    def test_compte_desactive(self):
        client = self.trusted_client()
        StaffUser.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertEqual(self.post_password(client=client).status_code, 200)


class LocalLockTests(DeviceTestCase):
    def test_un_inconnu_verrouille_toujours_le_compte(self):
        """La protection contre la force brute est intacte : sans cookie, rien ne change."""
        stranger = lock_by_stranger(self.user)
        self.assertTrue(self.is_locked())
        response = self.post_password(client=stranger)  # bon mot de passe, compte verrouillé
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("pre_mfa_user_id", stranger.session)

    def test_l_agent_sur_son_appareil_se_connecte_malgre_le_verrouillage(self):
        client = self.trusted_client()
        lock_by_stranger(self.user)
        self.assertTrue(self.is_locked())
        response = self.post_password(client=client)
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)
        with clock_at(FIXED_TIME + 60):
            response = self.post_code(code_for(self.user, FIXED_TIME + 60), client=client)
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)
        self.assertTrue(self.is_mfa_verified(client))
        self.assertFalse(self.is_locked())  # une connexion réussie lève le verrouillage
        self.assertEqual(SecurityEvent.objects.filter(kind="trusted_device_bypass", user=self.user).count(), 1)

    def test_echecs_de_l_appareil_reconnu_ne_verrouillent_pas_le_compte(self):
        client = self.trusted_client()
        for _ in range(devices.DEVICE_ATTEMPTS):
            self.post_password(client=client, password="faux")
        self.assertFalse(self.is_locked())
        self.assertEqual(StaffUser.objects.get(pk=self.user.pk).failed_logins, 0)
        self.assertFalse(SecurityEvent.objects.filter(kind="device_locked").exists())

    def test_appareil_reconnu_limite_puis_traite_comme_un_inconnu(self):
        client = self.trusted_client()
        for _ in range(devices.DEVICE_ATTEMPTS + FAILURES_PER_LEVEL):
            self.post_password(client=client, password="faux")
        self.assertEqual(SecurityEvent.objects.filter(kind="device_locked").count(), 1)
        self.assertTrue(self.is_locked())
        self.assertEqual(self.post_password(client=client).status_code, 200)

    def test_plafond_quotidien_de_l_appareil(self):
        """Fenêtre après fenêtre, un voleur du cookie ne cumule pas plus de DEVICE_DAILY_ATTEMPTS essais par jour."""
        client = self.trusted_client()
        lock_by_stranger(self.user)
        # L'horloge avance de plusieurs quarts d'heure : verrouillage prolongé pour toute la durée de l'essai.
        StaffUser.objects.filter(pk=self.user.pk).update(locked_until="2100-01-01T00:00:00Z")
        # Les 6 fenêtres (96 minutes) doivent rester dans le même jour UTC que le compteur quotidien : on part de 1 h
        # du jour courant, sinon le test échoue s'il est lancé en fin de journée (le compteur repart à minuit).
        start = timezone.now().replace(hour=1, minute=0, second=0, microsecond=0)
        bypassed = 0
        for window in range(6):
            with mock.patch.object(timezone, "now", return_value=start + dt.timedelta(minutes=16 * window)):
                for _ in range(devices.DEVICE_ATTEMPTS):
                    # Bon mot de passe, compte verrouillé : seul un appareil reconnu (dans ses plafonds) passe.
                    if self.post_password(client=client).status_code == 302:
                        bypassed += 1
        self.assertEqual(bypassed, devices.DEVICE_DAILY_ATTEMPTS)
        self.assertTrue(self.is_locked())

    def test_chaque_essai_est_compte_avant_la_verification(self):
        """L'essai est compté d'avance (incrément atomique) : un mot de passe juste compte aussi."""
        client = self.trusted_client()
        nonce = signing.loads(client.cookies[devices.COOKIE_NAME].value, salt=devices.SIGNING_SALT)["n"]
        with mock.patch.object(views, "check_password_safely", side_effect=AssertionError):
            with self.assertRaises(AssertionError):
                self.post_password(client=client)
        self.assertEqual(RateLimitBucket.objects.get(key=f"device-try:{nonce}").count, 1)

    def test_code_faux_sur_un_appareil_reconnu_compteur_de_l_appareil(self):
        client = self.trusted_client()
        lock_by_stranger(self.user)
        self.post_password(client=client)
        with clock_at(FIXED_TIME + 60):
            response = self.post_code("000000", client=client)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(StaffUser.objects.get(pk=self.user.pk).failed_logins, FAILURES_PER_LEVEL)

    def test_limite_par_adresse_e_mail_epuisee_par_un_tiers(self):
        client = self.trusted_client()  # l'agent s'est déjà connecté sur cet appareil
        stranger = Client()
        for _ in range(LOGIN_EMAIL_LIMIT + 2):
            stranger.post(reverse("accounts:login"), {"email": self.user.email, "password": WRONG_PASSWORD})
        self.assertEqual(self.post_password(client=stranger).status_code, 429)
        response = self.post_password(client=client)
        self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)

    def test_la_limite_par_adresse_e_mail_s_applique_encore_a_un_autre_compte(self):
        """Le cookie d'un agent ne dispense pas de la limite pour l'adresse d'un AUTRE agent."""
        client = self.trusted_client()
        other = make_agent()
        stranger = Client()
        for _ in range(LOGIN_EMAIL_LIMIT + 2):
            stranger.post(reverse("accounts:login"), {"email": other.email, "password": WRONG_PASSWORD})
        response = client.post(reverse("accounts:login"), {"email": other.email, "password": PASSWORD})
        self.assertEqual(response.status_code, 429)


class LdapLockTests(LdapTestCase):
    def setUp(self):
        super().setUp()
        self.agent = make_ldap_agent()
        self.authenticate = self.enterContext(mock.patch.object(directory, "authenticate", return_value=ACCEPTED))

    def post(self, client, at=FIXED_TIME, code=None, password=AGENT_PASSWORD):
        with clock_at(at):
            return client.post(
                reverse("accounts:ldap_login"),
                {"email": self.agent.email, "password": password, "code": code or code_for(self.agent, at)},
            )

    def test_verrouillage_par_un_tiers_puis_connexion_depuis_l_appareil_reconnu(self):
        client = Client()
        self.assertEqual(self.post(client).status_code, 302)
        client.post(reverse("accounts:logout"))
        stranger = Client()
        for _ in range(FAILURES_PER_LEVEL):
            self.post(stranger, code="000000")
        self.assertIsNotNone(StaffUser.objects.get(pk=self.agent.pk).locked_until)
        calls = self.authenticate.call_count
        self.assertEqual(self.post(stranger, at=FIXED_TIME + 60).status_code, 200)  # inconnu : toujours refusé
        self.assertEqual(self.authenticate.call_count, calls)
        response = self.post(client, at=FIXED_TIME + 90)
        self.assertRedirects(response, reverse("staff:home"), fetch_redirect_response=False)

    def test_le_budget_de_l_annuaire_n_est_pas_affaibli(self):
        client = Client()
        self.post(client)
        client.post(reverse("accounts:logout"))
        StaffUser.objects.filter(pk=self.agent.pk).update(ldap_locked_until="2100-01-01T00:00:00Z")
        calls = self.authenticate.call_count
        response = self.post(client, at=FIXED_TIME + 60)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.authenticate.call_count, calls)  # suspension de l'annuaire respectée
