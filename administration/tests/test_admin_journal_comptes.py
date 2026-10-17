"""Journal de sécurité : les détails des événements ajoutés par la sécurité des comptes et la connexion Microsoft
s'affichent avec un libellé en français (relecture C×D), jamais sous leur clé interne en anglais.

Règle du chantier de l'annuaire (test_admin_ldap.LabelsTests) : tout nouveau détail a un libellé. Événements concernés :
device_locked (window, day), login_password_ok d'une connexion Microsoft (mfa_trusted, purpose), oidc_identity_mismatch
(expected, received), oidc_token_invalid (check) et totp_key_rotated (key).
"""

import html
from io import StringIO

from django.core.management import call_command
from django.test import RequestFactory

from accounts import devices
from administration.tests.admin_helpers import AdminTestCase, url
from administration.views_admin import DETAIL_LABELS
from core import security

NBSP = chr(0xA0)
NEW_KEYS = ("window", "day", "mfa_trusted", "purpose", "expected", "received", "check", "key")


class NewDetailLabelsTests(AdminTestCase):
    def security_page(self):
        response = self.client.get(url("security"))
        self.assertEqual(response.status_code, 200)
        return html.unescape(response.content.decode())

    def test_chaque_nouvelle_cle_a_un_libelle(self):
        for key in NEW_KEYS:
            with self.subTest(key=key):
                self.assertIn(key, DETAIL_LABELS)
                self.assertNotEqual(DETAIL_LABELS[key], key)

    def test_la_page_du_journal_affiche_les_libelles(self):
        # Événements produits par le vrai code quand c'est simple (appareil reconnu, commande totp_key) ; sinon avec
        # les arguments exacts de accounts/views_oidc.py.
        request = RequestFactory().get("/gestion/connexion")
        request.client_ip = "127.0.0.1"
        for _attempt in range(devices.DEVICE_ATTEMPTS + 1):
            devices._reserve_attempt(request, self.agent, "appareil-de-test")
        call_command("totp_key", "--rechiffrer", stdout=StringIO())
        security.log_event("login_password_ok", None, user=self.agent, source="oidc", mfa_trusted=False)
        security.log_event("login_password_ok", None, user=self.agent, source="oidc", purpose="activation")
        security.log_event("oidc_identity_mismatch", None, user=self.agent, expected="oid:1234abcd…", received="oid:9876…")
        security.log_event("oidc_token_invalid", None, check="signature")
        page = self.security_page()
        for label in (
            f"Essais de l'appareil (quart d'heure){NBSP}: {devices.DEVICE_ATTEMPTS + 1}",
            f"Essais de l'appareil (jour){NBSP}:",
            f"Identifiant de la clé{NBSP}:",
            f"Code de l'application dispensé (double authentification de Microsoft){NBSP}: non",
            f"Objet{NBSP}: activation",
            f"Compte Microsoft attendu{NBSP}: oid:1234abcd…",
            f"Compte Microsoft reçu{NBSP}: oid:9876…",
            f"Contrôle du jeton refusé{NBSP}: signature",
        ):
            with self.subTest(label=label):
                self.assertIn(label, page)
        for key in NEW_KEYS:
            with self.subTest(key=key):
                self.assertNotIn(f">{key}{NBSP}:", page)
                self.assertNotIn(f" {key}{NBSP}:", page)
