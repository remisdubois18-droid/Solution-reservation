"""Export complet écrit au fil de l'eau (constat qualite-code-performance#2).

Avant : la page et la commande chargeaient tous les rendez-vous et tout l'historique en mémoire (collect), puis
fabriquaient un seul grand texte JSON indenté avant de l'envoyer d'un bloc (628 Mo de mémoire pour 78 000
rendez-vous, alors que le service entier est limité à 1 Go). Désormais la base est lue par paquets et le fichier est
écrit au fur et à mesure dans un fichier temporaire, puis envoyé par morceaux : la mémoire ne dépend plus du volume.
"""

import datetime as dt
import io
import json
import tempfile
import tracemalloc
import zipfile
from pathlib import Path
from unittest import mock

from django.core.management import call_command

from core import timeutils
from core.models import Booking, BookingEvent, DataAccessLog
from reports import fulldump
from reports.tests.helpers import url
from reports.tests.test_export_all import ExportTestCase


def many_bookings(teacher, count, start=dt.date(2025, 1, 6)):
    """`count` rendez-vous de 30 minutes sans chevauchement (dix par jour) et un événement d'historique chacun."""
    bookings = []
    for index in range(count):
        day = start + dt.timedelta(days=index // 10)
        begin = timeutils.aware(day, dt.time(8, 0)) + dt.timedelta(minutes=30 * (index % 10))
        bookings.append(
            Booking(
                teacher=teacher,
                starts_at=begin,
                ends_at=begin + dt.timedelta(minutes=30),
                status=Booking.Status.ATTENDED,
                student_last_name=f"Élève-{index} de la Fontaine-Saint-Jean",
                student_first_name="Marie-Hélène",
                instrument="Violoncelle",
                email=f"famille.{index}@exemple.fr",
                phone="06 12 34 56 78",
            )
        )
    created = Booking.objects.bulk_create(bookings, batch_size=2000)
    BookingEvent.objects.bulk_create(
        (
            BookingEvent(booking=booking, actor_type="family", action="created", changes={"note": "x" * 200})
            for booking in created
        ),
        batch_size=2000,
    )


class StreamedDownloadTests(ExportTestCase):
    def test_la_page_n_assemble_plus_l_export_en_memoire(self):
        with mock.patch.object(fulldump, "collect", side_effect=AssertionError("tout chargé en mémoire")):
            for export_format in ("json", "csv"):
                response = self.download(export_format)
                self.assertEqual(response.status_code, 200, export_format)
                self.assertTrue(response.streaming, export_format)
                self.assertEqual(response["Cache-Control"], "no-store")
                self.assertEqual(int(response["Content-Length"]), len(response.downloaded))

    def test_meme_contenu_qu_en_memoire(self):
        data, _ = self.json_export()
        expected = json.loads(fulldump.build_json(fulldump.collect(), data["exported_by"]).decode("utf-8"))
        data.pop("exported_at")
        expected.pop("exported_at")
        self.assertEqual(data, expected)
        self.assertEqual(data["counts"], {key: len(data[key]) for key, _, _ in fulldump.SECTIONS})
        archive, _ = self.zip_export()
        files = fulldump.build_csv_files(fulldump.collect())
        for name, content in files.items():
            self.assertEqual(archive.read(name), content, name)
        self.assertEqual(archive.read("LISEZMOI.txt"), fulldump.readme_bytes())

    def test_un_element_par_ligne_lisible_et_valide(self):
        _, response = self.json_export()
        lines = response.downloaded.decode("utf-8").splitlines()
        booking_lines = [line for line in lines if line.startswith('{"id": ') and '"reference": ' in line]
        self.assertEqual(len(booking_lines), 12)
        for line in booking_lines:
            json.loads(line.rstrip(","))  # chaque rendez-vous tient sur une ligne

    def test_le_fichier_temporaire_est_ferme_apres_l_envoi(self):
        opened = []
        real = tempfile.TemporaryFile

        def spy(*args, **kwargs):
            handle = real(*args, **kwargs)
            opened.append(handle)
            return handle

        with mock.patch("reports.views_export.tempfile.TemporaryFile", side_effect=spy):
            response = self.client.post(url("export_all"), {"format": "json"})
            self.assertFalse(opened[0].closed)
            b"".join(response.streaming_content)  # fin de l'envoi : le client de test ferme la réponse
        self.assertEqual(len(opened), 1)
        self.assertTrue(opened[0].closed)

    def test_erreur_pendant_l_ecriture_pas_de_fichier_tronque(self):
        opened = []
        real = tempfile.TemporaryFile

        def spy(*args, **kwargs):
            handle = real(*args, **kwargs)
            opened.append(handle)
            return handle

        self.client.raise_request_exception = False
        with (
            mock.patch("reports.views_export.tempfile.TemporaryFile", side_effect=spy),
            mock.patch.object(fulldump, "write_json", side_effect=RuntimeError("disque plein")),
        ):
            response = self.client.post(url("export_all"), {"format": "json"})
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("Content-Disposition", response)
        self.assertTrue(opened[0].closed)

    def test_journal_des_consultations_inchange(self):
        self.download("json")
        entry = DataAccessLog.objects.get(user=self.admin)
        self.assertEqual(entry.count, 12)
        self.assertEqual(sorted(entry.references), sorted(Booking.objects.values_list("reference", flat=True)))

    def test_journal_au_dela_de_500_rendez_vous(self):
        many_bookings(self.alice, 520)
        self.download("csv")
        entry = DataAccessLog.objects.get(user=self.admin)
        self.assertEqual((entry.count, entry.references), (532, []))


class MemoryTests(ExportTestCase):
    """La mémoire utilisée par l'écriture de l'export ne grandit pas avec le nombre de rendez-vous."""

    def peak(self, write):
        handle = tempfile.TemporaryFile()
        self.addCleanup(handle.close)
        tracemalloc.start()
        try:
            write(handle)
            return tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()

    def test_memoire_bornee(self):
        # La base est lue par paquets de 2 000 lignes : au plus deux paquets sont en mémoire à la fois. On compare
        # donc deux volumes qui en occupent déjà plusieurs.
        many_bookings(self.alice, 4500)
        small = {
            "json": self.peak(lambda handle: fulldump.write_json_export(handle, "essai")),
            "csv": self.peak(fulldump.write_zip_export),
        }
        many_bookings(self.bruno, 6000, start=dt.date(2018, 1, 1))
        for name, write in (
            ("json", lambda handle: fulldump.write_json_export(handle, "essai")),
            ("csv", fulldump.write_zip_export),
        ):
            large = self.peak(write)
            # Plus de deux fois plus de rendez-vous : avant, la mémoire suivait (environ 4 Mo par tranche de 1 000
            # rendez-vous) ; désormais elle reste celle de deux paquets de lignes lues dans la base.
            self.assertLess(large, 1.5 * small[name], name)


class CommandStreamingTests(ExportTestCase):
    def test_la_commande_n_assemble_plus_l_export_en_memoire(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)  # dossier, sous-dossiers et fichiers : rien ne reste dans /tmp
        folder = Path(tmp.name)
        with mock.patch.object(fulldump, "collect", side_effect=AssertionError("tout chargé en mémoire")):
            for export_format in ("json", "csv"):
                call_command("export_data", "--format", export_format, "--output", str(folder / export_format),
                             stdout=io.StringIO())
        data = json.loads(next((folder / "json").iterdir()).read_text(encoding="utf-8"))
        self.assertEqual(data["counts"]["bookings"], len(data["bookings"]))
        self.assertEqual(len(data["bookings"]), 12)
        files = fulldump.build_csv_files(fulldump.collect())
        for path in (folder / "csv").iterdir():
            name = path.name.split("-", 4)[4]
            expected = fulldump.readme_bytes() if name == "LISEZMOI.txt" else files[name]
            self.assertEqual(path.read_bytes(), expected, name)


class ZipWithoutMemoryTests(ExportTestCase):
    def test_archive_lisible_par_un_outil_standard(self):
        handle = io.BytesIO()
        fulldump.write_zip_export(handle)
        archive = zipfile.ZipFile(io.BytesIO(handle.getvalue()))
        self.assertIsNone(archive.testzip())
        self.assertIn("rendez-vous.csv", archive.namelist())
