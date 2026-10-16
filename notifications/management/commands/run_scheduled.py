"""Tâche du minuteur systemd (toutes les minutes) : e-mails, rappels, récapitulatifs.

Usage :
    python manage.py run_scheduled

Exemple de minuteur systemd (toutes les minutes), avec le service associé :
    [Timer]
    OnCalendar=*-*-* *:*:00
    AccuracySec=5s
    [Service]
    ExecStart=/opt/resco/.venv/bin/python manage.py run_scheduled -v 0 --skip-checks

L'option `-v 0` supprime le résumé affiché à chaque passage : le journal du serveur ne contient alors que ce
qui s'est réellement passé (messages envoyés, pannes). Sans cette option, le résumé détaillé est affiché.
L'option `--skip-checks` évite de répéter chaque minute les contrôles de Django (par exemple les avertissements
resco.W101 d'un réglage d'annuaire fautif), déjà faits à l'installation et à chaque mise à jour.

Enchaîne : envoi de la file → mise en file des rappels → mise en file des
récapitulatifs → nouvel envoi (pour que les messages créés à l'instant partent
sans attendre la minute suivante). Chaque étape est isolée : si l'une échoue,
l'erreur est journalisée et les suivantes sont quand même exécutées. Le code de
sortie est alors différent de 0, ce qui signale l'incident à la supervision.
"""

import logging
import time

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection

from notifications import services
from notifications.management.base import NotificationCommand

logger = logging.getLogger("resco.notifications")

# (commande, libellé affiché)
STEPS = [
    ("send_emails", "envoi de la file"),
    ("schedule_reminders", "rappels"),
    ("send_digests", "récapitulatifs"),
    ("send_emails", "envoi des messages créés par les étapes précédentes"),
]


class Command(NotificationCommand):
    help = "Enchaîne l'envoi des e-mails, les rappels et les récapitulatifs (commande du minuteur, chaque minute)."

    def handle(self, *args, **options):
        started = time.monotonic()
        with services.advisory_lock(services.LOCK_RUN) as acquired:
            if not acquired:
                logger.warning("run_scheduled : une exécution précédente est encore en cours, rien à faire.")
                self.say("Une exécution précédente est encore en cours : rien à faire cette fois-ci.")
                return
            failures = []
            for position, (name, label) in enumerate(STEPS, start=1):
                try:
                    call_command(name, verbosity=self.verbosity, stdout=self.stdout, stderr=self.stderr)
                except Exception as exc:  # une étape en échec ne doit pas bloquer les suivantes
                    failures.append(f"{position}. {name}")
                    logger.exception("Étape « %s » (%s) en échec.", name, label)
                    self.stderr.write(f"Échec de l'étape « {name} » ({label}) : {type(exc).__name__}")
                    self.reset_connection_if_broken()
        duration = time.monotonic() - started
        if failures:
            raise CommandError(f"{len(failures)} étape(s) en échec : {', '.join(failures)}.")
        self.say(f"Exécution terminée en {duration:.1f} s.")

    @staticmethod
    def reset_connection_if_broken():
        """Après une panne de base, Django ne referme pas toujours seul la connexion cassée : on la referme.

        La connexion suivante est ouverte automatiquement par l'étape d'après. (Si la connexion était vraiment
        perdue, PostgreSQL a déjà libéré le verrou de la commande avec elle.)
        """
        if not connection.in_atomic_block and connection.errors_occurred and not connection.is_usable():
            connection.close()
