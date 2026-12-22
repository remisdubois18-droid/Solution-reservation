"""Audit DES-07 : en-têtes et résumés d'erreurs identiques d'un écran à l'autre.

- Une seule formule de résumé d'erreurs, dans les deux espaces : « Le formulaire contient N erreur(s) ».
- La page Réservations n'a plus de second titre « Les réservations ».
"""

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

    def test_plus_aucune_autre_formule(self):
        base = Path(settings.BASE_DIR)
        for template in base.glob("*/templates/**/*.html"):
            text = template.read_text(encoding="utf-8")
            with self.subTest(template=str(template.relative_to(base))):
                self.assertNotIn("problème a été détecté", text)
                self.assertNotIn("problèmes ont été détectés", text)
                # « Recevoir de nouveau mes liens » : le premier encadré dit un envoi refusé (robot), pas des champs en
                # erreur ; les erreurs du formulaire passent par personal/_error_summary.html.
                if 'class="error-summary"' in text and template.name != "resend_links.html":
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
