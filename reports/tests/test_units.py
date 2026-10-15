"""Petites fonctions pures : périodes prédéfinies, libellés, tri, tableaux."""

import datetime as dt

from django.test import SimpleTestCase

from reports import dimensions, periods, queries
from reports.tables import INT, TEXT, Column, ReportResult, Table, format_decimal, format_int, percent


def day(text):
    return dt.date.fromisoformat(text)


class PeriodsTests(SimpleTestCase):
    def check(self, preset, today, expected_first, expected_last):
        self.assertEqual(periods.preset_range(preset, day(today)), (day(expected_first), day(expected_last)))

    def test_trente_derniers_jours_aujourd_hui_compris(self):
        first, last = periods.preset_range("last_30_days", day("2026-10-15"))
        self.assertEqual((first, last), (day("2026-09-16"), day("2026-10-15")))
        self.assertEqual((last - first).days + 1, 30)

    def test_mois_en_cours(self):
        self.check("current_month", "2026-02-10", "2026-02-01", "2026-02-28")
        self.check("current_month", "2028-02-10", "2028-02-01", "2028-02-29")  # année bissextile
        self.check("current_month", "2026-12-31", "2026-12-01", "2026-12-31")

    def test_annee_civile(self):
        self.check("current_year", "2026-06-01", "2026-01-01", "2026-12-31")

    def test_annee_scolaire(self):
        self.check("school_year", "2026-10-15", "2026-09-01", "2027-08-31")
        self.check("school_year", "2027-03-01", "2026-09-01", "2027-08-31")
        self.check("school_year", "2026-08-31", "2025-09-01", "2026-08-31")
        self.check("school_year", "2026-09-01", "2026-09-01", "2027-08-31")

    def test_periode_inconnue(self):
        with self.assertRaises(KeyError):
            periods.preset_range("jamais", day("2026-01-01"))


class PeriodStartsTests(SimpleTestCase):
    def test_jours(self):
        days = queries.period_starts("day", day("2026-12-30"), day("2027-01-02"))
        self.assertEqual(days, [day("2026-12-30"), day("2026-12-31"), day("2027-01-01"), day("2027-01-02")])

    def test_semaines_commencent_le_lundi(self):
        starts = queries.period_starts("week", day("2026-03-04"), day("2026-03-17"))  # mercredi -> mardi suivant
        self.assertEqual(starts, [day("2026-03-02"), day("2026-03-09"), day("2026-03-16")])

    def test_mois_a_cheval_sur_deux_annees(self):
        starts = queries.period_starts("month", day("2026-11-20"), day("2027-02-03"))
        self.assertEqual(starts, [day("2026-11-01"), day("2026-12-01"), day("2027-01-01"), day("2027-02-01")])

    def test_un_seul_jour(self):
        self.assertEqual(queries.period_starts("month", day("2026-05-31"), day("2026-05-31")), [day("2026-05-01")])


class LibellesTests(SimpleTestCase):
    def test_semaine_iso(self):
        self.assertEqual(dimensions.week_label(dt.date(2026, 3, 2)), "Semaine 10 (du 02/03/2026 au 08/03/2026)")
        # Semaine à cheval sur deux années : la semaine 1 de 2027 commence le 4 janvier, la 53 de 2026 le 28 décembre.
        self.assertEqual(dimensions.week_label(dt.date(2026, 12, 28)), "Semaine 53 (du 28/12/2026 au 03/01/2027)")
        self.assertEqual(dimensions.week_label(dt.date(2027, 1, 4)), "Semaine 1 (du 04/01/2027 au 10/01/2027)")

    def test_mois(self):
        self.assertEqual(dimensions.month_label(dt.date(2026, 8, 1)), "août 2026")
        self.assertEqual(dimensions.month_label(dt.date(2026, 12, 1)), "décembre 2026")

    def test_valeurs_vides(self):
        self.assertEqual(dimensions.label_of("class", "", {}), "Non précisée")
        self.assertEqual(dimensions.label_of("instrument", "", {}), "Non précisé")
        self.assertEqual(dimensions.label_of("teacher", 99, {}), "Professeur inconnu")

    def test_ordre_naturel(self):
        order = lambda key, raw, label: dimensions.sort_key_of(key, raw, label)  # noqa: E731
        self.assertLess(order("day", dt.date(2026, 1, 2), ""), order("day", dt.date(2026, 1, 3), ""))
        self.assertLess(order("status", "unrecorded", ""), order("status", "attended", ""))
        self.assertLess(order("teacher", 1, "alice"), order("teacher", 2, "Bruno"))  # sans tenir compte de la casse
        self.assertLess(order("instrument", "x", "Éa"), order("instrument", "x", "Za"))

    def test_normalisation_des_dates_de_la_base(self):
        from core import timeutils

        paris_midnight = timeutils.aware(dt.date(2026, 3, 2), dt.time(0, 0))
        self.assertEqual(dimensions.normalize_date(paris_midnight), dt.date(2026, 3, 2))
        self.assertEqual(dimensions.normalize_date(dt.date(2026, 3, 2)), dt.date(2026, 3, 2))


class TableauxTests(SimpleTestCase):
    def test_formats(self):
        self.assertEqual(format_int(0), "0")
        self.assertEqual(format_int(1000), "1 000")
        self.assertEqual(format_decimal(1234.5, 2), "1 234,50")
        self.assertEqual(percent(1, 3), 100 / 3)
        self.assertIsNone(percent(1, 0))

    def test_tableau_vide_ou_a_total_nul(self):
        columns = [Column("l", "L", TEXT), Column("n", "N", INT)]
        self.assertTrue(Table("T", columns, []).is_blank)
        self.assertTrue(Table("T", columns, [{"l": "a", "n": 0}], {"l": "Total", "n": 0}).is_blank)
        self.assertFalse(Table("T", columns, [{"l": "a", "n": 2}], {"l": "Total", "n": 2}).is_blank)
        self.assertFalse(Table("T", columns, [{"l": "a", "n": 2}]).is_blank)

    def test_resultat_vide_si_tous_les_tableaux_sont_vides(self):
        columns = [Column("l", "L", TEXT), Column("n", "N", INT)]
        empty = Table("T", columns, [])
        full = Table("T", columns, [{"l": "a", "n": 1}])
        self.assertTrue(ReportResult(tables=[empty, empty]).is_empty)
        self.assertFalse(ReportResult(tables=[empty, full]).is_empty)


    def test_tri_alphabetique_a_la_francaise(self):
        names = ["Zoé", "élodie", "Émile", "Eve", "Adèle", "adam"]
        expected = ["adam", "Adèle", "élodie", "Émile", "Eve", "Zoé"]
        self.assertEqual(sorted(names, key=dimensions.collation_key), expected)
        self.assertEqual(dimensions.collation_key("Flûte"), "flute")
