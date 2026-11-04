"""Secret TOTP en cours d'activation : chiffré aussi dans la table des sessions (relecture C×D).

Le secret du téléphone est chiffré en base (core/totp_key.py), et les codes de secours gardés un instant en session
aussi (accounts/recovery.py). Mais pendant l'activation (page mfa_setup), la session gardait le secret EN CLAIR dans
django_session (signée, pas chiffrée : lisible sans aucune clé) ; c'est lui qui devient le secret de l'agent.
Désormais le format des sessions (core/session_serializer.py) le chiffre avec RESCO_TOTP_KEY, de façon transparente.
"""

import json
import zlib

from django.contrib.sessions.models import Session
from django.core import signing
from django.test import override_settings
from django.urls import reverse

from accounts.authentication import FIRST_ADMIN_ENROLLMENT_DAYS, SESSION_SECRET, open_password_enrollment
from accounts.tests.helpers import AccountsTestCase, clock_at, code_for, make_invited_user
from core import totp_key
from core.session_serializer import PENDING_SECRET_CONTEXT, SessionSerializer


def decode_without_any_key(session_data):
    """Ce que lit quelqu'un qui n'a QUE la base : contenu de la session décodé sans SECRET_KEY ni RESCO_TOTP_KEY."""
    payload = session_data.split(":")[0]
    raw = signing.b64_decode(payload.lstrip(".").encode())
    if payload.startswith("."):
        raw = zlib.decompress(raw)
    return json.loads(raw)


class PendingSecretInSessionTests(AccountsTestCase):
    def setUp(self):
        super().setUp()
        self.invited = make_invited_user()
        self.invited.set_password("Mot-de-passe-de-test-1")
        self.invited.save(update_fields=["password"])
        open_password_enrollment(self.invited, FIRST_ADMIN_ENROLLMENT_DAYS)  # compte préparé sur le serveur
        self.client.post(reverse("accounts:login"), {"email": self.invited.email, "password": "Mot-de-passe-de-test-1"})

    def stored_session(self):
        return Session.objects.get(session_key=self.client.session.session_key)

    def test_le_secret_n_est_pas_lisible_dans_la_table_des_sessions(self):
        page = self.client.get(reverse("accounts:mfa_setup"))
        self.assertEqual(page.status_code, 200)
        secret = self.client.session[SESSION_SECRET]  # lecture transparente, en clair
        self.assertEqual(len(secret), 32)
        stored = self.stored_session().session_data
        self.assertNotIn(secret, json.dumps(decode_without_any_key(stored)))
        self.assertTrue(totp_key.is_encrypted(decode_without_any_key(stored)[SESSION_SECRET]))
        # Et c'est bien ce secret qui est enregistré après la validation.
        with clock_at():
            response = self.client.post(reverse("accounts:mfa_setup"), {"code": code_for(secret)})
        self.assertRedirects(response, reverse("accounts:recovery_codes"), fetch_redirect_response=False)
        self.invited.refresh_from_db()
        self.assertEqual(self.invited.totp_secret, secret)

    def test_le_meme_secret_au_rechargement_de_la_page(self):
        self.client.get(reverse("accounts:mfa_setup"))
        first = self.client.session[SESSION_SECRET]
        self.client.get(reverse("accounts:mfa_setup"))
        self.assertEqual(self.client.session[SESSION_SECRET], first)

    def test_valeur_illisible_un_nouveau_secret_est_tire(self):
        self.client.get(reverse("accounts:mfa_setup"))
        first = self.client.session[SESSION_SECRET]
        with override_settings(RESCO_TOTP_KEY="une-autre-cle-du-serveur-assez-longue-0123456789"):
            page = self.client.get(reverse("accounts:mfa_setup"))  # clé changée : secret oublié, pas la session
            self.assertEqual(page.status_code, 200)
            self.assertNotEqual(self.client.session[SESSION_SECRET], first)
            self.assertEqual(self.client.session["pre_mfa_user_id"], self.invited.pk)


class SerializerTests(AccountsTestCase):
    def test_aller_retour_et_reste_de_la_session_intact(self):
        serializer = SessionSerializer()
        data = serializer.dumps({SESSION_SECRET: "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP", "autre": 1})
        self.assertNotIn(b"JBSWY3DPEHPK3PXP", data)
        self.assertEqual(
            serializer.loads(data), {SESSION_SECRET: "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP", "autre": 1}
        )
        self.assertEqual(serializer.loads(serializer.dumps({"autre": 1})), {"autre": 1})

    def test_ancienne_session_en_clair_le_secret_est_oublie(self):
        plain = signing.JSONSerializer().dumps({SESSION_SECRET: "JBSWY3DPEHPK3PXP", "pre_mfa_user_id": 4})
        self.assertEqual(SessionSerializer().loads(plain), {"pre_mfa_user_id": 4})

    def test_contexte_propre_aux_sessions(self):
        encrypted = totp_key.encrypt("JBSWY3DPEHPK3PXP")  # chiffré du champ en base : autre contexte
        with self.assertRaises(ValueError):
            totp_key.decrypt(encrypted, context=PENDING_SECRET_CONTEXT)
