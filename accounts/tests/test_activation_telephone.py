"""Enregistrement du téléphone d'un compte local : le mot de passe seul ne suffit plus (constat d'audit).

Avant : après « Réinitialiser la double authentification » (ou une invitation acceptée sans activation finie),
quiconque connaissait le mot de passe arrivait sur le code QR et enregistrait SON téléphone. Désormais, le téléphone
s'enregistre au bout d'un lien reçu par e-mail (preuve de la boîte), avec le mot de passe ; un compte préparé sur le
serveur (createadmin, resetmfa --mot-de-passe-suffit) garde l'activation par le seul mot de passe pendant un délai.
"""

import datetime as dt
import importlib
from io import StringIO
from unittest import mock

from django.apps import apps
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts import services, totp, views
from accounts.authentication import FIRST_ADMIN_ENROLLMENT_DAYS, RESET_ENROLLMENT_DAYS, open_password_enrollment
from accounts.tests.helpers import (
    NEW_PASSWORD,
    PASSWORD,
    AccountsTestCase,
    clock_at,
    code_for,
    last_email_link,
    make_agent,
)
from core import security
from core.models import OutboundEmail, StaffUser

SETUP = "/gestion/double-authentification/activation"


class PhoneActivationTests(AccountsTestCase):
    def setUp(self):
        super().setUp()
        # Téléphone perdu : l'administrateur a réinitialisé la double authentification du compte local.
        services.reset_mfa(self.user)
        self.user.refresh_from_db()
        OutboundEmail.objects.all().delete()

    def send_link(self, client=None):
        client = client or self.client
        return client.post(SETUP, {"action": "envoyer-lien"})

    def test_le_mot_de_passe_seul_ne_donne_pas_le_code_qr(self):
        """Le scénario du constat : quelqu'un qui connaît le mot de passe se connecte avant l'agent."""
        attacker = Client()
        response = self.post_password(client=attacker)
        self.assertRedirects(response, SETUP, fetch_redirect_response=False)
        page = attacker.get(SETUP)
        self.assertContains(page, "Enregistrer votre téléphone")
        self.assertContains(page, "votre mot de passe seul ne suffit pas")
        self.assertNotContains(page, "qr-code")
        self.assertNotIn("pre_mfa_secret", attacker.session)
        # Même en glissant un secret dans sa session, aucun code n'est accepté sur cette page.
        secret = totp.generate_secret()
        session = attacker.session
        session["pre_mfa_secret"] = secret
        session["pre_mfa_secret_owner"] = self.user.pk
        session.save()
        with clock_at():
            attacker.post(SETUP, {"code": code_for(secret)})
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_mfa)
        self.assertFalse(self.is_authenticated(attacker))

    def test_reinitialisation_envoie_le_lien_d_activation(self):
        services.reset_mfa(make_agent())  # autre compte, pour vérifier le destinataire
        user = make_agent()
        self.assertTrue(services.reset_mfa(user))
        email = OutboundEmail.objects.get(to_address=user.email)
        self.assertEqual(email.kind, "staff_mfa_activation")
        self.assertIn("/telephone/", email.body_text)
        self.assertIn("Vous n'êtes pas à l'origine de cette demande ? N'ouvrez pas ce lien", email.body_text)
        self.assertTrue(self.events("mfa_activation_sent").filter(user=user).exists())

    def test_parcours_complet_par_le_lien_dans_un_autre_navigateur(self):
        self.post_password()
        response = self.send_link()
        self.assertContains(response, "Le lien est parti")
        self.assertContains(response, self.user.email)
        link = last_email_link(self.user.email)
        phone = Client()
        page = phone.get(link)
        self.assertContains(page, "Enregistrer votre téléphone")
        self.assertContains(page, 'name="password"')
        # Mauvais mot de passe : refus, compté comme un échec de connexion.
        response = phone.post(link, {"password": "pas-le-bon-mot-de-passe"})
        self.assertContains(response, "Mot de passe incorrect")
        self.user.refresh_from_db()
        self.assertEqual(self.user.failed_logins, 1)
        # Bon mot de passe : code QR, puis activation, puis la page des codes de secours.
        response = phone.post(link, {"password": PASSWORD})
        self.assertRedirects(response, SETUP, fetch_redirect_response=False)
        self.assertContains(phone.get(SETUP), "qr-code")
        with clock_at():
            response = phone.post(SETUP, {"code": code_for(phone.session["pre_mfa_secret"])})
        self.assertRedirects(response, reverse("accounts:recovery_codes"), fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.has_mfa)
        # Le lien ne sert qu'une fois.
        self.assertContains(Client().get(link), "Ce lien n'est plus valable")

    def test_lien_ouvert_dans_le_meme_navigateur_mene_directement_au_code_qr(self):
        self.post_password()
        self.send_link()
        response = self.client.get(last_email_link(self.user.email))
        self.assertRedirects(response, SETUP, fetch_redirect_response=False)
        self.assertContains(self.client.get(SETUP), "qr-code")

    def test_le_lien_seul_ne_suffit_pas(self):
        """Quelqu'un qui lit la boîte e-mail sans connaître le mot de passe n'enregistre rien."""
        self.post_password()
        self.send_link()
        stranger = Client()
        link = last_email_link(self.user.email)
        self.assertRedirects(stranger.get(SETUP), reverse("accounts:login"), fetch_redirect_response=False)
        self.assertNotContains(stranger.get(link), "qr-code")

    def test_mot_de_passe_oublie_depuis_le_lien(self):
        """Lien d'activation + mot de passe oublié : le même lien permet d'en choisir un nouveau, puis le code QR."""
        services.send_mfa_activation(self.user)
        link = last_email_link(self.user.email)
        page = self.client.get(link)
        reset = link.replace("/invitation/", "/reinitialisation/").removesuffix("telephone/")
        self.assertContains(page, f'href="{reset}"')
        response = self.client.post(reset, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})
        self.assertRedirects(response, SETUP, fetch_redirect_response=False)
        self.assertContains(self.client.get(SETUP), "qr-code")

    def test_lien_d_un_compte_deja_active(self):
        services.send_mfa_activation(self.user)
        link = last_email_link(self.user.email)
        StaffUser.objects.filter(pk=self.user.pk).update(
            totp_secret=totp.generate_secret(), totp_confirmed_at=timezone.now()
        )
        response = Client().get(link)
        self.assertContains(response, "Ce lien n'est plus valable")
        self.assertContains(response, "la page suivante vous enverra un nouveau lien d'activation")

    def test_limite_des_envois(self):
        self.post_password()
        for _ in range(views.ACTIVATION_MAIL_LIMIT):
            self.assertEqual(self.send_link().status_code, 200)
        response = self.send_link()
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, "Ouvrez le plus récent", status_code=429)
        self.assertEqual(OutboundEmail.objects.filter(to_address=self.user.email).count(), views.ACTIVATION_MAIL_LIMIT)

    def test_une_page_rechargee_n_envoie_rien(self):
        self.post_password()
        self.client.get(SETUP)
        self.client.post(SETUP, {"code": "123456"})
        self.assertFalse(OutboundEmail.objects.exists())

    def test_jeton_du_lien_masque_dans_les_journaux(self):
        from core.logging import mask

        services.send_mfa_activation(self.user)
        link = last_email_link(self.user.email)
        token = link.split("/")[4]
        self.assertNotIn(token, mask(f"GET {link} 200"))


