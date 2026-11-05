"""Commande de gestion « createadmin »."""

import os
from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import reverse

from accounts.tests.helpers import PASSWORD
from core.models import SecurityEvent, StaffUser

GOOD_PASSWORD = "Administrateur-mdp-42"


def run(*args, env=None, prompts=None, **kwargs):
    """Lance la commande ; `env` simule RESCO_ADMIN_PASSWORD, `prompts` les saisies interactives."""
    out = StringIO()
    environment = {"RESCO_ADMIN_PASSWORD": ""} if env is None else {"RESCO_ADMIN_PASSWORD": env}
    with mock.patch.dict(os.environ, environment):
        if prompts is None:
            call_command("createadmin", *args, stdout=out, **kwargs)
        else:
            with mock.patch("accounts.management.commands.createadmin.getpass.getpass", side_effect=prompts) as ask:
                call_command("createadmin", *args, stdout=out, **kwargs)
                run.prompts_asked = ask.call_count
    return out.getvalue()


class CreateAdminTests(TestCase):
    def test_mot_de_passe_depuis_l_environnement(self):
        output = run("--email", "Admin@Example.fr", "--nom", "Camille Durand", env=GOOD_PASSWORD)
        user = StaffUser.objects.get(email="admin@example.fr")  # adresse mise en minuscules
        self.assertEqual(user.role, StaffUser.Role.ADMIN)
        self.assertEqual(user.full_name, "Camille Durand")
        self.assertTrue(user.is_active)
        self.assertTrue(user.check_password(GOOD_PASSWORD))
        self.assertEqual(user.contacts_scope, StaffUser.ContactsScope.ALL)
        self.assertTrue(user.all_teachers)
        # La double authentification n'est PAS configurée : elle sera activée à la première connexion.
        self.assertFalse(user.has_mfa)
        self.assertEqual(user.totp_secret, "")
        self.assertIn("admin@example.fr", output)
        self.assertIn("double authentification", output)
        self.assertNotIn(GOOD_PASSWORD, output)
        self.assertEqual(SecurityEvent.objects.filter(kind="admin_created", user=user).count(), 1)

    def test_commande_de_secours_donnee_sous_sa_forme_serveur(self):
        """resco-manage exige root : la commande conseillée porte « sudo », avec la forme sans sudo pour root."""
        output = run("--email", "admin@example.fr", "--nom", "Camille Durand", env=GOOD_PASSWORD)
        self.assertIn("sudo resco-manage resetmfa --email admin@example.fr --mot-de-passe-suffit", output)
        self.assertIn("déjà connecté en root : la même commande sans « sudo »", output)

    def test_mot_de_passe_saisi_sans_echo(self):
        run("--email", "admin@example.fr", "--nom", "Camille Durand", prompts=[GOOD_PASSWORD, GOOD_PASSWORD])
        self.assertEqual(run.prompts_asked, 2)  # saisie + confirmation, via getpass (pas d'écho)
        self.assertTrue(StaffUser.objects.get(email="admin@example.fr").check_password(GOOD_PASSWORD))

    def test_l_environnement_est_prioritaire_et_evite_la_saisie(self):
        with mock.patch("accounts.management.commands.createadmin.getpass.getpass") as ask:
            with mock.patch.dict(os.environ, {"RESCO_ADMIN_PASSWORD": GOOD_PASSWORD}):
                call_command("createadmin", "--email", "admin@example.fr", "--nom", "Camille", stdout=StringIO())
        ask.assert_not_called()

    def test_le_mot_de_passe_n_est_pas_un_argument(self):
        with self.assertRaises(CommandError):
            run("--email", "admin@example.fr", "--nom", "Camille", "--password", GOOD_PASSWORD, env="")
        self.assertFalse(StaffUser.objects.filter(email="admin@example.fr").exists())

    def test_confirmation_differente(self):
        with self.assertRaisesMessage(CommandError, "pas identiques"):
            run("--email", "admin@example.fr", "--nom", "Camille", prompts=[GOOD_PASSWORD, GOOD_PASSWORD + "x"])
        self.assertFalse(StaffUser.objects.filter(email="admin@example.fr").exists())

    def test_mot_de_passe_vide(self):
        with self.assertRaisesMessage(CommandError, "vide"):
            run("--email", "admin@example.fr", "--nom", "Camille", prompts=["", ""])

    def test_mot_de_passe_trop_faible(self):
        for weak in ("court", "abcdefghijklmnop", "password1234"):
            with self.subTest(password=weak):
                with self.assertRaisesMessage(CommandError, "Mot de passe refusé"):
                    run("--email", "admin@example.fr", "--nom", "Camille", env=weak)
        self.assertFalse(StaffUser.objects.filter(email="admin@example.fr").exists())

    def test_mot_de_passe_proche_de_l_adresse(self):
        with self.assertRaisesMessage(CommandError, "Mot de passe refusé"):
            run("--email", "camille.durand@example.fr", "--nom", "Camille Durand", env="Camille.Durand@example.fr1")

    def test_adresse_deja_utilisee(self):
        StaffUser.objects.create_user(email="admin@example.fr", full_name="Existant")
        with self.assertRaisesMessage(CommandError, "existe déjà"):
            run("--email", "ADMIN@example.fr", "--nom", "Camille", env=GOOD_PASSWORD)
        self.assertEqual(StaffUser.objects.count(), 1)

    def test_adresse_invalide(self):
        with self.assertRaisesMessage(CommandError, "adresse e-mail"):
            run("--email", "pas-une-adresse", "--nom", "Camille", env=GOOD_PASSWORD)

    def test_nom_vide(self):
        with self.assertRaises(CommandError):
            run("--email", "admin@example.fr", "--nom", "   ", env=GOOD_PASSWORD)

    def test_arguments_obligatoires(self):
        with self.assertRaises(CommandError):
            run("--nom", "Camille", env=GOOD_PASSWORD)
        with self.assertRaises(CommandError):
            run("--email", "admin@example.fr", env=GOOD_PASSWORD)

    def test_saisie_impossible_sans_terminal(self):
        with self.assertRaisesMessage(CommandError, "RESCO_ADMIN_PASSWORD"):
            run("--email", "admin@example.fr", "--nom", "Camille", prompts=EOFError())

    def test_le_nouvel_administrateur_peut_activer_sa_double_authentification(self):
        run("--email", "admin@example.fr", "--nom", "Camille Durand", env=GOOD_PASSWORD)
        response = self.client.post(reverse("accounts:login"), {"email": "admin@example.fr", "password": GOOD_PASSWORD})
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)
        self.assertNotIn("mfa_verified", self.client.session)
        self.assertEqual(self.client.get("/gestion/administration/").status_code, 302)
        self.assertNotEqual(PASSWORD, GOOD_PASSWORD)


