"""CHA-09 (audit du 21/12/2026) : outils et composants de la chaîne de construction épinglés par empreinte.

- les actions GitHub des workflows sont désignées par l'empreinte complète d'un commit (40 caractères), avec la version
  en commentaire, jamais par une étiquette (v4) qui peut être déplacée ;
- les images de conteneur des workflows sont désignées par leur empreinte (@sha256:…) ;
- requirements-dev.txt (outils de développement) est généré par pip-compile avec une empreinte pour chaque paquet,
  comme requirements.txt : « pip install --require-hashes » refuse alors tout fichier modifié après coup.

Les workflows restent lancés à la demande seulement (décision du porteur) : ce test le vérifie aussi, pour qu'un
épinglage ne rallume jamais un déclencheur.
"""

import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

REPO = Path(settings.BASE_DIR)
WORKFLOWS = sorted((REPO / ".github" / "workflows").glob("*.yml"))


def requirement_blocks(path):
    """{nom==version: [empreintes]} des paquets d'un fichier généré par pip-compile."""
    blocks, current = {}, None
    for line in path.read_text(encoding="utf-8").splitlines():
        if re.match(r"^[A-Za-z0-9]", line):
            current = line.split()[0]
            blocks[current] = []
        elif current and line.strip().startswith("--hash=sha256:"):
            blocks[current].append(line.strip().removeprefix("--hash=sha256:").rstrip(" \\"))
        elif not line.startswith(" "):
            current = None
    return blocks


class WorkflowsTests(SimpleTestCase):
    def test_actions_epinglees_par_commit(self):
        self.assertTrue(WORKFLOWS)
        for path in WORKFLOWS:
            for line in path.read_text(encoding="utf-8").splitlines():
                match = re.match(r"^\s*(?:-\s*)?uses:\s*(\S+)(.*)$", line)
                if not match or match.group(1).startswith("./"):
                    continue
                with self.subTest(workflow=path.name, action=match.group(1)):
                    self.assertRegex(match.group(1), r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
                    self.assertRegex(match.group(2), r"^\s+# v\d+\.\d+\.\d+$")

    def test_images_epinglees_par_empreinte(self):
        for path in WORKFLOWS:
            for line in path.read_text(encoding="utf-8").splitlines():
                match = re.match(r"^\s*image:\s*(\S+)", line)
                if match:
                    with self.subTest(workflow=path.name, image=match.group(1)):
                        self.assertRegex(match.group(1), r"@sha256:[0-9a-f]{64}$")

    def test_aucun_declencheur_automatique(self):
        for path in WORKFLOWS:
            text = path.read_text(encoding="utf-8")
            block = re.search(r"^on:\n((?:[ \t]+.*\n|\n)*)", text, re.M).group(1)
            with self.subTest(workflow=path.name):
                self.assertEqual([line.strip() for line in block.splitlines() if line.strip()], ["workflow_dispatch:"])


class OutilsDeDeveloppementTests(SimpleTestCase):
    def test_chaque_outil_a_ses_empreintes(self):
        blocks = requirement_blocks(REPO / "requirements-dev.txt")
        self.assertIn("ruff==0.17.0", blocks)
        self.assertIn("pip-audit==2.10.1", blocks)
        for requirement, digests in blocks.items():
            with self.subTest(requirement):
                self.assertRegex(requirement, r"^[A-Za-z0-9._-]+==[^=*]+$")  # version exacte, jamais « 1.2.* »
                self.assertTrue(digests, f"{requirement} sans empreinte")
                for digest in digests:
                    self.assertRegex(digest, r"^[0-9a-f]{64}$")

    def test_memes_versions_que_l_application(self):
        # Contrainte « -c requirements.txt » de requirements-dev.in : une bibliothèque commune garde sa version.
        runtime = requirement_blocks(REPO / "requirements.txt")
        dev = requirement_blocks(REPO / "requirements-dev.txt")
        runtime_names = {name.split("==")[0].lower(): name for name in runtime}
        for name in dev:
            key = name.split("==")[0].lower()
            if key in runtime_names:
                with self.subTest(name):
                    self.assertEqual(name.lower(), runtime_names[key].lower())

    def test_liste_source_non_livree(self):
        self.assertIn("-c requirements.txt", (REPO / "requirements-dev.in").read_text(encoding="utf-8"))
        build = (REPO / "scripts" / "build_release.sh").read_text(encoding="utf-8")
        self.assertIn(r"^requirements-dev\.(txt|in)$", build)
