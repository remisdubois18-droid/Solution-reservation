"""Commande seed_demo : aucune porte d'entrée connue de tous hors du poste du développeur.

Constat securite-exploitation#1 (audit 0.3.4) : en recette, seed_demo créait admin@demo.invalid avec un mot de passe et
un secret de double authentification écrits dans le code source. Désormais :
- développement et tests : valeurs fixes, inchangées (tests de bout en bout, scan, poste du développeur) ;
- recette : valeurs tirées au hasard, affichées une fois ; anciennes valeurs fixes remplacées ; refus d'une base qui
  contient des rendez-vous de vraies familles ;
- --retirer-comptes : supprime les comptes de démonstration, partout.

Relecture 1 : quand la commande refuse d'agir (base avec de vraies familles, production), les comptes de démonstration
restés avec les valeurs fixes sont quand même bloqués, et le message donne la commande pour les supprimer.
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

    def test_la_demonstration_utilise_la_liste_des_instruments(self):
        from core.instruments import DEFAULT_INSTRUMENTS
        from core.models import Instrument

        run()
        self.assertEqual(list(Instrument.objects.values_list("name", flat=True)), list(DEFAULT_INSTRUMENTS))
        used = set(Booking.objects.values_list("instrument", flat=True))
        self.assertTrue(used)
        self.assertLessEqual(used, set(DEFAULT_INSTRUMENTS))  # rendez-vous fictifs pris dans la liste
        self.assertEqual(set(Booking.objects.values_list("class_name", flat=True)), {""})  # plus de classe
        run()  # relance : rien en double
        self.assertEqual(Instrument.objects.count(), len(DEFAULT_INSTRUMENTS))

    def test_exemple_du_proprietaire_des_durees_differentes(self):
        """Un professeur fictif reprend l'exemple : le mardi, 9:00-12:00 en 15 minutes et 14:00-16:00 en 1 heure."""
        import datetime as dt

        from core.models import Teacher, WeeklyAvailability
        from core.services import availability

        run()
        teacher = Teacher.objects.get(display_name="Inès Lambert")
        self.assertEqual(teacher.default_duration, 30)
        tuesday = {
            (rule.start_time, rule.end_time): rule.duration
            for rule in WeeklyAvailability.objects.filter(teacher=teacher, weekday=1)
        }
        self.assertEqual(tuesday, {(dt.time(9), dt.time(12)): 15, (dt.time(14), dt.time(16)): 60})
        day = next_weekday(1).date() + dt.timedelta(days=21)
        blocks = availability.blocks_by_day(teacher, day, day)[day]
        self.assertEqual([block.minutes for block in blocks], [15, 60])

    def test_adresses_de_notification_sans_accent(self):
        """Un vrai serveur d'e-mails refuse un accent avant l'arobase : « Inès Lambert » reçoit sur ines@demo.invalid."""
        from core.models import SiteSettings, Teacher

        run()
        addresses = dict(Teacher.objects.values_list("display_name", "notification_email"))
        self.assertEqual(addresses["Inès Lambert"], "ines@demo.invalid")
        for name, address in addresses.items():
            with self.subTest(name=name):
                self.assertTrue(address.isascii(), address)
                self.assertTrue(address.endswith("@demo.invalid"), address)
        # La démonstration ne règle rien de l'ancien lien avec Outlook (retiré).
        site = SiteSettings.load()
        self.assertEqual(
            (site.outlook_feed_enabled, site.outlook_invitations_enabled, site.outlook_student_names),
            (False, False, False),
        )

    @override_settings(RESCO_ENV="production")
    def test_interdite_en_production(self):
        with self.assertRaisesMessage(CommandError, "interdite en production"):
            run()
        self.assertFalse(StaffUser.objects.exists())

    def test_production_bloque_les_comptes_au_mot_de_passe_public(self):
        run()  # comptes créés avec les valeurs fixes (base de recette devenue production, par exemple)
        real = StaffUser.objects.create_user(email="camille.durand@ville.fr", password="x" * 12, full_name="Camille")
        with override_settings(RESCO_ENV="production"):
            with self.assertRaises(CommandError) as caught:
                run()
        message = str(caught.exception)
        self.assertIn("interdite en production", message)
        self.assertIn("bloqués", message)
        self.assertIn("seed_demo --retirer-comptes", message)
        admin = StaffUser.objects.get(email="admin@demo.invalid")
        self.assertFalse(admin.has_usable_password())
        self.assertEqual(admin.totp_secret, "")
        real.refresh_from_db()
        self.assertTrue(real.check_password("x" * 12))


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
        # En recette, la commande se lance sur le serveur par resco-manage (qui exige root) : forme donnée aussi.
        self.assertIn("sur le serveur : sudo resco-manage seed_demo --retirer-comptes", output)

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
        self.assertIn("sudo resco-manage seed_demo --retirer-comptes, puis sudo resco-manage seed_demo", again)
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

    def test_copie_de_la_production_bloque_les_anciens_comptes(self):
        # Recette préparée avec une version précédente (valeurs fixes), puis remplie d'une copie de la production.
        with override_settings(RESCO_ENV="dev"):
            run()
        StaffUser.objects.create_user(
            email="loadagent03@demo.invalid", password=DEMO_PASSWORD, full_name="Agent de charge"
        )
        real = StaffUser.objects.create_user(
            email="anne-sophie.o-connor@ville-montlucon.fr",
            password="Mot-de-passe-2026",
            full_name="Anne-Sophie O'Connor",
        )
        admin = StaffUser.objects.get(email="admin@demo.invalid")
        session_hash = admin.get_session_auth_hash()
        teacher = make_teacher()
        booking = make_booking(teacher, next_weekday(1), email="jean-francois.o'neil@orange.fr")
        bookings = Booking.objects.count()
        with self.assertRaises(CommandError) as caught:
            run()
        message = str(caught.exception)
        self.assertIn("rendez-vous de vraies familles", message)
        self.assertIn("admin@demo.invalid", message)
        self.assertIn("loadagent03@demo.invalid", message)
        self.assertIn("seed_demo --retirer-comptes", message)
        self.assertNotIn("Rien n'a été modifié", message)
        for user in StaffUser.objects.filter(email__endswith="@demo.invalid"):
            self.assertFalse(user.check_password(DEMO_PASSWORD), user.email)
            self.assertFalse(user.has_usable_password(), user.email)
            self.assertEqual(user.totp_secret, "", user.email)
            self.assertFalse(user.has_mfa, user.email)
        admin.refresh_from_db()
        self.assertNotEqual(admin.get_session_auth_hash(), session_hash)  # sessions ouvertes fermées
        # Rien d'autre n'a bougé : vrai compte, rendez-vous.
        real.refresh_from_db()
        self.assertTrue(real.check_password("Mot-de-passe-2026"))
        self.assertEqual(Booking.objects.count(), bookings)
        self.assertTrue(Booking.objects.filter(pk=booking.pk).exists())
        # Base vidée de ses vraies familles : la relance redonne des valeurs (aléatoires) aux comptes bloqués.
        Booking.objects.exclude(email__endswith=".invalid").delete()
        output = run()
        password = output.split("Mot de passe : ")[1].split()[0]
        admin.refresh_from_db()
        self.assertTrue(admin.check_password(password))
        self.assertNotEqual(password, DEMO_PASSWORD)
        self.assertTrue(admin.has_mfa)

    def test_copie_de_la_production_comptes_aleatoires_signales(self):
        output = run()
        password = output.split("Mot de passe : ")[1].split()[0]
        make_booking(make_teacher(), next_weekday(1), email="marie-helene.d-almeida@laposte.net")
        with self.assertRaises(CommandError) as caught:
            run()
        message = str(caught.exception)
        self.assertIn("Rien n'a été modifié", message)
        self.assertIn("seed_demo --retirer-comptes", message)
        self.assertNotIn("bloqués", message)
        self.assertTrue(StaffUser.objects.get(email="admin@demo.invalid").check_password(password))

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
