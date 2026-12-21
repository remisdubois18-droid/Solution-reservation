"""Audit DES-07 : en-têtes et résumés d'erreurs identiques d'un écran à l'autre.

- Une seule formule de résumé d'erreurs, dans les deux espaces : « Le formulaire contient N erreur(s) ».
- Le titre de l'onglet du navigateur et celui de la page sont le nom de la rubrique (Agenda, Réservations) ; plus de
  second titre « Les réservations ».
- Le lien de l'en-tête vers le site des familles s'appelle « Voir le site public ».
"""

import re
from pathlib import Path

from django.conf import settings
from django.template import Context, Template
from django.test import SimpleTestCase

from staff.tests.helpers import StaffTestCase


class FormuleUniqueTests(SimpleTestCase):
    def render(self, *items):
        names = [f"i{n}" for n in range(len(items))]
        template = Template("{% error_summary_title " + " ".join(names) + " %}")
        return template.render(Context(dict(zip(names, items, strict=True))))

    def test_nombre_d_erreurs(self):
        self.assertEqual(self.render([("a", "b", "c")]), "Le formulaire contient 1 erreur")
        self.assertEqual(self.render(["x"], [("a", "b", "c"), ("d", "e", "f")]), "Le formulaire contient 3 erreurs")
        self.assertEqual(self.render("Code faux"), "Le formulaire contient 1 erreur")

    def test_plus_aucune_autre_formule(self):
        base = Path(settings.BASE_DIR)
        for template in base.glob("*/templates/**/*.html"):
            text = template.read_text(encoding="utf-8")
            with self.subTest(template=str(template.relative_to(base))):
                self.assertNotIn("problème a été détecté", text)
                self.assertNotIn("problèmes ont été détectés", text)
                if 'class="error-summary"' in text:
                    self.assertIn("error_summary_title", text)


class EnTetesTests(StaffTestCase):
    def setUp(self):
        super().setUp()
        self.login(self.admin)

    def test_reservations(self):
        page = self.client.get("/gestion/reservations").content.decode()
        self.assertIn("<title>Réservations", page)
        self.assertRegex(page, r"<h1>\s*Réservations\s*</h1>")
        self.assertNotIn("Les réservations</h2>", page)

    def test_agenda_et_lien_du_site_public(self):
        page = self.client.get("/gestion/agenda").content.decode()
        self.assertIn("<title>Agenda ·", page)
        self.assertIn(">Voir le site public</a>", page)
        self.assertIsNone(re.search(r'class="nav-reserve"[^>]*>Réserver<', page))
