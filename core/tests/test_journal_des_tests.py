"""Journalisation pendant les tests (RESCO_ENV=test) : la console n'affiche que les erreurs.

Sans ce réglage, des milliers de lignes INFO et WARNING (journaux de sécurité, refus CSRF, limites de débit) se
mêlaient au résultat de la suite et cachaient les échecs. Les journaux eux-mêmes gardent leur niveau : un test qui
vérifie un avertissement le reçoit toujours.
"""

import logging

from django.conf import settings
from django.test import SimpleTestCase


class ConsoleDesTestsTests(SimpleTestCase):
    def test_reglage_du_gestionnaire_console(self):
        self.assertEqual(settings.RESCO_ENV, "test")
        self.assertEqual(settings.LOGGING["handlers"]["console"].get("level"), "ERROR")

    def test_console_n_affiche_pas_les_avertissements(self):
        consoles = [
            handler
            for name in ("", "django.security")
            for handler in logging.getLogger(name).handlers
            if isinstance(handler, logging.StreamHandler)
        ]
        self.assertTrue(consoles)
        for handler in consoles:
            self.assertEqual(handler.level, logging.ERROR)

    def test_les_avertissements_restent_captables(self):
        with self.assertLogs("django.security.csrf", level="WARNING") as captured:
            logging.getLogger("django.security.csrf").warning("refus de test")
        self.assertEqual(captured.records[0].levelno, logging.WARNING)
