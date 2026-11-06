"""Export CSV : BOM, séparateur, virgule décimale, dates, protection contre l'injection de formule, en-têtes HTTP."""

import datetime as dt

from django.test import SimpleTestCase

from core import timeutils
from reports import csvutil
from reports.tables import DAY, HOURS, INT, PERCENT, TEXT, Column, Table
from reports.tests.helpers import ReportsTestCase, at, book, csv_lines


class CsvBytesTests(SimpleTestCase):
    def test_bom_et_point_virgule(self):
        data = csvutil.csv_bytes(["A", "B"], [["x", "y"]])
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(data.decode("utf-8-sig"), "A;B\r\nx;y\r\n")

    def test_accents(self):
        data = csvutil.csv_bytes(["Élève"], [["Flûte — été"]])
        self.assertIn("Flûte — été".encode(), data)

    def test_virgule_decimale_et_nombres(self):
        text = csvutil.csv_bytes(["n"], [[1], [2.5], [-3], [0.0]]).decode("utf-8-sig")
        self.assertEqual(text, "n\r\n1\r\n2,5\r\n-3\r\n0,0\r\n")  # les nombres négatifs ne sont pas préfixés

    def test_valeurs_vides_et_booleens(self):
        text = csvutil.csv_bytes(["a", "b", "c"], [[None, True, False]]).decode("utf-8-sig")
        self.assertEqual(text, "a;b;c\r\n;oui;non\r\n")

    def test_dates_au_format_francais(self):
        row = [dt.date(2026, 3, 5), dt.datetime(2026, 3, 5, 14, 30), dt.time(9, 5)]
        text = csvutil.csv_bytes(["d", "h", "t"], [row]).decode("utf-8-sig")
        self.assertEqual(text, "d;h;t\r\n05/03/2026;05/03/2026 14:30;09:05\r\n")

    def test_un_instant_est_toujours_affiche_a_l_heure_de_paris(self):
        winter = dt.datetime(2026, 1, 15, 22, 30, tzinfo=dt.timezone.utc)  # 23 h 30 à Paris
        summer = dt.datetime(2026, 7, 15, 22, 30, tzinfo=dt.timezone.utc)  # 0 h 30 le lendemain
        text = csvutil.csv_bytes(["h"], [[winter], [summer]]).decode("utf-8-sig")
        self.assertEqual(text, "h\r\n15/01/2026 23:30\r\n16/07/2026 00:30\r\n")

    def test_protection_contre_l_injection_de_formule(self):
        dangerous_texts = (
            "=1+1", "+33612345678", "-2+3", "@SUM(A1)", "\tcmd", "\rcmd", '=HYPERLINK("http://x","clic")'
        )
        for dangerous in dangerous_texts:
            text = csvutil.csv_bytes(["h"], [[dangerous]]).decode("utf-8-sig")
            row = text.split("\r\n", 1)[1]
            self.assertTrue(row.lstrip('"').startswith("'" + dangerous[0]), (dangerous, row))
        self.assertEqual(csvutil.safe_text("normal"), "normal")
        self.assertEqual(csvutil.safe_text("a=b"), "a=b")  # seul le premier caractère compte

    def test_les_en_tetes_sont_aussi_proteges(self):
        text = csvutil.csv_bytes(["=cmd"], []).decode("utf-8-sig")
        self.assertEqual(text, "'=cmd\r\n")

    def test_guillemets_separateurs_et_retours_a_la_ligne(self):
        text = csvutil.csv_bytes(["h"], [['a;b'], ['dit "oui"'], ["deux\nlignes"]]).decode("utf-8-sig")
        self.assertEqual(text, 'h\r\n"a;b"\r\n"dit ""oui"""\r\n"deux\nlignes"\r\n')

    def test_nom_de_fichier(self):
        self.assertEqual(
            csvutil.file_name("rendevo", "par-professeur", "du-2026-03-01", "export-2026-10-15"),
            "rendevo_par-professeur_du-2026-03-01_export-2026-10-15.csv",
        )
        self.assertEqual(csvutil.file_name("Éléments à tester/../x"), "elements-a-testerx.csv")
        self.assertEqual(csvutil.file_name("a", extension="zip"), "a.zip")

    def test_en_tete_content_disposition(self):
        response = csvutil.csv_response(["a"], [], "rapport.csv")
        self.assertEqual(response["Content-Disposition"], 'attachment; filename="rapport.csv"')
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertEqual(response["Cache-Control"], "no-store")
        # Un nom non ASCII est encodé correctement et ne peut pas injecter d'en-tête.
        response = csvutil.attachment(b"", "été\r\nX-Evil: 1.csv", "text/csv")
        self.assertNotIn("\r", response["Content-Disposition"])
        self.assertNotIn("\n", response["Content-Disposition"])


