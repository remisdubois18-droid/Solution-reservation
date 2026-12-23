"""Commande « manage.py export_data » : formats, droits sur le dossier et les fichiers, refus, journal, pannes."""

import errno
import io
import json
import os
import signal
import stat
import tempfile
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError

from core.models import Booking, BookingEvent, SecurityEvent
from reports import csvutil, fulldump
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
             "creneaux-personnels.csv", "categories-agenda.csv", "abonnements-outlook.csv", "profils-de-droits.csv",
             "textes-du-site.csv", "adresses-bloquees.csv", "demandes-des-familles.csv", "demandes-rgpd-traitees.csv",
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
            (path,) = self.target.iterdir()
            before = path.read_bytes()
            with self.assertRaisesMessage(CommandError, "n'est pas écrasé"):
                self.run_command("--format", "json", "--output", str(self.target))
        # Le premier export reste intact et le second ne laisse rien derrière lui.
        self.assertEqual(list(self.target.iterdir()), [path])
        self.assertEqual(path.read_bytes(), before)

    def test_un_fichier_csv_existant_n_est_jamais_ecrase(self):
        with mock.patch.object(fulldump, "stamp", return_value="20260101-000000"):
            self.run_command("--format", "csv", "--output", str(self.target))
            before = {path: path.read_bytes() for path in self.target.iterdir()}
            with self.assertRaisesMessage(CommandError, "n'est pas écrasé"):
                self.run_command("--format", "csv", "--output", str(self.target))
        self.assertEqual({path: path.read_bytes() for path in self.target.iterdir()}, before)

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


