"""Tests navigateur exigés (RESCO_NAVIGATEUR_REQUIS=1) : un outil absent fait échouer au lieu d'ignorer.

Audit du 21/12/2026 (COD-02) : quand Node, Playwright, axe-core ou Chromium manquaient, les tests *_js.py
s'ignoraient eux-mêmes et la suite annonçait « 0 échec » sans avoir rien essayé dans le navigateur.
"""

import subprocess
from unittest import SkipTest, mock

from django.test import SimpleTestCase

from core.tests import navigateur


class _Sample(SimpleTestCase):
    def runTest(self):  # noqa: N802 (nom imposé par unittest)
        pass


def _result(returncode, output=""):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=output, stderr="")


class BrowserToolsRequiredTests(SimpleTestCase):
    def setUp(self):
        self.sample = _Sample()

    def test_sans_la_variable_un_outil_absent_ignore_le_test(self):
        with mock.patch.dict("os.environ", {navigateur.VARIABLE: ""}), mock.patch("shutil.which", return_value=None):
            with self.assertRaises(SkipTest):
                navigateur.node_for(self.sample, "session.cjs")

    def test_avec_la_variable_node_absent_fait_echouer(self):
        with mock.patch.dict("os.environ", {navigateur.VARIABLE: "1"}), mock.patch("shutil.which", return_value=None):
            with self.assertRaisesRegex(AssertionError, "RESCO_NAVIGATEUR_REQUIS=1 et Node"):
                navigateur.node_for(self.sample, "session.cjs")

    def test_avec_la_variable_module_absent_fait_echouer(self):
        with (
            mock.patch.dict("os.environ", {navigateur.VARIABLE: "1"}),
            mock.patch("shutil.which", return_value="/usr/bin/node"),
            mock.patch("subprocess.run", return_value=_result(1)),
        ):
            with self.assertRaisesRegex(AssertionError, "playwright ou axe-core n'est pas installé"):
                navigateur.node_for(self.sample, "agenda-tablette.cjs", modules=("playwright", "axe-core"))

    def test_avec_la_variable_chromium_absent_fait_echouer(self):
        missing = _result(2, "browserType.launch: Executable doesn't exist at /nulle/part")
        with (
            mock.patch.dict("os.environ", {navigateur.VARIABLE: "1"}),
            mock.patch("subprocess.run", return_value=missing),
        ):
            with self.assertRaisesRegex(AssertionError, "Chromium n'est pas installé"):
                navigateur.run(self.sample, "/usr/bin/node", "session.cjs")

    def test_sans_la_variable_chromium_absent_ignore_le_test(self):
        missing = _result(2, "browserType.launch: Executable doesn't exist at /nulle/part")
        with (
            mock.patch.dict("os.environ", {navigateur.VARIABLE: ""}),
            mock.patch("subprocess.run", return_value=missing),
        ):
            with self.assertRaises(SkipTest):
                navigateur.run(self.sample, "/usr/bin/node", "session.cjs")

    def test_un_probleme_signale_par_le_scenario_fait_toujours_echouer(self):
        with (
            mock.patch.dict("os.environ", {navigateur.VARIABLE: ""}),
            mock.patch("subprocess.run", return_value=_result(1, "ÉCHEC")),
        ):
            with self.assertRaisesRegex(AssertionError, "ÉCHEC"):
                navigateur.run(self.sample, "/usr/bin/node", "session.cjs")

    def test_tous_les_tests_js_passent_par_cet_outil(self):
        """Un nouveau test *_js.py qui relancerait Node lui-même retrouverait l'ancien défaut (ignoré en silence)."""
        from pathlib import Path

        from django.conf import settings

        wrappers = sorted(Path(settings.BASE_DIR).glob("*/tests/test_*_js.py"))
        self.assertGreaterEqual(len(wrappers), 6)
        for path in wrappers:
            text = path.read_text(encoding="utf-8")
            with self.subTest(path.name):
                self.assertIn("navigateur.node_for(", text)
                self.assertNotIn("skipTest(", text)