class PreparedOnServerTests(AccountsTestCase):
    """Comptes préparés sur le serveur : le mot de passe seul suffit pendant un délai (installation sans messagerie)."""

    def test_createadmin_le_premier_administrateur_active_son_telephone_avec_son_mot_de_passe(self):
        with mock.patch.dict("os.environ", {"RESCO_ADMIN_PASSWORD": "Premier-Administrateur-2026"}):
            out = StringIO()
            call_command("createadmin", "--email", "premier@example.fr", "--nom", "Camille Durand", stdout=out)
        admin = StaffUser.objects.get(email="premier@example.fr")
        self.assertIsNotNone(admin.password_enrollment_until)
        self.assertIn(f"dans les {FIRST_ADMIN_ENROLLMENT_DAYS} jours", out.getvalue())
        self.post_password(email=admin.email, password="Premier-Administrateur-2026")
        self.assertContains(self.client.get(SETUP), "qr-code")
        with clock_at():
            self.client.post(SETUP, {"code": code_for(self.client.session["pre_mfa_secret"])})
        admin.refresh_from_db()
        self.assertTrue(admin.has_mfa)
        self.assertIsNone(admin.password_enrollment_until)  # l'autorisation ne sert qu'une fois

    def test_delai_depasse_lien_par_e_mail(self):
        user = make_agent(with_mfa=False)
        StaffUser.objects.filter(pk=user.pk).update(password_enrollment_until=timezone.now() - dt.timedelta(minutes=1))
        self.post_password(email=user.email)
        page = self.client.get(SETUP)
        self.assertContains(page, "M'envoyer le lien d'activation")
        self.assertNotContains(page, "qr-code")

    def test_resetmfa_par_defaut_lien_par_e_mail(self):
        user = make_agent()
        out = StringIO()
        call_command("resetmfa", "--email", user.email, stdout=out)
        user.refresh_from_db()
        self.assertIsNone(user.password_enrollment_until)
        self.assertTrue(OutboundEmail.objects.filter(to_address=user.email, kind="staff_mfa_activation").exists())
        self.assertIn("--mot-de-passe-suffit", out.getvalue())
        self.post_password(email=user.email)
        self.assertNotContains(self.client.get(SETUP), "qr-code")

    def test_resetmfa_mot_de_passe_suffit(self):
        user = make_agent()
        out = StringIO()
        call_command("resetmfa", "--email", user.email, "--mot-de-passe-suffit", stdout=out)
        user.refresh_from_db()
        self.assertGreater(user.password_enrollment_until, timezone.now() + dt.timedelta(days=RESET_ENROLLMENT_DAYS - 1))
        self.post_password(email=user.email)
        self.assertContains(self.client.get(SETUP), "qr-code")

    def test_reinitialisation_depuis_l_administration_retire_l_autorisation(self):
        user = make_agent(with_mfa=False)
        open_password_enrollment(user, FIRST_ADMIN_ENROLLMENT_DAYS)
        services.reset_mfa(user)
        user.refresh_from_db()
        self.assertIsNone(user.password_enrollment_until)

    def test_mise_a_jour_premier_administrateur_jamais_connecte(self):
        """Étape de données de la migration : un serveur installé puis mis à jour avant la première connexion."""
        migration = importlib.import_module("core.migrations.0011_activation_telephone_par_mot_de_passe")
        fresh = make_agent(with_mfa=False, role=StaffUser.Role.ADMIN)
        security.log_event("admin_created", None, user=fresh, source="createadmin")
        invited_by_admin = make_agent(with_mfa=False)
        security.log_event("admin_user_created", None, user=invited_by_admin)
        migration.keep_first_admin_enrollment(apps, None)
        fresh.refresh_from_db()
        invited_by_admin.refresh_from_db()
        self.assertIsNotNone(fresh.password_enrollment_until)
        self.assertIsNone(invited_by_admin.password_enrollment_until)


