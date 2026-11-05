"""Commande « manage.py export_data » : formats, droits sur le dossier et les fichiers, refus, journal."""

import io
import json
import os
import stat
import tempfile
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError

from core.models import SecurityEvent
from reports import fulldump
from reports.tests.helpers import ReportsTestCase


class ExportCommandTests(ReportsTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.target = Path(self.tmp.name) / "export"

    def run_command(self, *args):
        out = io.StringIO()
        call_command("export_data", *args, stdout=out)
        return out.getvalue()

    def mode(self, path):
        return stat.S_IMODE(os.stat(path).st_mode)

    def test_export_json(self):
        output = self.run_command("--format", "json", "--output", str(self.target))
        files = list(self.target.iterdir())
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].name.startswith("rendevo-export-complet-"))
        self.assertTrue(files[0].name.endswith(".json"))
        data = json.loads(files[0].read_text(encoding="utf-8"))
        self.assertEqual(data["format_version"], fulldump.FORMAT_VERSION)
        self.assertEqual(data["exported_by"], "ligne de commande")
        self.assertEqual(len(data["bookings"]), 12)
        self.assertTrue(data["bookings"][0]["email"].endswith("@contact.example"))
        self.assertIn("données personnelles", output)
        self.assertIn("bookings : 12", output)

    def test_droits_du_dossier_et_des_fichiers(self):
        self.run_command("--format", "json", "--output", str(self.target))
        self.assertEqual(self.mode(self.target), 0o700)
        for path in self.target.iterdir():
            self.assertEqual(self.mode(path), 0o600)

    def test_les_droits_ne_dependent_pas_du_masque_systeme(self):
        previous = os.umask(0o000)
        try:
            self.run_command("--format", "csv", "--output", str(self.target / "sous" / "dossier"))
        finally:
            os.umask(previous)
        self.assertEqual(self.mode(self.target / "sous" / "dossier"), 0o700)
        for path in (self.target / "sous" / "dossier").iterdir():
            self.assertEqual(self.mode(path), 0o600)

    def test_export_csv(self):
        self.run_command("--format", "csv", "--output", str(self.target))
        names = {path.name.split("-", 4)[4] for path in self.target.iterdir()}
        self.assertEqual(
            names,
            {"professeurs.csv", "instruments.csv", "classes.csv", "comptes-agents.csv", "horaires-hebdomadaires.csv",
             "ouvertures-et-fermetures.csv", "rendez-vous.csv", "historique.csv", "rapports-enregistres.csv",
             "parametres.csv", "LISEZMOI.txt"},
        )
        bookings = next(path for path in self.target.iterdir() if path.name.endswith("rendez-vous.csv"))
        raw = bookings.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"@contact.example", raw)

    def test_aucun_secret_dans_les_fichiers(self):
        self.admin.totp_secret = "SECRETTOTPDECOMMANDE"
        self.admin.save()
        for export_format in ("json", "csv"):
            target = self.target / export_format
            self.run_command("--format", export_format, "--output", str(target))
            for path in target.iterdir():
                text = path.read_bytes().decode("utf-8", "replace")
                self.assertNotIn("SECRETTOTPDECOMMANDE", text)
                self.assertNotIn(self.admin.password, text)

    def test_dossier_existant_trop_ouvert_refuse(self):
        self.target.mkdir(mode=0o755)
        os.chmod(self.target, 0o755)
        with self.assertRaisesMessage(CommandError, "accessible à d'autres utilisateurs"):
            self.run_command("--format", "json", "--output", str(self.target))
        self.assertEqual(list(self.target.iterdir()), [])

    def test_dossier_existant_prive_accepte(self):
        self.target.mkdir(mode=0o700)
        os.chmod(self.target, 0o700)
        self.run_command("--format", "json", "--output", str(self.target))
        self.assertEqual(len(list(self.target.iterdir())), 1)

    def test_chemin_qui_est_un_fichier(self):
        self.target.write_text("x")
        with self.assertRaisesMessage(CommandError, "n'est pas un dossier"):
            self.run_command("--format", "json", "--output", str(self.target))

    def test_un_fichier_existant_n_est_jamais_ecrase(self):
        with mock.patch.object(fulldump, "stamp", return_value="20260101-000000"):
            self.run_command("--format", "json", "--output", str(self.target))
            with self.assertRaisesMessage(CommandError, "n'est pas écrasé"):
                self.run_command("--format", "json", "--output", str(self.target))

    def test_format_et_dossier_obligatoires(self):
        with self.assertRaises(CommandError):
            self.run_command("--output", str(self.target))
        with self.assertRaises(CommandError):
            self.run_command("--format", "xml", "--output", str(self.target))
        with self.assertRaises(CommandError):
            self.run_command("--format", "json")

    def test_journal_de_securite(self):
        self.run_command("--format", "json", "--output", str(self.target))
        event = SecurityEvent.objects.get(kind="export_all")
        self.assertEqual(event.detail, {"format": "json", "via": "export_data"})
        self.assertIsNone(event.user)

    def test_dossier_impossible_a_creer(self):
        with self.assertRaisesMessage(CommandError, "Impossible de créer le dossier"):
            self.run_command("--format", "json", "--output", "/proc/interdit/export")
