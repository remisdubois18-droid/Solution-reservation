"""Textes ajoutés ou modifiés par la version 0.7.0-rc2 : espace insécable avant « : ; ? ! » et à l'intérieur des
guillemets « », comme partout ailleurs dans l'application (docs/reprise-developpeur.md, « Interface »).

Avec une espace ordinaire, sur une tablette en portrait, le « : » ou le « ? » peut se retrouver seul en début de
ligne. Textes vérifiés : libellé « Créneaux prioritaires : délai de remplacement proposé (heures) » (Réglages →
Réservation et rappels), messages qui disent que le lien avec Outlook n'existe plus (il avait des aides « En savoir
plus » vérifiées ici), règle de remplacement des créneaux prioritaires, messages des adresses bloquées, question posée
avant de quitter une page de réglages.
"""

import pathlib
import re

from django.conf import settings
from django.test import SimpleTestCase

from administration.forms_admin import SiteSettingsForm
from administration.views_availability import replace_rule_text
from core.models import AvailabilityException

NBSP = " "


class FrenchPunctuationMixin:
    def assertFrenchPunctuation(self, text):
        """Espace insécable avant « : ; ? ! » et à l'intérieur des guillemets « »."""
        self.assertNotRegex(text, r"[A-Za-zÀ-ÿ0-9)»] [:;?!]")
        self.assertNotRegex(text, "«(?! )")
        self.assertNotRegex(text, "(?<! )»")


class TextesDesReglagesTests(FrenchPunctuationMixin, SimpleTestCase):
    def test_libelle_du_delai_des_creneaux_prioritaires(self):
        label = str(SiteSettingsForm(subject="reservation").fields["priority_replace_hours"].label)
        self.assertEqual(label, f"Créneaux prioritaires{NBSP}: délai de remplacement proposé (heures)")

    def test_messages_du_lien_avec_outlook_retire(self):
        from administration.views_settings import RETIRED_SUBJECTS
        from administration.views_teachers import OUTLOOK_RETIRED
        from core.views_outlook import NOT_FOUND_TEXT
        from notifications.services import OUTLOOK_ONLY_REASON
        from staff.outlook import RETIRED

        for text in (RETIRED_SUBJECTS["outlook"], OUTLOOK_RETIRED, NOT_FOUND_TEXT, OUTLOOK_ONLY_REASON, RETIRED):
            with self.subTest(text=text):
                self.assertFrenchPunctuation(text)
        self.assertIn(f"n'existe plus{NBSP}:", OUTLOOK_RETIRED)

    def test_regle_de_remplacement_des_creneaux_prioritaires(self):
        for hours in (None, 48):
            with self.subTest(hours=hours):
                text = replace_rule_text(AvailabilityException(priority=True, replace_hours=hours))
                self.assertIn(f"«{NBSP}Non{NBSP}»", text)
                self.assertFrenchPunctuation(text)

    def test_question_avant_de_quitter_sans_enregistrer(self):
        script = (pathlib.Path(settings.BASE_DIR) / "administration" / "static" / "administration" / "admin.js")
        questions = re.findall(r"window\.confirm\('([^']*)'\)", script.read_text(encoding="utf-8"))
        self.assertEqual(len(questions), 1)
        self.assertTrue(questions[0].endswith("sans enregistrer\\u00a0?"), questions[0])
