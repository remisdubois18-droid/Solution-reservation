"""Saisie des familles gardée d'une page à l'autre (public/static/public/form.js), essayée dans un vrai navigateur.

Audit ux-familles#5 : « Changer de créneau » effaçait tout ce que la famille avait saisi, et « Réserver pour un autre
élève » ne reprenait même pas l'adresse e-mail. Le scénario complet est dans e2e/saisie.cjs (Chromium piloté par
Playwright, sans serveur). Ce test le lance quand Node, Playwright et Chromium sont installés sur le poste ; sinon il
est ignoré (les tests Django n'en dépendent pas).
"""

import shutil
import subprocess
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

SCRIPT = Path(settings.BASE_DIR) / "e2e" / "saisie.cjs"


class DraftScriptInBrowserTests(SimpleTestCase):
    def test_saisie_reprise_apres_changement_de_creneau_et_pour_un_autre_eleve(self):
        node = shutil.which("node")
        if node is None or not SCRIPT.exists():
            self.skipTest("Node ou le scénario e2e/saisie.cjs est absent")
        probe = subprocess.run(  # noqa: S603 (Node du poste, arguments fixes)
            [node, "-e", "require.resolve('playwright')"], cwd=SCRIPT.parent, capture_output=True, timeout=60
        )
        if probe.returncode != 0:
            self.skipTest("Playwright n'est pas installé")
        result = subprocess.run(  # noqa: S603 (idem)
            [node, str(SCRIPT)], cwd=SCRIPT.parent, capture_output=True, text=True, timeout=600
        )
        output = result.stdout + result.stderr
        if result.returncode == 2 and "Executable doesn't exist" in output:
            self.skipTest("Chromium n'est pas installé pour Playwright")
        self.assertEqual(result.returncode, 0, output)
