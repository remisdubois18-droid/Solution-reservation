"""CHA-10 (audit du 21/12/2026) : aucune production ne doit garder un compte de démonstration actif.

Les comptes en @demo.invalid (seed_demo, test de charge) ont, en développement, un mot de passe et un secret de double
authentification publics (seed_demo.DEMO_PASSWORD, DEMO_TOTP_SECRET). Copiés en production avec une base de recette ou
de développement, ils ouvriraient l'espace de gestion (un administrateur parmi eux) à quiconque lit le code.

Contrôle resco.E203 de « check --deploy --database default » (core/checks.py) : une ERREUR en production pour tout
compte actif en @demo.invalid. deploy/install.sh et deploy/upgrade.sh le lancent (check_demo_accounts,
scripts/lib/release.sh) et s'arrêtent sur cette erreur, avec la commande qui retire ces comptes.
"""

import os
import re
import shutil
import subprocess
import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import SystemCheckError
from django.db import DatabaseError
from django.test import TestCase, override_settings

from core.models import StaffUser

REPO = Path(settings.BASE_DIR)
BASH = shutil.which("bash") or "/bin/bash"


def make_user(email, role=StaffUser.Role.READER, **extra):
    return StaffUser.objects.create_user(
        email=email, password="Mot-de-passe-de-test-1", full_name="Agent", role=role, **extra
    )


def run_check(*args):
    """Sortie de « manage.py check … » ; lève SystemCheckError s'il y a une erreur."""
    out, err = StringIO(), StringIO()
    call_command("check", *args, stdout=out, stderr=err)
    return out.getvalue() + err.getvalue()


def deploy_check_error():
    """Message de l'erreur du contrôle de mise en production avec la base, ou "" s'il réussit."""
    try:
        run_check("--deploy", "--database", "default")
    except SystemCheckError as error:
        return str(error)
    return ""


@override_settings(RESCO_ENV="production")
class ComptesDeDemonstrationEnProductionTests(TestCase):
    def test_compte_de_demonstration_actif_bloque_la_production(self):
        make_user(role=StaffUser.Role.ADMIN, email="admin@demo.invalid")
        make_user(email="loadagent03@demo.invalid")
        message = deploy_check_error()
        self.assertIn("(resco.E203)", message)
        self.assertIn("admin@demo.invalid", message)
        self.assertIn("loadagent03@demo.invalid", message)
        # La correction est donnée, telle qu'on la tape sur le serveur.
        self.assertIn("resco-manage seed_demo --retirer-comptes", message)

    def test_majuscules_dans_l_adresse(self):
        # create_user écrit l'adresse en minuscules ; un compte créé ou importé autrement peut en garder.
        user = make_user(email="gestion@demo.invalid")
        StaffUser.objects.filter(pk=user.pk).update(email="Gestion@DEMO.Invalid")
        self.assertIn("(resco.E203)", deploy_check_error())

    def test_compte_desactive_ou_autre_domaine_accepte(self):
        make_user(email="lecture@demo.invalid", is_active=False)
        make_user(email="agent@ville.fr")
        make_user(email="quelquun@pasdemo.invalid")
        make_user(email="demo.invalid@ville.fr")
        self.assertNotIn("resco.E203", deploy_check_error())

    def test_retirer_les_comptes_leve_le_blocage(self):
        make_user(role=StaffUser.Role.ADMIN, email="admin@demo.invalid")
        self.assertIn("(resco.E203)", deploy_check_error())
        call_command("seed_demo", "--retirer-comptes", stdout=StringIO())
        self.assertNotIn("resco.E203", deploy_check_error())

    def test_migrate_et_check_sans_deploy_jamais_bloques(self):
        # Contrôle de mise en production seulement : ni migrate ni le démarrage du service (check sans --deploy).
        make_user(role=StaffUser.Role.ADMIN, email="admin@demo.invalid")
        self.assertNotIn("resco.E203", run_check("--database", "default"))
        call_command("migrate", verbosity=0, stdout=StringIO())

    def test_comptes_illisibles_refus_sauf_base_neuve(self):
        failing = mock.patch.object(StaffUser.objects, "filter", side_effect=DatabaseError("colonne inconnue"))
        with failing:
            message = deploy_check_error()
        self.assertIn("(resco.E204)", message)
        self.assertNotIn("resco.E203", message)
        # Base pas encore migrée (table absente) : rien à vérifier, le contrôle passe.
        with failing, mock.patch("core.checks._table_exists", return_value=False):
            self.assertEqual(deploy_check_error(), "")

    def test_sans_base_demandee_rien_n_est_lu(self):
        # « check » sans --database : lancé par migrate et au démarrage du service, qu'il ne doit jamais bloquer.
        make_user(role=StaffUser.Role.ADMIN, email="admin@demo.invalid")
        self.assertNotIn("resco.E203", run_check("--deploy"))
        self.assertNotIn("resco.E203", run_check())