class ResetMfaCommandTests(TestCase):
    def setUp(self):
        from accounts.tests.helpers import make_agent

        self.user = make_agent()

    def test_reinitialisation(self):
        import datetime as dt

        from core import timeutils

        self.user.failed_logins = 7
        self.user.locked_until = timeutils.now() + dt.timedelta(hours=1)
        self.user.save(update_fields=["failed_logins", "locked_until"])
        out = StringIO()
        call_command("resetmfa", "--email", self.user.email.upper(), stdout=out)
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_mfa)
        self.assertEqual(self.user.totp_secret, "")
        self.assertEqual((self.user.failed_logins, self.user.locked_until), (0, None))
        self.assertTrue(self.user.check_password(PASSWORD))  # le mot de passe n'est pas touché
        self.assertIn(self.user.email, out.getvalue())
        self.assertEqual(SecurityEvent.objects.filter(kind="mfa_reset", user=self.user).count(), 1)

    def test_la_connexion_suivante_propose_l_activation(self):
        call_command("resetmfa", "--email", self.user.email, stdout=StringIO())
        response = self.client.post(reverse("accounts:login"), {"email": self.user.email, "password": PASSWORD})
        self.assertRedirects(response, reverse("accounts:mfa_setup"), fetch_redirect_response=False)

    def test_compte_inconnu(self):
        with self.assertRaisesMessage(CommandError, "Aucun compte"):
            call_command("resetmfa", "--email", "personne@example.invalid", stdout=StringIO())

    def test_adresse_obligatoire(self):
        with self.assertRaises(CommandError):
            call_command("resetmfa", stdout=StringIO())