class TableCsvTests(SimpleTestCase):
    def table(self):
        columns = [
            Column("label", "Jour", DAY),
            Column("n", "Rendez-vous", INT, bar=True),
            Column("h", "Durée totale (h)", HOURS),
            Column("rate", "Taux de présence", PERCENT),
        ]
        rows = [
            {"label": dt.date(2026, 3, 3), "n": 3, "h": 1.5, "rate": 66.666},
            {"label": dt.date(2026, 3, 4), "n": 0, "h": 0.0, "rate": None},
        ]
        total = {"label": "Total", "n": 3, "h": 1.5, "rate": 66.666}
        return Table("Test", columns, rows, total)

    def test_en_tetes_francais_et_unites(self):
        self.assertEqual(self.table().csv_header(), ["Jour", "Rendez-vous", "Durée totale (h)", "Taux de présence (%)"])

    def test_lignes_et_total(self):
        rows = self.table().csv_rows()
        self.assertEqual(rows[0], ["03/03/2026", 3, 1.5, 66.7])
        self.assertEqual(rows[1], ["04/03/2026", 0, 0.0, ""])  # taux non calculable : cellule vide
        self.assertEqual(rows[2], ["Total", 3, 1.5, 66.7])

    def test_affichage_a_la_francaise(self):
        shown = self.table().display_rows()
        self.assertEqual([cell.text for cell in shown[0]], ["mardi 3 mars 2026", "3", "1,50", "66,7 %"])
        self.assertTrue(shown[1][3].empty)
        self.assertEqual(shown[0][1].bar_width, "100.0")
        self.assertEqual(shown[1][1].bar_width, "0.0")

    def test_barres_proportionnelles(self):
        table = Table("T", [Column("l", "L", TEXT), Column("n", "N", INT, bar=True)],
                      [{"l": "a", "n": 50}, {"l": "b", "n": 100}, {"l": "c", "n": 0}])
        self.assertEqual([row[1].bar_width for row in table.display_rows()], ["50.0", "100.0", "0.0"])

    def test_barres_d_un_pourcentage_sur_une_echelle_de_100(self):
        table = Table("T", [Column("l", "L", TEXT), Column("p", "P", PERCENT, bar=True)],
                      [{"l": "a", "p": 25.0}, {"l": "b", "p": None}], bar_max=100)
        shown = table.display_rows()
        self.assertEqual(shown[0][1].bar_width, "25.0")
        self.assertIsNone(shown[1][1].bar_width)

    def test_grands_nombres(self):
        table = Table("T", [Column("l", "L", TEXT), Column("n", "N", INT)], [{"l": "a", "n": 1234567}])
        self.assertEqual(table.display_rows()[0][1].text, "1 234 567")


class CsvDonneesSaisiesTests(ReportsTestCase):
    """Les textes saisis par les familles ou les administrateurs ne peuvent pas devenir des formules."""

    def test_instrument_commencant_par_un_signe_egal(self):
        book(self.alice, "2026-03-17", "14:00", instrument='=HYPERLINK("http://pirate.example","x")')
        lines = csv_lines(self.report_csv("instruments"))
        labels = [line[0] for line in lines]
        self.assertIn("'=HYPERLINK(\"http://pirate.example\",\"x\")", labels)
        self.assertNotIn('=HYPERLINK("http://pirate.example","x")', labels)

    def test_nom_de_professeur_commencant_par_un_plus(self):
        self.bruno.display_name = "+cmd|' /C calc'!A0"
        self.bruno.save()
        text = self.report_csv("professeurs").content.decode("utf-8-sig")
        self.assertIn("'+cmd", text)

    def test_instrument_commencant_par_un_arobase(self):
        # Ancien instrument saisi librement (avant la liste) : la protection contre les formules s'applique.
        book(self.alice, "2026-03-17", "14:00", instrument="@SUM(1+1)")
        labels = [line[0] for line in csv_lines(self.report_csv("instruments"))]
        self.assertIn("'@SUM(1+1)", labels)

    def test_le_filtre_du_generateur_sert_aussi_de_titre_sans_danger(self):
        book(self.alice, "2026-03-17", "14:00", instrument="-1+1")
        response = self.get("builder_csv", dim1="instrument", mesure="count", periode="custom", du="2026-03-01",
                            au="2026-04-30", tri="dimension", sens="asc")
        self.assertIn("'-1+1", [line[0] for line in csv_lines(response)])

    def test_jour_de_paris_dans_le_csv(self):
        lines = csv_lines(self.report_csv("periode", par="day", du="2026-03-29", au="2026-03-29"))
        self.assertEqual(lines[1], ["29/03/2026", "1", "0", "0", "0", "1", "0,5", "0,0"])
        self.assertEqual(at("2026-03-29", "00:30").astimezone(dt.timezone.utc).day, 28)  # le piège évité
        self.assertEqual(timeutils.to_local(at("2026-03-29", "00:30")).day, 29)
