"""Calcul anti-robot du navigateur (core/static/resco/js/antirobot.js), essayé dans un vrai navigateur.

Audit : un formulaire laissé ouvert plus de 20 minutes était refusé une première fois (« vérification de sécurité »,
ux-familles#6), et le calcul, une empreinte du navigateur attendue à chaque essai, prenait jusqu'à 25 secondes sur un
téléphone lent (ux-familles#14). Le scénario complet est dans e2e/antirobot.cjs (Chromium piloté par Playwright,
sans serveur : défis fabriqués et revérifiés par Node, horloge de la page décalée). Ce test le lance quand Node,
Playwright et Chromium sont installés sur le poste ; sinon il est ignoré (les tests Django n'en dépendent pas).
"""

import shutil
import subprocess
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

SCRIPT = Path(settings.BASE_DIR) / "e2e" / "antirobot.cjs"


class AntirobotScriptInBrowserTests(SimpleTestCase):
    def test_calcul_juste_rapide_et_renouvele_apres_15_minutes(self):
        node = shutil.which("node")
        if node is None or not SCRIPT.exists():
            self.skipTest("Node ou le scénario e2e/antirobot.cjs est absent")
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
