"""Changer de téléphone ou de codes de secours ferme les autres sessions de l'agent (constat d'audit AUT-08).

Avant la correction, les autres sessions restaient ouvertes : un téléphone perdu ou volé, avec une session ouverte
ailleurs (poste partagé, navigateur d'un tiers), gardait l'accès au compte.
"""

from django.test import Client

from accounts import views_security
from accounts.tests.helpers import FIXED_TIME, AccountsTestCase, clock_at, code_for, messages_of
from core.models import OutboundEmail

PAGE = "/gestion/mon-telephone"
CODES = "/gestion/codes-de-secours"
HOME = "/gestion/mes-sessions"  # page de tout agent connecté


class CloseOtherSessionsTests(AccountsTestCase):
    def setUp(self):
        super().setUp()
        # Deux navigateurs connectés par le parcours réel (sessions enregistrées, accounts/sessions.py).
        self.other = self.full_login(client=Client(), at=FIXED_TIME)
        self.mine = self.full_login(client=Client(), at=FIXED_TIME + 60)
        self.assertEqual(self.other.get(HOME).status_code, 200)

    def assert_other_closed(self):
        response = self.other.get(HOME)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/gestion/connexion", response["Location"])
        self.assertEqual(self.mine.get(HOME).status_code, 200)

    def test_changement_de_telephone(self):
        at = FIXED_TIME + 120
        with clock_at(at):
            self.mine.post(PAGE, {"etape": "preuve", "code": code_for(self.user, at=at)})
        secret = self.mine.session[views_security.PHONE_SECRET]
        at += 60
        with clock_at(at):
            response = self.mine.post(PAGE, {"code": code_for(secret, at=at)})
        self.assertIn(views_security.OTHER_SESSIONS_CLOSED_MESSAGE.format(count=1), messages_of(response))
        self.assert_other_closed()
        body = OutboundEmail.objects.get(kind="staff_mfa_phone_changed").body_text
        self.assertIn("vos autres sessions ouvertes ont été fermées (1)", body)

    def test_nouveaux_codes_de_secours(self):
        at = FIXED_TIME + 120
        with clock_at(at):
            response = self.mine.post(CODES, {"code": code_for(self.user, at=at)})
        self.assertEqual(response.status_code, 200)
        self.assertIn(views_security.OTHER_SESSIONS_CLOSED_MESSAGE.format(count=1), messages_of(response))
        self.assert_other_closed()

    def test_code_faux_ne_ferme_rien(self):
        with clock_at(FIXED_TIME + 120):
            self.mine.post(CODES, {"code": "000000"})
        self.assertEqual(self.other.get(HOME).status_code, 200)
