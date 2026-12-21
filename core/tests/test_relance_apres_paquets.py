"""SRV-12 (audit du 21/12/2026) : correctifs des paquets Debian pris en compte sans redémarrer le serveur.

- /sante signale à la supervision un redémarrage du serveur demandé par Debian (/run/reboot-required), sans changer
  « status » : rien n'est redémarré automatiquement ;
- le réglage d'APT écrit par l'assistant lance scripts/relance_apres_paquets.sh après chaque installation de paquets ;
  ce script relance l'application, jamais le serveur (scripts/tests/test_relance_apres_paquets.sh l'essaie).
"""

import re
import tempfile
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import TestCase

from core import views

REPO_DIR = Path(settings.BASE_DIR)


class SanteRedemarrageTests(TestCase):
    def health(self):
        response = self.client.get("/sante", REMOTE_ADDR="127.0.0.1")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_redemarrage_demande_signale_sans_changer_le_statut(self):
        with tempfile.TemporaryDirectory() as folder:
            flag = Path(folder) / "reboot-required"
            with mock.patch.object(views, "REBOOT_REQUIRED_FILE", flag):
                data = self.health()
                self.assertNotIn("reboot_required", data["checks"])
                flag.write_text("*** System restart required ***\n", encoding="utf-8")
                data = self.health()
                self.assertIs(data["checks"]["reboot_required"], True)
                self.assertEqual(data["status"], "ok")

    def test_le_fichier_par_defaut_est_celui_de_debian(self):
        self.assertEqual(views.REBOOT_REQUIRED_FILE, Path("/run/reboot-required"))


class ScriptsTests(TestCase):
    def test_le_script_de_relance_ne_redemarre_jamais_le_serveur(self):
        text = (REPO_DIR / "scripts" / "relance_apres_paquets.sh").read_text(encoding="utf-8")
        code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        self.assertNotRegex(
            code, r"(?m)(^|[;&|(]\s*)(reboot|shutdown|poweroff|halt)\b|systemctl\s+(reboot|poweroff|halt|kexec)"
        )
        self.assertIn('systemctl try-restart "$SERVICE"', code)

    def test_l_assistant_pose_la_relance_sans_redemarrage_automatique(self):
        assistant = (REPO_DIR / "deploy" / "assistant.sh").read_text(encoding="utf-8")
        common = (REPO_DIR / "scripts" / "lib" / "common.sh").read_text(encoding="utf-8")
        self.assertIn("ecrire_relance_apres_paquets", assistant)
        self.assertRegex(common, r"DPkg::Post-Invoke")
        # Jamais de redémarrage automatique du serveur sans l'accord de l'exploitant (unattended-upgrades).
        for text in (assistant, common):
            self.assertNotRegex(text, re.compile(r"Automatic-Reboot\s+\"?true", re.IGNORECASE))
