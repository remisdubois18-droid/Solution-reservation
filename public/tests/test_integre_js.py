"""Version intégrable : le haut de la page revient à l'écran après chaque changement de page dans l'iframe.

Audit ux-familles#1 : le site hôte gardait sa position de défilement ; après le choix d'un créneau ou la réservation,
la famille restait en bas de l'écran, sans voir le titre ni « Vérifiez votre boîte e-mail ». Le scénario complet est
dans e2e/integre.cjs (Chromium piloté par Playwright, sans serveur : un site hôte et le service sur deux origines
simulées, avec et sans le script facultatif de l'hôte). Ce test le lance quand Node, Playwright et Chromium sont
installés sur le poste ; sinon il est ignoré (les tests Django n'en dépendent pas).
"""

import shutil
import subprocess
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

SCRIPT = Path(settings.BASE_DIR) / "e2e" / "integre.cjs"


class EmbedScrollInBrowserTests(SimpleTestCase):
    def test_le_titre_de_la_nouvelle_page_est_a_l_ecran(self):
        node = shutil.which("node")
        if node is None or not SCRIPT.exists():
            self.skipTest("Node ou le scénario e2e/integre.cjs est absent")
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
