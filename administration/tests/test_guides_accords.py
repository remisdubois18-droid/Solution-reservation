"""Guides des agents : accords laissés par le renommage de la version 0.7.0-rc2.

« Liste de blocage » (féminin singulier) est devenu « adresses bloquées » (féminin pluriel) : une phrase comme « Si
l'adresse est dans la **liste de blocage** » ne doit pas devenir « dans la **adresses bloquées** ». La recherche se
fait sur le texte lu (gras et retours à la ligne retirés).
"""

import pathlib
import re

from django.conf import settings
from django.test import SimpleTestCase

GUIDES = pathlib.Path(settings.BASE_DIR) / "docs" / "utilisateur"


def readable(path):
    return " ".join(path.read_text(encoding="utf-8").replace("**", "").split())


class GuideAgreementTests(SimpleTestCase):
    def test_aucun_article_singulier_devant_adresses_bloquees(self):
        wrong = re.compile(r"\b(la|une|cette|le|du)\s+adresses bloquées", flags=re.I)
        for path in sorted(GUIDES.glob("*.md")):
            with self.subTest(guide=path.name):
                self.assertEqual(wrong.findall(readable(path)), [])

    def test_effacement_a_la_demande_d_une_famille(self):
        guide = readable(GUIDES / "guide-administrateur.md")
        expected = (
            "Si l'adresse fait partie des adresses bloquées, elle le reste, sauf si vous cochez « Débloquer aussi "
            "cette adresse »"
        )
        self.assertTrue(expected in guide, f"phrase absente du guide : {expected}")
