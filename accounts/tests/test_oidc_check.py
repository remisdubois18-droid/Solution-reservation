"""Commande de diagnostic oidc_check (docs/cadrage/06-connexion-oidc.md)."""

import datetime as dt
import io

from django.core.management import call_command
from django.test import TestCase, override_settings

from accounts.tests.oidc_helpers import OidcTestCase, make_oidc_agent
from accounts.tests.oidc_provider import CLIENT_SECRET
from core import timeutils
from core.models import StaffUser
from core.tests.factories import make_user


def run(*args):
    out = io.StringIO()
    try:
        call_command("oidc_check", *args, stdout=out)
        code = 0
    except SystemExit as exit_:
        code = exit_.code
    return code, out.getvalue()


@override_settings(RESCO_OIDC_ISSUER="")
class DisabledCheckTests(TestCase):
    def test_rien_a_verifier(self):
        code, out = run()
        self.assertEqual(code, 0)
        self.assertIn("Fonction désactivée", out)


class CheckTests(OidcTestCase):
    def setUp(self):
        super().setUp()
        for _ in range(2):
            admin = make_user(role=StaffUser.Role.ADMIN)
            admin.totp_secret = "JBSWY3DPEHPK3PXP"
            admin.totp_confirmed_at = timeutils.now()
            admin.save(update_fields=["totp_secret", "totp_confirmed_at"])

    def test_tout_va_bien(self):
        code, out = run()
        self.assertEqual(code, 0, out)
        self.assertIn("Document de découverte lu et cohérent", out)
        self.assertIn("1 clé(s) de signature RS256 utilisable(s)", out)
        self.assertIn("http://testserver/gestion/connexion-oidc/retour", out)
        self.assertNotIn(CLIENT_SECRET, out)

    def test_fournisseur_injoignable(self):
        self.provider.status_override = {"openid-configuration": 500}
        code, out = run()
        self.assertEqual(code, 1)
        self.assertIn("[ÉCHEC]", out)

    def test_configuration_fautive(self):
        with override_settings(RESCO_OIDC_CLIENT_SECRET=""):
            code, out = run()
        self.assertEqual(code, 1)
        self.assertIn("RESCO_OIDC_CLIENT_SECRET", out)
        self.assertEqual(self.provider.requests, [])

    def test_secret_bientot_expire(self):
        soon = (dt.date.today() + dt.timedelta(days=5)).isoformat()
        with override_settings(RESCO_OIDC_SECRET_EXPIRES=soon):
            code, out = run("--silencieux")
        self.assertEqual(code, 2)
        self.assertIn("expire dans", out)
        self.assertNotIn("[OK]", out)

    def test_revue_des_acces(self):
        idle = make_oidc_agent(self.provider)
        StaffUser.objects.filter(pk=idle.pk).update(last_login=timeutils.now() - dt.timedelta(days=120))
        code, out = run("--comptes")
        self.assertEqual(code, 2)
        self.assertIn(f"{idle.email} : aucune connexion depuis 90 jours", out)

    def test_moins_de_deux_administrateurs_locaux(self):
        StaffUser.objects.filter(role=StaffUser.Role.ADMIN).update(is_active=False)
        code, out = run()
        self.assertEqual(code, 2)
        self.assertIn("Moins de deux administrateurs locaux", out)
