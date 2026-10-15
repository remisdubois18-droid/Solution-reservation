"""Fonctions d'affichage : masquage des coordonnées, libellés."""

import datetime as dt

from django.test import SimpleTestCase

from personal import display


class MaskEmailTests(SimpleTestCase):
    def test_exemple_du_cahier_des_charges(self):
        self.assertEqual(display.mask_email("lea.martin@example.fr"), "l***@ex***.fr")

    def test_autres_adresses(self):
        cases = {
            "paul@gmail.com": "p***@gm***.com",
            "a@b.fr": "a***@b***.fr",
            "jean-pierre.dupont@mairie.montlucon.fr": "j***@ma***.fr",
            "MAJUSCULES@EXEMPLE.FR": "M***@EX***.FR",
            "x@localhost": "x***@lo***",
        }
        for address, expected in cases.items():
            self.assertEqual(display.mask_email(address), expected, address)

    def test_adresse_illisible_ou_vide(self):
        for address in ("", None, "pas-une-adresse", "@example.fr", "lea@", "   "):
            self.assertEqual(display.mask_email(address), "***", address)

    def test_le_masque_ne_contient_jamais_l_adresse_complete(self):
        address = "lea.martin@example.fr"
        masked = display.mask_email(address)
        self.assertNotIn("martin", masked)
        self.assertNotIn("example", masked)
        self.assertNotIn(".", masked.split("@")[0])


class LabelTests(SimpleTestCase):
    def test_week_label(self):
        self.assertEqual(display.week_label(dt.date(2026, 10, 19)), "19 au 25 octobre 2026")
        self.assertEqual(display.week_label(dt.date(2026, 10, 26)), "26 octobre au 1er novembre 2026")
        self.assertEqual(display.week_label(dt.date(2026, 12, 28)), "28 décembre 2026 au 3 janvier 2027")
        self.assertEqual(display.week_label(dt.date(2026, 6, 1)), "1er au 7 juin 2026")

    def test_count_label(self):
        self.assertEqual(display.count_label(0), "aucun créneau libre")
        self.assertEqual(display.count_label(1), "1 créneau libre")
        self.assertEqual(display.count_label(7), "7 créneaux libres")

    def test_hours_label(self):
        self.assertEqual(display.hours_label(1), "1 heure")
        self.assertEqual(display.hours_label(24), "24 heures")
