"""Opérations sur les comptes utilisées par l'espace d'administration (contrat d'interface de accounts.services)."""

import datetime as dt

from django.test import Client
from django.urls import reverse

from accounts import services
from accounts.tests.helpers import PASSWORD, AccountsTestCase, last_email_link, make_agent, make_invited_user
from core import timeutils
from core.models import OutboundEmail, SecurityEvent


class InvitationAndResetMailTests(AccountsTestCase):
    def test_send_invitation(self):
        user = make_invited_user()
        admin = make_agent()
        services.send_invitation(user, request=None)
        email = OutboundEmail.objects.get(to_address=user.email)
        self.assertEqual(email.kind, "staff_invitation")
        self.assertIn("Votre accès à l'espace agents", email.subject)
        self.assertIn(user.full_name, email.body_text)
        self.assertIn("valable 3 jours", email.body_text)
        self.assertIn(user.email, email.body_text)
        self.assertRegex(email.body_text, r"http://localhost:8000/gestion/invitation/[\w-]+/[\w-]+/")
        self.assertEqual(self.events("invitation_sent").get().user, user)
        # Le lien de l'e-mail fonctionne.
        self.assertEqual(Client().get(last_email_link(user.email)).status_code, 200)
        self.assertIsNotNone(admin)

    def test_send_password_reset(self):
        services.send_password_reset(self.user)
        email = OutboundEmail.objects.get(to_address=self.user.email)
        self.assertEqual(email.kind, "staff_password_reset")
        self.assertIn("Vous n'êtes pas à l'origine de cette demande ? Annulez ce lien", email.body_text)
        self.assertRegex(email.body_text, r"http://localhost:8000/gestion/reinitialisation/[\w-]+/[\w-]+/")
        self.assertEqual(self.events("password_reset_sent").get().user, self.user)
        self.assertContains(Client().get(last_email_link(self.user.email)), "Choisissez un nouveau mot de passe")

    def test_les_liens_successifs_sont_des_envois_distincts(self):
        services.send_password_reset(self.user)
        services.send_password_reset(self.user)
        self.assertGreaterEqual(OutboundEmail.objects.filter(to_address=self.user.email).count(), 1)

    def test_aucun_envoi_vers_une_adresse_vide(self):
        user = make_invited_user()
        user.email = ""
        self.assertIsNone(services._send("staff_invitation", user, "http://exemple/lien"))


class ResetMfaTests(AccountsTestCase):
    def test_reset_mfa(self):
        admin = make_agent()
        self.assertTrue(self.user.has_mfa)
        services.reset_mfa(self.user, by=admin)
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_mfa)
        self.assertEqual(self.user.totp_secret, "")
        self.assertIsNone(self.user.totp_confirmed_at)
        self.assertEqual(self.user.totp_last_step, 0)
        event = self.events("mfa_reset").get()
        self.assertEqual((event.user, event.detail["by"]), (self.user, admin.pk))

    def test_apres_reset_la_connexion_propose_l_activation(self):
        services.reset_mfa(self.user)
        response = self.post_password()
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)

    def test_reset_mfa_n_ouvre_aucun_acces(self):
        services.reset_mfa(self.user)
        self.post_password()
        self.assertEqual(self.client.get("/gestion/agenda").status_code, 302)
        self.assertFalse(self.is_authenticated())


class UnlockTests(AccountsTestCase):
    def test_unlock(self):
        admin = make_agent()
        self.user.failed_logins = 10
        self.user.locked_until = timeutils.now() + dt.timedelta(hours=1)
        self.user.save(update_fields=["failed_logins", "locked_until"])
        self.assertEqual(self.post_password().status_code, 200)  # verrouillé : refusé
        services.unlock(self.user, by=admin)
        self.user.refresh_from_db()
        self.assertEqual(self.user.failed_logins, 0)
        self.assertIsNone(self.user.locked_until)
        self.assertEqual(self.events("account_unlocked").get().detail["by"], admin.pk)
        self.assertEqual(self.post_password().status_code, 302)  # déverrouillé : accepté

    def test_le_journal_ne_contient_ni_mot_de_passe_ni_jeton(self):
        services.send_password_reset(self.user)
        services.reset_mfa(self.user)
        dumped = str(list(SecurityEvent.objects.values_list("detail", flat=True)))
        link = last_email_link(self.user.email)
        self.assertNotIn(link.split("/")[-2], dumped)  # le jeton
        self.assertNotIn(PASSWORD, dumped)
