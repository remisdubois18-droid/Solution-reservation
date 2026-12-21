"""Cookies de session et de formulaire préfixés « __Host- » en production (constat d'audit AUT-11, ASVS 3.4.4).

Le préfixe n'est accepté par le navigateur que si le cookie est Secure, posé sur le chemin « / » et sans attribut
Domain : un autre sous-domaine de la collectivité ne peut alors plus imposer un cookie du même nom.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from django.conf import settings
from django.test import TestCase, override_settings

ROOT = Path(__file__).resolve().parents[2]
PRODUCTION_ENV = {
    "RESCO_ENV": "production",
    "RESCO_SECRET_KEY": "x" * 64,
    "RESCO_TOTP_KEY": "y" * 64,
    "RESCO_SITE_URL": "https://reservation.exemple.fr",
    "RESCO_ALLOWED_HOSTS": "reservation.exemple.fr",
}
PROBE = (
    "import json; from resco import settings as s; print(json.dumps({k: getattr(s, k, None) for k in ("
    "'SESSION_COOKIE_NAME', 'CSRF_COOKIE_NAME', 'SESSION_COOKIE_SECURE', 'CSRF_COOKIE_SECURE', "
    "'SESSION_COOKIE_PATH', 'CSRF_COOKIE_PATH', 'SESSION_COOKIE_DOMAIN', 'CSRF_COOKIE_DOMAIN')}))"
)
HOST_COOKIES = {
    "SESSION_COOKIE_NAME": "__Host-resco_session",
    "CSRF_COOKIE_NAME": "__Host-resco_csrf",
    "SESSION_COOKIE_SECURE": True,
    "CSRF_COOKIE_SECURE": True,
}


class HostPrefixTests(TestCase):
    def test_reglages_de_production(self):
        env = {**os.environ, **PRODUCTION_ENV}
        result = subprocess.run(  # noqa: S603 (interpréteur des tests, arguments fixes)
            [sys.executable, "-c", PROBE], cwd=ROOT, env=env, capture_output=True, text=True, check=True, timeout=60
        )
        values = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(values["SESSION_COOKIE_NAME"], "__Host-resco_session")
        self.assertEqual(values["CSRF_COOKIE_NAME"], "__Host-resco_csrf")
        self.assertTrue(values["SESSION_COOKIE_SECURE"])
        self.assertTrue(values["CSRF_COOKIE_SECURE"])
        # Conditions du préfixe : chemin « / », aucun domaine (valeurs par défaut de Django, à ne pas changer).
        self.assertIn(values["SESSION_COOKIE_PATH"], (None, "/"))
        self.assertIn(values["CSRF_COOKIE_PATH"], (None, "/"))
        self.assertIsNone(values["SESSION_COOKIE_DOMAIN"])
        self.assertIsNone(values["CSRF_COOKIE_DOMAIN"])

    def test_noms_sans_prefixe_hors_production(self):
        # En test et en développement (HTTP), le navigateur refuserait un cookie « __Host- » non Secure.
        self.assertEqual(settings.SESSION_COOKIE_NAME, "resco_session")
        self.assertEqual(settings.CSRF_COOKIE_NAME, "resco_csrf")

    @override_settings(**HOST_COOKIES)
    def test_cookies_poses_conformes_au_prefixe(self):
        response = self.client.get("/gestion/connexion", secure=True)
        cookie = response.cookies["__Host-resco_csrf"]
        self.assertTrue(cookie["secure"])
        self.assertEqual(cookie["path"], "/")
        self.assertEqual(cookie["domain"], "")
        # Le formulaire de connexion fonctionne avec ce cookie (le jeton est relu sous le nouveau nom).
        token = cookie.value
        response = self.client.post(
            "/gestion/connexion",
            {"email": "personne@example.invalid", "password": "x", "csrfmiddlewaretoken": token},
            secure=True,
        )
        self.assertEqual(response.status_code, 200)
