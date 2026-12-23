"""Compteurs de connexion par adresse IP : ils freinent les échecs, pas les agents (constat d'audit AUT-03).

Avant la correction, toute tentative comptait, réussies comprises, et l'appareil reconnu n'y échappait pas : des agents
qui partagent une adresse publique (mairie, conservatoire) se bloquaient entre eux.
"""

import json
from unittest import mock

from django.test import Client
from django.urls import reverse

from accounts import devices, ip_limits, views
from accounts.tests.helpers import FIXED_TIME, PASSWORD, AccountsTestCase, clock_at, code_for, make_agent


class LoginIpCounterTests(AccountsTestCase):
    def test_les_connexions_reussies_ne_comptent_pas(self):
        agents = [make_agent() for _ in range(5)]
        with mock.patch.object(views, "LOGIN_IP_LIMIT", 3):
            statuses = [self.post_password(email=agent.email, client=Client()).status_code for agent in agents]
        self.assertEqual(statuses, [302] * 5)
        self.assertFalse(self.events(ip_limits.LIMIT_REACHED_EVENT).exists())

    def test_les_codes_justes_ne_comptent_pas(self):
        agents = [make_agent() for _ in range(4)]
        with mock.patch.object(views, "MFA_IP_LIMIT", 2), mock.patch.object(views, "LOGIN_IP_LIMIT", 2):
            for agent in agents:
                self.full_login(client=Client(), user=agent)  # échoue (assertion) si une étape est refusée

    def test_les_echecs_comptent_toujours(self):
        with mock.patch.object(views, "LOGIN_IP_LIMIT", 3):
            failures = [self.post_password(password="mauvais", client=Client()).status_code for _ in range(3)]
            # Limite atteinte : même le bon mot de passe d'un autre agent est refusé depuis cette adresse.
            blocked = self.post_password(email=make_agent().email, client=Client())
        self.assertEqual(failures, [200, 200, 200])
        self.assertEqual(blocked.status_code, 429)

    def test_limite_atteinte_journal_et_sante(self):
        with mock.patch.object(views, "LOGIN_IP_LIMIT", 2):
            for _ in range(5):
                self.post_password(password="mauvais", client=Client())
        events = self.events(ip_limits.LIMIT_REACHED_EVENT)
        self.assertEqual(events.count(), 1)  # une seule trace, au passage de la limite
        self.assertEqual(events.get().detail["scope"], "login")
        health = json.loads(self.client.get(reverse("health")).content)
        self.assertEqual(health["checks"]["ip_limit_reached_15min"], 1)
        self.assertEqual(health["status"], "ok")  # information : le site n'est pas « en panne »

    def test_appareil_reconnu_pour_le_compte_saisi_exempte(self):
        client = Client()
        self.full_login(client=client)
        client.post(reverse("accounts:logout"))
        self.assertIn(devices.COOKIE_NAME, client.cookies)
        with mock.patch.object(views, "LOGIN_IP_LIMIT", 2):
            for _ in range(3):
                self.post_password(email="inconnu@example.invalid", password="x", client=Client())
            # Un inconnu est bloqué depuis cette adresse…
            self.assertEqual(self.post_password(client=Client()).status_code, 429)
            # … pas l'agent sur son appareil reconnu, ni pour le mot de passe ni pour le code.
            response = self.post_password(client=client)
            self.assertRedirects(response, reverse("accounts:mfa_verify"), fetch_redirect_response=False)
            with clock_at(FIXED_TIME + 60), mock.patch.object(views, "MFA_IP_LIMIT", 0):
                response = self.post_code(code_for(self.user, FIXED_TIME + 60), client=client)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.is_mfa_verified(client))

    def test_le_cookie_d_un_autre_compte_n_exempte_pas(self):
        client = Client()
        self.full_login(client=client)
        client.post(reverse("accounts:logout"))
        other = make_agent()
        with mock.patch.object(views, "LOGIN_IP_LIMIT", 1):
            self.post_password(password="mauvais", client=Client())
            response = self.post_password(email=other.email, password=PASSWORD, client=client)
        self.assertEqual(response.status_code, 429)
