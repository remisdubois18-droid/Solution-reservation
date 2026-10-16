"""Tâches planifiées (resco-scheduler chaque minute, resco-purge chaque nuit) : pas de contrôles Django répétés.

Un réglage d'annuaire fautif (RESCO_LDAP_URI renseignée, autres variables absentes : cas normal pendant la mise en
service) produit des avertissements resco.W101. Ils sont affichés par install.sh, upgrade.sh, « check --deploy » et
ldap_check ; s'ils étaient aussi affichés par chaque passage de resco-scheduler, ce journal recevrait des milliers de
lignes par jour. Les unités systemd lancent donc leurs commandes avec --skip-checks.

Les tests lisent la ligne ExecStart des VRAIES unités de deploy/systemd/ et la font exécuter par la vraie commande
(son traitement est remplacé : seul l'affichage des contrôles est observé).
"""

import contextlib
import io
import shlex
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.management import load_command_class
from django.test import SimpleTestCase, override_settings

UNITS = Path(settings.BASE_DIR) / "deploy" / "systemd"
# Réglage d'annuaire incomplet : resco.W101 pour chaque variable manquante.
FAULTY_LDAP = {
    "RESCO_LDAP_URI": "ldaps://dc1.ville.fr",
    "RESCO_LDAP_CA_FILE": "",
    "RESCO_LDAP_BIND_DN": "",
    "RESCO_LDAP_BIND_PASSWORD": "",
    "RESCO_LDAP_BASE_DN": "",
    "RESCO_LDAP_AD_LOCKOUT_THRESHOLD": "",
    "RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES": "",
}


def exec_start_argv(unit):
    """Arguments de la commande de gestion de la ligne ExecStart de `unit` : ["manage.py", "<commande>", …]."""
    lines = [line for line in (UNITS / unit).read_text(encoding="utf-8").splitlines() if line.startswith("ExecStart=")]
    assert len(lines) == 1, lines
    words = shlex.split(lines[0].removeprefix("ExecStart="))
    return words[words.index("manage.py") :]


def run_like_systemd(argv, app):
    """Lance la commande comme le ferait systemd (analyse des options et contrôles de Django compris), sans
    exécuter son traitement. Renvoie la sortie d'erreur."""
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        command = load_command_class(app, argv[1])  # la commande garde la sortie d'erreur du moment de sa création
        with mock.patch.object(type(command), "handle", return_value=None):
            command.run_from_argv(argv)
    return stderr.getvalue()


@override_settings(**FAULTY_LDAP)
class ScheduledTasksChecksTests(SimpleTestCase):
    def test_le_reglage_fautif_produit_bien_des_avertissements(self):
        # Témoin : sans l'option, la commande affiche les avertissements (ce que le test suivant doit éviter).
        argv = [word for word in exec_start_argv("resco-scheduler.service") if word != "--skip-checks"]
        self.assertIn("resco.W101", run_like_systemd(argv, "notifications"))

    def test_resco_scheduler_ne_repete_pas_les_controles(self):
        argv = exec_start_argv("resco-scheduler.service")
        self.assertEqual(argv[:2], ["manage.py", "run_scheduled"])
        self.assertIn("--skip-checks", argv)
        self.assertNotIn("resco.W101", run_like_systemd(argv, "notifications"))

    def test_resco_purge_ne_repete_pas_les_controles(self):
        argv = exec_start_argv("resco-purge.service")
        self.assertEqual(argv[:2], ["manage.py", "purge_data"])
        self.assertIn("--skip-checks", argv)
        self.assertNotIn("resco.W101", run_like_systemd(argv, "notifications"))