class ComptesDeDemonstrationHorsProductionTests(TestCase):
    def test_recette_developpement_et_tests_acceptes(self):
        make_user(role=StaffUser.Role.ADMIN, email="admin@demo.invalid")
        for env in ("recette", "dev", "test"):
            with self.subTest(env=env), override_settings(RESCO_ENV=env):
                self.assertNotIn("resco.E203", deploy_check_error())


class LanceParInstallEtUpgradeTests(TestCase):
    """install.sh et upgrade.sh lancent le contrôle et s'arrêtent sur son erreur (scripts/lib/release.sh)."""

    def script(self, name):
        return (REPO / "deploy" / name).read_text(encoding="utf-8")

    def test_install_le_lance_avant_de_basculer(self):
        text = self.script("install.sh")
        check = re.search(r'\ncheck_demo_accounts "\$RELEASE"\n', text)
        self.assertTrue(check, "install.sh ne lance pas check_demo_accounts")
        self.assertLess(text.index('install_release "$SRC_DIR"'), check.start())
        self.assertLess(check.start(), text.index('switch_link current "$RELEASE"'))
        self.assertLess(check.start(), text.index('manage_in "$RELEASE" migrate --noinput'))

    def test_upgrade_le_lance_avant_de_toucher_au_service(self):
        text = self.script("upgrade.sh")
        check = re.search(r'\ncheck_demo_accounts "\$NEW"\n', text)
        self.assertTrue(check, "upgrade.sh ne lance pas check_demo_accounts")
        # Entre l'installation du dossier de la nouvelle version (piège abort_install : l'ancienne version reste en
        # service, sans rien modifier) et l'arrêt des tâches planifiées.
        self.assertLess(text.index('install_release "$SRC_DIR"'), check.start())
        self.assertLess(check.start(), text.index("trap - ERR\n\n# --- À partir d'ici, le service est touché"))

    def run_helper(self, check_rc, check_output, path=None):
        """Lance check_demo_accounts avec un faux manage_in qui note ses arguments et répond check_rc."""
        lib = REPO / "scripts" / "lib"
        code = (
            '. "$LIB/common.sh"; . "$LIB/release.sh"; '
            'manage_in() { shift; printf "%s\\n" "$*" >>"$LOG"; printf "%s\\n" "$OUTPUT"; return "$RC"; }; '
            "check_demo_accounts /opt/resco/releases/x"
        )
        log = Path(self.tmp_dir()) / "appels"
        env = {**os.environ, "LIB": str(lib), "LOG": str(log), "RC": str(check_rc), "OUTPUT": check_output}
        if path:
            env["PATH"] = path
        result = subprocess.run(  # noqa: S603 (bash du système, code fixe du test)
            [BASH, "-c", code], capture_output=True, text=True, env=env, check=False
        )
        return result, log.read_text(encoding="utf-8")

    def tmp_dir(self):
        directory = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, directory, True)
        return directory

    def test_aide_shell_echoue_et_explique(self):
        # resco-manage installé (cas d'une mise à jour) : c'est lui que la consigne cite.
        bin_dir = Path(self.tmp_dir())
        (bin_dir / "resco-manage").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        (bin_dir / "resco-manage").chmod(0o755)
        result, calls = self.run_helper(
            1, "?: (resco.E203) Comptes de démonstration actifs : admin@demo.invalid", path=f"{bin_dir}:/usr/bin:/bin"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls.strip(), "check --deploy --database default --tag database --fail-level ERROR")
        self.assertIn("admin@demo.invalid", result.stderr)
        self.assertIn("resco-manage seed_demo --retirer-comptes", result.stderr)

    def test_aide_shell_autre_erreur_sans_conseil_trompeur(self):
        result, _calls = self.run_helper(1, "django.core.exceptions.ImproperlyConfigured: RESCO_SECRET_KEY manque")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ImproperlyConfigured", result.stderr)
        self.assertNotIn("seed_demo", result.stderr)

    def test_aide_shell_sans_resco_manage_donne_la_commande_complete(self):
        # Installation neuve sur une base existante : resco-manage n'est pas encore installé.
        result, _calls = self.run_helper(1, "?: (resco.E203) Comptes de démonstration actifs", path="/usr/bin:/bin")
        self.assertIn("cd /opt/resco/releases/x && runuser -u", result.stderr)
        self.assertIn("manage.py seed_demo --retirer-comptes", result.stderr)

    def test_aide_shell_silencieuse_si_tout_va_bien(self):
        result, _calls = self.run_helper(0, "System check identified some issues: (resco.W201)")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