class InvitationNotFinishedTests(AccountsTestCase):
    """Constat d'audit : invitation acceptée, puis plus de 5 minutes pour installer l'application et scanner le code
    QR ; la reconnexion affichait une autre clé, et les codes de l'application étaient refusés."""

    def setUp(self):
        super().setUp()
        self.invited = make_agent(with_mfa=False)
        StaffUser.objects.filter(pk=self.invited.pk).update(password="!")  # invitation pas encore acceptée
        self.invited.refresh_from_db()
        services.send_invitation(self.invited)
        response = self.client.post(
            last_email_link(self.invited.email), {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD}
        )
        self.assertRedirects(response, SETUP, fetch_redirect_response=False)
        self.client.get(SETUP)
        self.secret = self.client.session["pre_mfa_secret"]

    def expire(self):
        session = self.client.session
        session["pre_mfa_at"] -= 21 * 60
        session.save()
        self.assertRedirects(self.client.get(SETUP), reverse("accounts:login"), fetch_redirect_response=False)

    def test_reconnexion_dans_le_meme_navigateur_meme_code_qr(self):
        self.expire()
        self.post_password(email=self.invited.email, password=NEW_PASSWORD)
        page = self.client.get(SETUP)
        self.assertContains(page, "qr-code")
        self.assertEqual(self.client.session["pre_mfa_secret"], self.secret)
        with clock_at():
            response = self.client.post(SETUP, {"code": code_for(self.secret)})
        self.assertRedirects(response, reverse("accounts:recovery_codes"), fetch_redirect_response=False)

    def test_autre_navigateur_lien_par_e_mail(self):
        """Ailleurs, le mot de passe seul ne suffit pas : la page envoie le lien d'activation."""
        self.expire()
        other = Client()
        self.post_password(email=self.invited.email, password=NEW_PASSWORD, client=other)
        page = other.get(SETUP)
        self.assertNotContains(page, "qr-code")
        self.assertContains(page, "M'envoyer le lien d'activation")

    def test_mot_de_passe_change_entre_temps(self):
        """La preuve gardée dans le navigateur ne vaut que pour le compte dans le même état (même mot de passe)."""
        self.expire()
        self.invited.set_password("Encore-un-autre-mot-de-passe-7")
        self.invited.save()
        self.post_password(email=self.invited.email, password="Encore-un-autre-mot-de-passe-7")
        self.assertNotContains(self.client.get(SETUP), "qr-code")
