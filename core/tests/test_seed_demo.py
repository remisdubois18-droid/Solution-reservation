"""Commande seed_demo : aucune porte d'entrée connue de tous hors du poste du développeur.

Constat securite-exploitation#1 (audit 0.3.4) : en recette, seed_demo créait admin@demo.invalid avec un mot de passe et
un secret de double authentification écrits dans le code source. Désormais :
- développement et tests : valeurs fixes, inchangées (tests de bout en bout, scan, poste du développeur) ;
- recette : valeurs tirées au hasard, affichées une fois ; anciennes valeurs fixes remplacées ; refus d'une base qui
  contient des rendez-vous de vraies familles ;
- --retirer-comptes : supprime les comptes de démonstration, partout.
"""

import io

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from core.management.commands.seed_demo import ACCOUNTS, DEMO_PASSWORD, DEMO_TOTP_SECRET
from core.models import Booking, StaffUser
from core.tests.factories import make_booking, make_teacher, next_weekday


def run(*args):
    out = io.StringIO()
    call_command("seed_demo", *args, stdout=out)
    return out.getvalue()


class DevelopmentTests(TestCase):
    def test_valeurs_fixes_en_test_et_developpement(self):
        output = run()
        admin = StaffUser.objects.get(email="admin@demo.invalid")
        self.assertTrue(admin.check_password(DEMO_PASSWORD))
        self.assertEqual(admin.totp_secret, DEMO_TOTP_SECRET)
        self.assertIn(DEMO_PASSWORD, output)
        self.assertTrue(Booking.objects.exists())
        with override_settings(RESCO_ENV="dev"):
            run()  # relance sans erreur, valeurs inchangées
        admin.refresh_from_db()
        self.assertTrue(admin.check_password(DEMO_PASSWORD))

    @override_settings(RESCO_ENV="production")
    def test_interdite_en_production(self):
        with self.assertRaisesMessage(CommandError, "interdite en production"):
            run()
        self.assertFalse(StaffUser.objects.exists())


@override_settings(RESCO_ENV="recette")
class RecetteTests(TestCase):
    def test_valeurs_aleatoires_affichees_une_fois(self):
        output = run()
        secrets_seen = set()
        for email, *_rest in ACCOUNTS:
            user = StaffUser.objects.get(email=email)
            self.assertFalse(user.check_password(DEMO_PASSWORD), email)
            self.assertNotEqual(user.totp_secret, DEMO_TOTP_SECRET)
            self.assertEqual(len(user.totp_secret), 32)
            self.assertIsNotNone(user.totp_confirmed_at)
            secrets_seen.add(user.totp_secret)
        self.assertNotIn(DEMO_PASSWORD, output)
        self.assertNotIn(DEMO_TOTP_SECRET, output)
        (secret,) = secrets_seen
        self.assertIn(secret, output)
        password = output.split("Mot de passe : ")[1].split()[0]
        self.assertTrue(StaffUser.objects.get(email="admin@demo.invalid").check_password(password))
        self.assertIn("--retirer-comptes", output)

    def test_deux_lancements_ne_donnent_pas_les_memes_valeurs(self):
        first = run()
        call_command("seed_demo", "--retirer-comptes", stdout=io.StringIO())
        second = run()
        self.assertNotEqual(first.split("Mot de passe : ")[1].split()[0], second.split("Mot de passe : ")[1].split()[0])

    def test_relance_garde_les_valeurs_aleatoires(self):
        output = run()
        password = output.split("Mot de passe : ")[1].split()[0]
        again = run()
        self.assertIn("leur mot de passe n'a pas changé", again)
        self.assertNotIn("Mot de passe : ", again)
        self.assertTrue(StaffUser.objects.get(email="admin@demo.invalid").check_password(password))

    def test_anciennes_valeurs_fixes_remplacees(self):
        # Recette préparée avec une version précédente : comptes créés avec les valeurs fixes.
        with override_settings(RESCO_ENV="dev"):
            run()
        output = run()
        admin = StaffUser.objects.get(email="admin@demo.invalid")
        self.assertFalse(admin.check_password(DEMO_PASSWORD))
        self.assertNotEqual(admin.totp_secret, DEMO_TOTP_SECRET)
        self.assertIn("admin@demo.invalid", output.split("Comptes qui reçoivent ces valeurs : ")[1])

    def test_refus_d_une_base_avec_de_vraies_familles(self):
        teacher = make_teacher()
        make_booking(teacher, next_weekday(1), email="marie-helene.d-almeida@laposte.net")
        with self.assertRaisesMessage(CommandError, "1 rendez-vous de vraies familles"):
            run()
        self.assertFalse(StaffUser.objects.filter(email__endswith="@demo.invalid").exists())
        with self.assertRaisesMessage(CommandError, "Rien n'a été modifié"):
            run("--reset")
        self.assertEqual(Booking.objects.count(), 1)

    def test_rendez_vous_fictifs_acceptes(self):
        teacher = make_teacher()
        make_booking(teacher, next_weekday(1), email="charge12@example.invalid")
        run()
        self.assertTrue(StaffUser.objects.filter(email="admin@demo.invalid").exists())

    def test_un_compte_reel_de_la_recette_n_empeche_rien(self):
        # Installation de recette : l'assistant a créé le vrai administrateur avant les essais.
        StaffUser.objects.create_user(email="camille.durand@ville.fr", password="x" * 12, full_name="Camille Durand")
        run()
        self.assertTrue(StaffUser.objects.filter(email="admin@demo.invalid").exists())


class RetirerComptesTests(TestCase):
    def test_supprime_seulement_les_comptes_de_demonstration(self):
        run()
        StaffUser.objects.create_user(email="loadagent03@demo.invalid", password="x" * 12, full_name="Agent de charge")
        real = StaffUser.objects.create_user(email="camille.durand@ville.fr", password="x" * 12, full_name="Camille")
        output = io.StringIO()
        call_command("seed_demo", "--retirer-comptes", stdout=output)
        self.assertEqual(list(StaffUser.objects.all()), [real])
        self.assertIn("6 compte(s) de démonstration supprimé(s)", output.getvalue())
        self.assertTrue(Booking.objects.exists())  # les rendez-vous fictifs restent

    @override_settings(RESCO_ENV="production")
    def test_possible_en_production(self):
        StaffUser.objects.create_user(email="admin@demo.invalid", password="x" * 12, full_name="Démo")
        output = io.StringIO()
        call_command("seed_demo", "--retirer-comptes", stdout=output)
        self.assertFalse(StaffUser.objects.exists())

    def test_rien_a_supprimer(self):
        output = io.StringIO()
        call_command("seed_demo", "--retirer-comptes", stdout=output)
        self.assertIn("Aucun compte de démonstration", output.getvalue())
