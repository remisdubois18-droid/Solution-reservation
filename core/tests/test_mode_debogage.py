"""INJ-01 (audit du 21/12/2026) : le mode de débogage ne doit jamais tourner sur un serveur.

En production ou en recette, RESCO_DEBUG vrai afficherait aux visiteurs le détail des erreurs (réglages, requêtes,
données des familles) : resco/settings.py refuse de démarrer, comme pour une clé secrète absente. La mise à jour
(deploy/upgrade.sh) lance aussi `manage.py check --deploy` sur la nouvelle version avant de la mettre en service.
"""

import re
import subprocess
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from core.tests.test_ldap_settings import reloaded_settings

REPO_DIR = Path(__file__).resolve().parents[2]
VRAI = ("1", "true", "True", "yes", "oui", "on")


class ModeDebogageTests(SimpleTestCase):
    def test_refus_de_demarrer_en_production_et_en_recette(self):
        for mode in ("production", "recette"):
            for valeur in VRAI:
                with self.subTest(environnement=mode, valeur=valeur):
                    environ = {"RESCO_ENV": mode, "RESCO_SECRET_KEY": "x" * 60, "RESCO_DEBUG": valeur}
                    with self.assertRaisesRegex(ImproperlyConfigured, "RESCO_DEBUG"):
                        with reloaded_settings(**environ):
                            pass

    def test_production_sans_debogage_demarre(self):
        for valeur in (None, "", "0", "false", "non"):
            with self.subTest(valeur=valeur):
                environ = {"RESCO_ENV": "production", "RESCO_SECRET_KEY": "x" * 60, "RESCO_DEBUG": valeur}
                with reloaded_settings(**environ) as module:
                    self.assertFalse(module.DEBUG)

    def test_developpement_et_tests_inchanges(self):
        with reloaded_settings(RESCO_ENV="dev", RESCO_DEBUG=None) as module:
            self.assertTrue(module.DEBUG)
        with reloaded_settings(RESCO_ENV="test", RESCO_DEBUG="true") as module:
            self.assertTrue(module.DEBUG)

    def test_mise_a_jour_refuse_un_environnement_de_developpement(self):
        """Relecture : RESCO_ENV=dev sur un serveur rendait DEBUG vrai sans refus ; upgrade.sh s'arrête avant tout."""
        upgrade = (REPO_DIR / "deploy" / "upgrade.sh").read_text(encoding="utf-8")
        self.assertRegex(upgrade, r'load_env_file "\$RESCO_ENV_FILE"\nenvironnement_de_serveur \|\|\n    die ')
        for value, expected in ((None, 0), ("production", 0), ("recette", 0), ("dev", 1), ("test", 1), ("prod", 1)):
            with self.subTest(RESCO_ENV=value):
                setting = "unset RESCO_ENV" if value is None else f"RESCO_ENV={value}"
                result = subprocess.run(  # noqa: S603 (bash du système, arguments fixes)
                    [
                        "/bin/bash",
                        "-c",
                        f'. "$1/scripts/lib/common.sh"; {setting}; environnement_de_serveur',
                        "_",
                        REPO_DIR,
                    ],
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(result.returncode, expected)

    def test_mise_a_jour_lance_check_deploy(self):
        upgrade = (REPO_DIR / "deploy" / "upgrade.sh").read_text(encoding="utf-8")
        self.assertRegex(upgrade, re.compile(r'^manage_in "\$NEW" check --deploy$', re.MULTILINE))
