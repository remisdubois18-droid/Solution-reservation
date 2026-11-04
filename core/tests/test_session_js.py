"""Script d'avertissement avant la déconnexion (core/static/resco/js/session.js), essayé dans un vrai navigateur.

Relecture : le script déclarait la session expirée à la moindre panne passagère (réponse 502 pendant un redémarrage,
réseau du téléphone pas encore revenu, échec du clic « Rester connecté(e) »), alors qu'elle vivait encore ; « Me
reconnecter » ramenait l'agent sur sa page et la saisie promise était jetée. Le scénario complet est dans
e2e/session.cjs (Chromium piloté par Playwright, sans serveur : réponses et horloge simulées). Ce test le lance quand
Node, Playwright et Chromium sont installés sur le poste ; sinon il est ignoré (les tests Django n'en dépendent pas).
"""

import shutil
import subprocess
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

SCRIPT = Path(settings.BASE_DIR) / "e2e" / "session.cjs"


class SessionScriptInBrowserTests(SimpleTestCase):
    def test_panne_passagere_rester_connecte_et_saisie_remise(self):
        node = shutil.which("node")
        if node is None or not SCRIPT.exists():
            self.skipTest("Node ou le scénario e2e/session.cjs est absent")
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
