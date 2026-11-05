"""Préparation du test de charge (loadtest/prepare.py) : aucune porte d'entrée connue de tous en recette.

Suite du constat securite-exploitation#1 (audit 0.3.4) : prepare.py créait 20 comptes gestionnaires
« loadagentNN@demo.invalid » avec le mot de passe et le secret FIXES de seed_demo, y compris en recette. Désormais :
- développement et tests : valeurs fixes, inchangées ;
- recette : valeurs tirées au hasard à chaque préparation, écrites seulement dans le fichier --slots (droits 0600),
  que loadtest/run.py relit au lieu des constantes ;
- refus d'une base qui contient des rendez-vous de vraies familles, comme seed_demo.
"""

import contextlib
import importlib.util
import io
import json
import os
import stat
import tempfile
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.management import call_command
from django.test import TestCase, override_settings

from core.management.commands.seed_demo import DEMO_PASSWORD, DEMO_TOTP_SECRET
from core.models import Booking, StaffUser, WeeklyAvailability
from core.tests.factories import make_booking, make_teacher, next_weekday


def load(name):
    """Charge un script de loadtest/ (ce dossier n'est pas un paquet Python)."""
    path = Path(settings.BASE_DIR) / "loadtest" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"loadtest_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


prepare = load("prepare")
run = load("run")


class PreparationTests(TestCase):
    def setUp(self):
        call_command("seed_demo", stdout=io.StringIO())
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.slots = os.path.join(self.tmp.name, "slots.json")

    def read(self):
        return json.loads(Path(self.slots).read_text())

    def agents(self):
        return StaffUser.objects.filter(email__startswith="loadagent")

    def test_developpement_valeurs_fixes(self):
        self.assertGreater(prepare.prepare(self.slots), 0)
        data = self.read()
        self.assertEqual(data["agents"]["mot_de_passe"], DEMO_PASSWORD)
        self.assertEqual(data["agents"]["secret_totp"], DEMO_TOTP_SECRET)
        self.assertEqual(self.agents().count(), 20)
        agent = self.agents().first()
        self.assertTrue(agent.check_password(DEMO_PASSWORD))
        self.assertEqual(agent.totp_secret, DEMO_TOTP_SECRET)
        # run.py relit le fichier : créneaux, adresses, mot de passe et secret.
        slots, emails, password, secret = run.read_slots(self.slots)
        self.assertEqual(len(slots), len(data["creneaux"]))
        self.assertEqual(emails[0], "loadagent00@demo.invalid")
        self.assertEqual((password, secret), (DEMO_PASSWORD, DEMO_TOTP_SECRET))

    @override_settings(RESCO_ENV="recette")
    def test_recette_valeurs_tirees_au_hasard_a_chaque_preparation(self):
        prepare.prepare(self.slots)
        first = self.read()["agents"]
        self.assertNotEqual(first["mot_de_passe"], DEMO_PASSWORD)
        self.assertNotEqual(first["secret_totp"], DEMO_TOTP_SECRET)
        self.assertEqual(stat.S_IMODE(os.stat(self.slots).st_mode), 0o600)
        for agent in self.agents():
            self.assertTrue(agent.check_password(first["mot_de_passe"]))
            self.assertFalse(agent.check_password(DEMO_PASSWORD))
            self.assertEqual(agent.totp_secret, first["secret_totp"])
        slots, emails, password, secret = run.read_slots(self.slots)
        self.assertEqual((password, secret), (first["mot_de_passe"], first["secret_totp"]))
        self.assertEqual(len(emails), 20)
        # Nouvelle préparation : nouvelles valeurs, les anciennes ne servent plus.
        prepare.prepare(self.slots)
        second = self.read()["agents"]
        self.assertNotEqual(second["mot_de_passe"], first["mot_de_passe"])
        self.assertNotEqual(second["secret_totp"], first["secret_totp"])
        agent = self.agents().get(email="loadagent07@demo.invalid")
        self.assertFalse(agent.check_password(first["mot_de_passe"]))
        self.assertTrue(agent.check_password(second["mot_de_passe"]))

    @override_settings(RESCO_ENV="recette")
    def test_recette_message_donne_la_commande_du_serveur(self):
        """La préparation se fait sur le serveur de recette : resco-manage (qui exige root) est cité avec sudo."""
        output = io.StringIO()
        with mock.patch("sys.argv", ["prepare.py", "--slots", self.slots]), contextlib.redirect_stdout(output):
            prepare.main()
        self.assertIn("(sur le serveur : sudo resco-manage seed_demo --retirer-comptes)", output.getvalue())

    @override_settings(RESCO_ENV="recette")
    def test_recette_refuse_une_base_avec_de_vraies_familles(self):
        make_booking(make_teacher(), next_weekday(0), email="parent.reel@gmail.com")
        before = WeeklyAvailability.objects.count()
        with self.assertRaises(prepare.Refused) as refused:
            prepare.prepare(self.slots)
        message = str(refused.exception)
        self.assertIn("rendez-vous de vraies familles", message)
        self.assertIn("seed_demo --retirer-comptes", message)
        self.assertFalse(self.agents().exists())
        self.assertEqual(WeeklyAvailability.objects.count(), before)
        self.assertFalse(os.path.exists(self.slots))
        # Comme seed_demo : les comptes de démonstration restés avec les valeurs fixes sont bloqués.
        admin = StaffUser.objects.get(email="admin@demo.invalid")
        self.assertFalse(admin.has_usable_password())
        self.assertTrue(Booking.objects.filter(email="parent.reel@gmail.com").exists())

    def test_developpement_accepte_toute_base(self):
        make_booking(make_teacher(), next_weekday(0), email="parent.reel@gmail.com")
        self.assertGreater(prepare.prepare(self.slots), 0)

    @override_settings(RESCO_ENV="production")
    def test_interdit_en_production(self):
        with self.assertRaisesMessage(prepare.Refused, "Interdit en production"):
            prepare.prepare(self.slots)
        self.assertFalse(self.agents().exists())

    def test_ancien_fichier_de_creneaux_toujours_lu(self):
        Path(self.slots).write_text(json.dumps([{"teacher": 1, "iso": "2035-03-05T09:00", "day": "2035-03-05"}]))
        slots, emails, password, secret = run.read_slots(self.slots)
        self.assertEqual(len(slots), 1)
        self.assertEqual((password, secret), (DEMO_PASSWORD, DEMO_TOTP_SECRET))
        self.assertEqual(len(emails), 20)
