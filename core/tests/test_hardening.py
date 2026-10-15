"""Tests des corrections issues de la revue d'intégration."""

import logging

from django.contrib.sessions.backends.db import SessionStore
from django.test import RequestFactory, SimpleTestCase, TestCase

from accounts import services as account_services
from core import logging as resco_logging
from core.security import client_ip
from core.tests.factories import make_user


class ClientIpTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def _ip(self, remote, forwarded=None):
        extra = {"REMOTE_ADDR": remote}
        if forwarded:
            extra["HTTP_X_FORWARDED_FOR"] = forwarded
        return client_ip(self.factory.get("/", **extra))

    def test_visiteur_direct_xff_ignore(self):
        self.assertEqual(self._ip("203.0.113.9", "198.51.100.1"), "203.0.113.9")

    def test_frontal_de_confiance_lit_xff(self):
        self.assertEqual(self._ip("127.0.0.1", "198.51.100.7"), "198.51.100.7")

    def test_xff_forge_par_le_visiteur_est_ignore(self):
        # nginx ajoute l'adresse réelle à droite : on lit la plus à droite non fiable.
        self.assertEqual(self._ip("127.0.0.1", "10.9.9.9, 198.51.100.7"), "198.51.100.7")

    def test_socket_unix_remote_addr_vide(self):
        """Gunicorn derrière nginx sur un socket Unix : REMOTE_ADDR est vide."""
        self.assertEqual(self._ip("", "198.51.100.7"), "198.51.100.7")

    def test_remote_addr_invalide(self):
        self.assertIsNone(self._ip("pas-une-ip"))


class MaskTokensTests(SimpleTestCase):
    def test_lien_personnel_masque(self):
        text = resco_logging.mask("Not Found: /rendez-vous/AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdefg/")
        self.assertNotIn("AbCdEf", text)
        self.assertIn("/rendez-vous/***", text)

    def test_pages_sans_jeton_inchangees(self):
        self.assertEqual(resco_logging.mask("GET /rendez-vous/annuler/"), "GET /rendez-vous/annuler/")

    def test_invitation_et_reinitialisation(self):
        for route in ("invitation", "reinitialisation"):
            masked = resco_logging.mask(f"/gestion/{route}/MQ/c3a1b2-0123456789abcdef0123456789abcdef/")
            self.assertNotIn("0123456789abcdef", masked)

    def test_filtre_de_journalisation(self):
        record = logging.LogRecord("x", logging.WARNING, "f", 1, "Not Found: %s", ("/rendez-vous/" + "a" * 43 + "/",), None)
        resco_logging.MaskTokensFilter().filter(record)
        self.assertNotIn("a" * 20, record.getMessage())


class HeadersTests(TestCase):
    def test_politique_de_referent_compatible_csrf(self):
        response = self.client.get("/")
        self.assertEqual(response["Referrer-Policy"], "same-origin")

    def test_page_inconnue_sous_integre_autorise_l_iframe_du_service(self):
        response = self.client.get("/integre/inconnue/")
        self.assertEqual(response.status_code, 404)
        self.assertIn("frame-ancestors 'self'", response["Content-Security-Policy"])

    def test_page_inconnue_hors_integre_interdit_l_iframe(self):
        response = self.client.get("/inconnue/")
        self.assertIn("frame-ancestors 'none'", response["Content-Security-Policy"])


class EnvironmentTests(SimpleTestCase):
    def test_environnement_inconnu_refuse(self):
        import importlib
        import os

        from django.core.exceptions import ImproperlyConfigured

        from resco import settings as settings_module

        previous = os.environ.get("RESCO_ENV")
        os.environ["RESCO_ENV"] = "prod"
        try:
            with self.assertRaises(ImproperlyConfigured):
                importlib.reload(settings_module)
        finally:
            os.environ["RESCO_ENV"] = previous
            importlib.reload(settings_module)


class EndSessionsTests(TestCase):
    def test_reinitialiser_la_double_authentification_ferme_les_sessions(self):
        user = make_user("professor")
        other = make_user("reader")
        sessions = []
        for owner in (user, user, other):
            store = SessionStore()
            store["_auth_user_id"] = str(owner.pk)
            store.create()
            sessions.append(store.session_key)
        account_services.reset_mfa(user)
        remaining = [SessionStore(session_key=key).exists(key) for key in sessions]
        self.assertEqual(remaining, [False, False, True])


class Ipv6AndAntirobotTests(SimpleTestCase):
    def test_ipv6_regroupee_par_bloc_64(self):
        factory = RequestFactory()
        a = client_ip(factory.get("/", REMOTE_ADDR="2001:db8:1:2:aaaa:bbbb:cccc:dddd"))
        b = client_ip(factory.get("/", REMOTE_ADDR="2001:db8:1:2:1111:2222:3333:4444"))
        other = client_ip(factory.get("/", REMOTE_ADDR="2001:db8:1:3::1"))
        self.assertEqual(a, b)
        self.assertEqual(a, "2001:db8:1:2::")
        self.assertNotEqual(a, other)

    def test_ipv4_inchangee_et_ipv4_encapsulee(self):
        factory = RequestFactory()
        self.assertEqual(client_ip(factory.get("/", REMOTE_ADDR="203.0.113.9")), "203.0.113.9")
        self.assertEqual(client_ip(factory.get("/", REMOTE_ADDR="::ffff:203.0.113.9")), "203.0.113.9")

    def test_ipv6_derriere_un_frontal_de_confiance(self):
        factory = RequestFactory()
        request = factory.get("/", REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_FOR="2001:db8:9:9:1:2:3:4")
        self.assertEqual(client_ip(request), "2001:db8:9:9::")


class AntirobotRobustnessTests(TestCase):
    def test_charges_malformees_refusees_sans_erreur(self):
        import base64
        import json

        from core import antirobot

        def encode(obj):
            return base64.b64encode(json.dumps(obj).encode()).decode()

        challenge = antirobot.create_challenge()
        hostile = [
            "",
            "pas-du-base64!!",
            base64.b64encode(b"\xff\xfe").decode(),
            encode([]),
            encode("texte"),
            encode(None),
            encode({"algorithm": "SHA-256", "challenge": "x", "number": 1e999, "salt": "s", "signature": "x"}),
            base64.b64encode(b'{"algorithm":"SHA-256","number":Infinity,"challenge":"x","salt":"s","signature":"x"}').decode(),
            base64.b64encode(b"[" * 5000 + b"]" * 5000).decode(),
            encode({**challenge, "number": 10**30}),
            encode({**challenge, "number": [1]}),
            encode({**challenge, "number": -1}),
        ]
        for payload in hostile:
            self.assertFalse(antirobot.verify(payload), payload[:40])

    def test_la_difficulte_est_reglable(self):
        from core import antirobot

        with self.settings(RESCO_ANTIROBOT_MAX=123):
            self.assertEqual(antirobot.create_challenge()["maxnumber"], 123)

    def test_defi_valide_accepte_une_fois(self):
        from core import antirobot

        proof = antirobot.solve(antirobot.create_challenge())
        self.assertTrue(antirobot.verify(proof))
        self.assertFalse(antirobot.verify(proof))
