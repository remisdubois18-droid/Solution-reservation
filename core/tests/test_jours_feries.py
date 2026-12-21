"""Jours fériés français (MET-02) : date de Pâques et fêtes mobiles sur plusieurs années, sans réseau."""

import datetime as dt

from django.test import SimpleTestCase

from core.services import holidays

D = dt.date


class PaquesTests(SimpleTestCase):
    def test_dates_connues(self):
        # Dates publiées (calendrier grégorien), dont les extrêmes : 22 mars (1818, 2285) et 25 avril (1943, 2038).
        known = {
            1818: D(1818, 3, 22),
            1943: D(1943, 4, 25),
            2000: D(2000, 4, 23),
            2008: D(2008, 3, 23),
            2011: D(2011, 4, 24),
            2019: D(2019, 4, 21),
            2024: D(2024, 3, 31),
            2025: D(2025, 4, 20),
            2026: D(2026, 4, 5),
            2027: D(2027, 3, 28),
            2028: D(2028, 4, 16),
            2029: D(2029, 4, 1),
            2030: D(2030, 4, 21),
            2038: D(2038, 4, 25),
            2285: D(2285, 3, 22),
        }
        for year, sunday in known.items():
            with self.subTest(année=year):
                self.assertEqual(holidays.easter(year), sunday)

    def test_toujours_un_dimanche_entre_le_22_mars_et_le_25_avril(self):
        for year in range(1900, 2201):
            sunday = holidays.easter(year)
            with self.subTest(année=year):
                self.assertEqual(sunday.weekday(), 6)
                self.assertTrue(D(year, 3, 22) <= sunday <= D(year, 4, 25))


class JoursFeriesTests(SimpleTestCase):
    def test_onze_jours_par_an(self):
        for year in range(2026, 2036):
            with self.subTest(année=year):
                days = holidays.french_public_holidays(year)
                self.assertEqual(len(days), 11)
                self.assertEqual(len({day for day, _name in days}), 11)
                self.assertEqual([day for day, _name in days], sorted(day for day, _name in days))

    def test_fetes_mobiles(self):
        expected = {
            2026: (D(2026, 4, 6), D(2026, 5, 14), D(2026, 5, 25)),
            2027: (D(2027, 3, 29), D(2027, 5, 6), D(2027, 5, 17)),
            2028: (D(2028, 4, 17), D(2028, 5, 25), D(2028, 6, 5)),
        }
        for year, (monday, ascension, whit_monday) in expected.items():
            names = {name: day for day, name in holidays.french_public_holidays(year)}
            with self.subTest(année=year):
                self.assertEqual(names["Lundi de Pâques"], monday)
                self.assertEqual(names["Ascension"], ascension)
                self.assertEqual(names["Lundi de Pentecôte"], whit_monday)
                self.assertEqual(ascension.weekday(), 3)  # un jeudi

    def test_jours_fixes(self):
        days = {day for day, _name in holidays.french_public_holidays(2027)}
        for month, day in ((1, 1), (5, 1), (5, 8), (7, 14), (8, 15), (11, 1), (11, 11), (12, 25)):
            self.assertIn(D(2027, month, day), days)

    def test_periode_a_cheval_sur_deux_annees(self):
        found = holidays.holidays_between(D(2026, 12, 21), D(2027, 1, 31))
        self.assertEqual(found, [(D(2026, 12, 25), "Noël"), (D(2027, 1, 1), "Jour de l'an")])
