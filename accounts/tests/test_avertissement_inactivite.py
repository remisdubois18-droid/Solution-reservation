"""Avertissement avant la déconnexion pour inactivité (constat d'audit, WCAG 2.2.1).

Avant : aucun message avant l'expiration, aucun moyen de prolonger ; un formulaire envoyé après l'expiration menait à
la page de connexion sans retour à la page, et la saisie était perdue. Désormais : données du minuteur dans chaque
page de l'espace agents (script resco/js/session.js), page d'état qui ne prolonge pas la session, prolongation sur un
clic, retour à la page du formulaire après la reconnexion (la saisie gardée par le script y est remise).
"""

import json
import re

from django.test import Client
from django.urls import reverse

from accounts.tests.test_idle_timeout import IdleTestCase
from core.middleware import SESSION_ACTIVITY

STATUS = "/gestion/session/etat"
EXTEND = "/gestion/session/prolonger"


class TimerDataTests(IdleTestCase):
    def test_donnees_du_minuteur_dans_les_pages_de_l_espace_agents(self):
        self.login()
        self.advance(seconds=30)  # moins d'une minute : l'heure d'activité n'est pas réécrite par cette page
        html = self.agenda().content.decode()
        timer = re.search(r'<div id="session-timer" hidden ([^>]*)>', html)
        self.assertIsNotNone(timer, "minuteur absent")
        attributes = dict(re.findall(r'data-([a-z-]+)="([^"]*)"', timer.group(1)))
        self.assertEqual(int(attributes["idle-left"]), 30 * 60 - 30)
        self.assertEqual(int(attributes["max-left"]), 8 * 3600 - 30)
        self.assertEqual(attributes["status-url"], STATUS)
        self.assertEqual(attributes["extend-url"], EXTEND)
        self.assertEqual(attributes["login-url"], reverse("accounts:login"))
        self.assertEqual(attributes["user"], str(self.user.pk))
        self.assertIn('src="/static/resco/js/session.js"', html)

    def test_rien_pour_une_session_non_controlee(self):
        self.force_agent_session(self.client)
        self.assertNotIn('id="session-timer"', self.agenda().content.decode())

    def test_rien_sur_le_site_public(self):
        self.login()
        html = self.client.get("/").content.decode()
        self.assertNotIn("session-timer", html)
        self.assertNotIn("session.js", html)


class StatusAndExtendTests(IdleTestCase):
    def status(self):
        return self.client.get(STATUS, headers={"X-Resco-Automatique": "1", "X-Requested-With": "fetch"})

    def test_l_etat_ne_prolonge_pas_la_session(self):
        self.login()
        self.advance(minutes=28)
        data = json.loads(self.status().content)
        self.assertEqual(data, {"controlled": True, "idle_left": 120, "max_left": 8 * 3600 - 28 * 60})
        before = self.client.session[SESSION_ACTIVITY]
        self.status()
        self.assertEqual(self.client.session[SESSION_ACTIVITY], before)
        self.advance(minutes=3)
        response = self.status()
        self.assertExpired(response)  # l'état seul n'a pas empêché l'expiration

    def test_rester_connecte_prolonge(self):
        self.login()
        self.advance(minutes=28)
        response = self.client.post(EXTEND, headers={"X-Requested-With": "fetch"})
        self.assertEqual(json.loads(response.content)["idle_left"], 30 * 60)
        self.advance(minutes=20)
        self.assertEqual(self.agenda().status_code, 200)

    def test_prolonger_demande_un_post_avec_jeton(self):
        self.login()
        self.assertEqual(self.client.get(EXTEND).status_code, 405)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.cookies = self.client.cookies  # même session, mais sans jeton CSRF dans l'envoi
        self.assertEqual(csrf_client.post(EXTEND).status_code, 403)

    def test_reserve_aux_agents_connectes(self):
        for address in (STATUS, EXTEND):
            response = Client().get(address) if address == STATUS else Client().post(address)
            self.assertEqual(response.status_code, 302)


class ReturnAfterExpiryTests(IdleTestCase):
    def test_envoi_apres_expiration_retour_a_la_page_du_formulaire(self):
        """Constat d'audit : pour un envoi de formulaire, la redirection se faisait sans « suite »."""
        self.login()
        self.advance(minutes=31)
        response = self.client.post(
            reverse("accounts:password_change"),
            {"old_password": "x"},
            headers={"Referer": "http://testserver/gestion/mot-de-passe"},
        )
        self.assertExpired(response)
        self.assertEqual(response["Location"], reverse("accounts:login") + "?suite=/gestion/mot-de-passe")

    def test_referer_d_un_autre_site_ignore(self):
        self.login()
        self.advance(minutes=31)
        response = self.client.post(
            reverse("accounts:password_change"), {}, headers={"Referer": "https://pirate.example/gestion/agenda"}
        )
        self.assertExpired(response)
        self.assertEqual(response["Location"], reverse("accounts:login"))

    def test_sans_referer_comme_avant(self):
        self.login()
        self.advance(minutes=31)
        response = self.client.post(reverse("accounts:password_change"), {})
        self.assertEqual(response["Location"], reverse("accounts:login"))