class ExportCommandFailureTests(ReportsTestCase):
    """Tout ou rien : une panne pendant l'écriture ne laisse aucun fichier d'export, tronqué ou non.

    Avant, la commande écrivait directement sous le nom définitif, au fil de la lecture de la base : une base qui
    redémarre au milieu de l'historique laissait un JSON coupé, ou des CSV en partie seulement (le CSV coupé restant
    lisible, donc trompeur), et la commande s'arrêtait sur une trace Python en anglais.
    """

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.target = Path(self.tmp.name) / "export"
        self.assertGreaterEqual(BookingEvent.objects.count(), 2)

    def run_command(self, *args):
        out = io.StringIO()
        call_command("export_data", *args, stdout=out)
        return out.getvalue()

    def everything_in_target(self):
        """Tous les fichiers du dossier, fichiers cachés compris."""
        return sorted(path.name for path in self.target.iterdir())

    def failing_rows(self, error, model=BookingEvent, after=1):
        """La lecture des lignes de `model` échoue après `after` lignes (comme une base qui redémarre)."""
        real = fulldump._rows

        def rows(queryset, fields):
            for index, row in enumerate(real(queryset, fields)):
                if queryset.model is model and index == after:
                    raise error
                yield row

        return mock.patch.object(fulldump, "_rows", rows)

    def test_panne_de_la_base_au_milieu_de_l_historique(self):
        lost = OperationalError("server closed the connection unexpectedly\n\tThis probably means the server...")
        for export_format in ("json", "csv"):
            with self.subTest(export_format), self.failing_rows(lost):
                with self.assertRaises(CommandError) as raised:
                    self.run_command("--format", export_format, "--output", str(self.target))
                message = str(raised.exception)
                self.assertIn("L'export n'a pas abouti", message)
                self.assertIn("base de données", message)
                self.assertIn("(server closed the connection unexpectedly)", message)
                self.assertIn("Aucun fichier de cet export n'a été gardé", message)
                self.assertIn("relancez la commande", message)
                self.assertNotIn("This probably means", message)
                self.assertEqual(self.everything_in_target(), [])
        # La demande reste inscrite au journal de sécurité, même si l'écriture a échoué.
        self.assertEqual(SecurityEvent.objects.filter(kind="export_all").count(), 2)

    def test_base_qui_ne_repond_pas_des_le_lancement(self):
        """La base ne répond pas au lancement (premier accès : le journal de sécurité) : message en français qui dit
        quoi faire, aucun fichier écrit, et le dossier que la commande venait de créer est retiré."""
        refused = OperationalError('connection failed: connection to server at "127.0.0.1", port 5432 failed: '
                                   "Connection refused\n\tIs the server running on that host?")
        existing = Path(self.tmp.name) / "deja-la"
        existing.mkdir(mode=0o700)
        for target, created in ((self.target, True), (existing, False)):
            with self.subTest(target=target.name):
                with mock.patch.object(SecurityEvent.objects, "create", side_effect=refused):
                    with self.assertRaises(CommandError) as raised:
                        self.run_command("--format", "json", "--output", str(target))
                message = str(raised.exception)
                self.assertTrue(message.startswith("L'export n'a pas commencé"), message)
                self.assertIn("la base de données ne répond pas", message)
                self.assertIn("Connection refused).", message)
                self.assertIn("Aucun fichier n'a été écrit", message)
                self.assertIn("puis relancez la commande", message)
                self.assertNotIn("Is the server running", message)
                if created:
                    self.assertFalse(target.exists())
                else:
                    self.assertEqual(sorted(target.iterdir()), [])
        self.assertFalse(SecurityEvent.objects.filter(kind="export_all").exists())

    def test_disque_plein(self):
        real = csvutil.write_csv
        calls = []

        def write_csv(handle, header, rows):
            calls.append(header)
            if len(calls) == 3:
                handle.write(b"debut du fichier")
                raise OSError(errno.ENOSPC, "No space left on device")
            real(handle, header, rows)

        with mock.patch.object(csvutil, "write_csv", write_csv):
            with self.assertRaises(CommandError) as raised:
                self.run_command("--format", "csv", "--output", str(self.target))
        message = str(raised.exception)
        self.assertIn(f"impossible d'écrire dans le dossier {self.target} (No space left on device)", message)
        self.assertIn("Aucun fichier de cet export n'a été gardé", message)
        self.assertIn("Libérez de la place sur le disque ou choisissez un autre dossier", message)
        self.assertEqual(self.everything_in_target(), [])

    def test_interruption_au_clavier(self):
        with self.failing_rows(KeyboardInterrupt(), model=Booking, after=3):
            with self.assertRaises(CommandError) as raised:
                self.run_command("--format", "json", "--output", str(self.target))
        self.assertEqual(
            str(raised.exception),
            "L'export a été interrompu. Aucun fichier de cet export n'a été gardé. "
            "Relancez la commande pour faire un nouvel export.",
        )
        self.assertEqual(self.everything_in_target(), [])

    def test_erreur_inattendue(self):
        with self.failing_rows(ValueError("valeur inattendue")):
            with self.assertRaises(CommandError) as raised:
                self.run_command("--format", "json", "--output", str(self.target))
        message = str(raised.exception)
        self.assertIn("L'export n'a pas abouti (ValueError\u00a0: valeur inattendue).", message)
        self.assertIn("ajoutez --traceback", message)
        self.assertIsInstance(raised.exception.__cause__, ValueError)  # détail technique gardé pour --traceback
        self.assertEqual(self.everything_in_target(), [])

    def test_noms_provisoires_caches_pendant_l_ecriture(self):
        seen = {}
        real = fulldump._rows
        target = None

        def rows(queryset, fields):
            seen[queryset.model] = sorted(os.listdir(target))
            yield from real(queryset, fields)

        for export_format in ("json", "csv"):
            seen.clear()
            target = self.target / export_format
            with mock.patch.object(fulldump, "_rows", rows):
                output = self.run_command("--format", export_format, "--output", str(target))
            # Pendant l'écriture de l'historique (la fin de l'export), les fichiers ne portent qu'un nom provisoire
            # caché, que les outils de copie excluent ; même les fichiers CSV déjà complets.
            during = seen[BookingEvent]
            self.assertTrue(during, export_format)
            for name in during:
                self.assertTrue(name.startswith(".en-cours-rendevo-export"), name)
            # À la fin, tous les fichiers ont leur nom définitif et aucun nom provisoire ne reste.
            final = sorted(os.listdir(target))
            self.assertEqual(len(final), 1 if export_format == "json" else 19)  # format_version 3
            for name in final:
                self.assertTrue(name.startswith("rendevo-export-"), name)
                self.assertEqual(stat.S_IMODE(os.stat(target / name).st_mode), 0o600)
                self.assertIn(str(target / name), output)
            self.assertEqual(len(during), 1 if export_format == "json" else 8)

    def test_systeme_de_fichiers_sans_liens_physiques(self):
        with mock.patch("reports.management.commands.export_data.os.link", side_effect=OSError(errno.EPERM, "x")):
            self.run_command("--format", "csv", "--output", str(self.target))
        names = self.everything_in_target()
        self.assertEqual(len(names), 19)  # 17 fichiers CSV, paramètres compris, et LISEZMOI (format_version 3)
        self.assertTrue(all(name.startswith("rendevo-export-") for name in names))

    def test_fichiers_impossibles_a_supprimer_signales(self):
        real_unlink = os.unlink

        def unlink(path, *args, **kwargs):
            if Path(path).name.startswith(".en-cours-") and Path(path).name.endswith("professeurs.csv"):
                raise PermissionError(errno.EACCES, "Permission denied")
            return real_unlink(path, *args, **kwargs)

        lost = OperationalError("server closed the connection unexpectedly")
        with self.failing_rows(lost), mock.patch("reports.management.commands.export_data.os.unlink", unlink):
            with self.assertRaises(CommandError) as raised:
                self.run_command("--format", "csv", "--output", str(self.target))
        message = str(raised.exception)
        (left,) = self.everything_in_target()
        self.assertTrue(left.startswith(".en-cours-") and left.endswith("professeurs.csv"))
        self.assertIn("supprimez-les à la main", message)
        self.assertIn(str(self.target / left), message)
        self.assertNotIn("Aucun fichier de cet export n'a été gardé", message)

    def test_fichiers_d_un_export_interrompu_signales_et_gardes(self):
        self.target.mkdir(mode=0o700)
        os.chmod(self.target, 0o700)
        leftover = self.target / ".en-cours-rendevo-export-complet-20260101-000000.json"
        leftover.write_bytes(b'{"format": "resco-export"')
        output = self.run_command("--format", "json", "--output", str(self.target))
        self.assertIn("n'est pas allé jusqu'au bout", output)
        self.assertIn(f"  {leftover}", output)
        self.assertIn("supprimez-les", output)
        self.assertTrue(leftover.exists())  # la personne décide : un autre export est peut-être en cours
        self.assertEqual(len(self.everything_in_target()), 2)

    def test_pas_d_avertissement_sans_fichier_inacheve(self):
        output = self.run_command("--format", "json", "--output", str(self.target))
        self.assertNotIn("jusqu'au bout", output)

    def test_export_concurrent_sous_le_meme_nom(self):
        self.target.mkdir(mode=0o700)
        os.chmod(self.target, 0o700)
        other = self.target / ".en-cours-rendevo-export-complet-20260101-000000.json"
        other.write_bytes(b"export de l'autre commande")
        with mock.patch.object(fulldump, "stamp", return_value="20260101-000000"):
            with self.assertRaisesMessage(CommandError, "déjà en cours d'écriture"):
                self.run_command("--format", "json", "--output", str(self.target))
        self.assertEqual(other.read_bytes(), b"export de l'autre commande")  # pas supprimé : il n'est pas à nous
        self.assertEqual(self.everything_in_target(), [other.name])

    def signal_handler(self, number, handler):
        """Pose `handler` pour le signal le temps du test (le réglage d'avant est remis à la fin)."""
        self.addCleanup(signal.signal, number, signal.signal(number, handler))

    def test_arret_demande_ou_fenetre_ssh_fermee(self):
        real = fulldump._rows
        for number in (signal.SIGTERM, signal.SIGHUP):
            self.signal_handler(number, signal.SIG_DFL)
            seen = []

            def rows(queryset, fields, number=number, seen=seen):
                if queryset.model is BookingEvent:
                    handler = signal.getsignal(number)
                    seen.append(handler)
                    # Ce que ferait le système en recevant le signal ; jamais le comportement par défaut, qui arrêterait
                    # net le processus (et les tests).
                    self.assertTrue(callable(handler))
                    handler(number, None)
                yield from real(queryset, fields)

            with self.subTest(signal.Signals(number).name), mock.patch.object(fulldump, "_rows", rows):
                with self.assertRaisesMessage(CommandError, "L'export a été interrompu. Aucun fichier de cet export"):
                    self.run_command("--format", "csv", "--output", str(self.target))
                self.assertEqual(len(seen), 1)
                self.assertEqual(self.everything_in_target(), [])
                self.assertEqual(signal.getsignal(number), signal.SIG_DFL)  # réglage d'avant remis

    def test_nohup_respecte(self):
        # Lancée avec nohup, la commande doit continuer même si la fenêtre SSH se ferme : SIGHUP reste ignoré.
        self.signal_handler(signal.SIGHUP, signal.SIG_IGN)
        seen = []
        real = fulldump._rows

        def rows(queryset, fields):
            seen.append(signal.getsignal(signal.SIGHUP))
            yield from real(queryset, fields)

        with mock.patch.object(fulldump, "_rows", rows):
            self.run_command("--format", "json", "--output", str(self.target))
        self.assertEqual(set(seen), {signal.SIG_IGN})
        self.assertEqual(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)
        self.assertEqual(len(self.everything_in_target()), 1)
