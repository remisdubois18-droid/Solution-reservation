"""Lancement, depuis les tests Django, des scénarios de e2e/ qui pilotent Chromium (Node, Playwright, axe-core).

Sur un poste sans ces outils, le test est IGNORÉ (les tests Django n'en dépendent pas). Avec la variable
RESCO_NAVIGATEUR_REQUIS=1, l'absence d'un outil fait ÉCHOUER le test au lieu de l'ignorer : un poste mal équipé ne
peut plus annoncer « 0 échec » sans avoir rien essayé dans le navigateur (même principe que RESCO_BANC_REQUIS pour le
banc LDAP). Poser cette variable sur le poste qui sert à la recette d'une version (docs/reprise-developpeur.md).
"""

import os
import shutil
import subprocess
from pathlib import Path

from django.conf import settings

E2E = Path(settings.BASE_DIR) / "e2e"
VARIABLE = "RESCO_NAVIGATEUR_REQUIS"


def required():
    """Vrai si l'absence de Node, Playwright, axe-core ou Chromium doit faire échouer le test."""
    return os.environ.get(VARIABLE) == "1"


def missing(testcase, problem):
    """Outil absent : échec avec RESCO_NAVIGATEUR_REQUIS=1, sinon test ignoré."""
    if required():
        testcase.fail(f"{VARIABLE}=1 et {problem}")
    testcase.skipTest(problem)


def node_for(testcase, script, modules=("playwright",)):
    """Chemin de Node si le scénario e2e/<script> et les modules demandés sont là (sinon test ignoré ou échec)."""
    node = shutil.which("node")
    if node is None or not (E2E / script).exists():
        missing(testcase, f"Node ou le scénario e2e/{script} est absent")
    probe = subprocess.run(  # noqa: S603 (Node du poste, arguments fixes)
        [node, "-e", "; ".join(f"require.resolve('{module}')" for module in modules)],
        cwd=E2E,
        capture_output=True,
        timeout=60,
    )
    if probe.returncode != 0:
        missing(testcase, f"{' ou '.join(modules)} n'est pas installé pour Node (dossier e2e/)")
    return node


def run(testcase, node, script, *args, timeout=600):
    """Lance le scénario ; échoue s'il signale un problème (Chromium absent : ignoré, ou échec si exigé)."""
    result = subprocess.run(  # noqa: S603 (idem)
        [node, str(E2E / script), *map(str, args)], cwd=E2E, capture_output=True, text=True, timeout=timeout
    )
    output = result.stdout + result.stderr
    if result.returncode == 2 and "Executable doesn't exist" in output:
        missing(testcase, "Chromium n'est pas installé pour Playwright")
    testcase.assertEqual(result.returncode, 0, output)
