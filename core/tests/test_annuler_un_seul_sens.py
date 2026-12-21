"""Audit DES-05 : « Annuler » n'a qu'un sens, annuler un rendez-vous, un envoi, une invitation ou un lien.

Pour quitter un formulaire sans rien enregistrer, les pages disent « Revenir sans enregistrer » (« Revenir sans rien
changer » sur une page de confirmation), et les fenêtres « Fermer ». Ce test relit tous les gabarits servis.
"""

import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

# Un bouton ou un lien dont le texte est « Annuler » tout court (après les icônes et les espaces).
BARE_CANCEL = re.compile(r">\s*(?:\{%\s*icon[^%]*%\}\s*)?Annuler\s*<")


class AnnulerUnSeulSensTests(SimpleTestCase):
    def test_aucun_bouton_annuler_tout_court(self):
        base = Path(settings.BASE_DIR)
        found = []
        for template in base.glob("*/templates/**/*.html"):
            if ".venv" in template.parts:
                continue
            text = template.read_text(encoding="utf-8")
            for match in BARE_CANCEL.finditer(text):
                found.append(f"{template.relative_to(base)}:{text[: match.start()].count(chr(10)) + 1}")
        self.assertEqual(found, [])

    def test_fenetres_d_un_rendez_vous(self):
        base = Path(settings.BASE_DIR) / "staff" / "templates" / "staff"
        for name in ("booking_duration_fragment.html", "item_moment_fragment.html"):
            self.assertIn('data-action="close-dialog">Fermer</button>', (base / name).read_text(encoding="utf-8"))
        for name in ("booking_duration.html", "item_moment.html"):
            self.assertIn(">Revenir sans enregistrer</a>", (base / name).read_text(encoding="utf-8"))
