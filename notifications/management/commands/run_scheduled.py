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

Enchaîne : annulation des réservations non confirmées à temps (étape 0,
confirmation par e-mail) → liens personnels redemandés par les familles (étape 0 bis)
→ envoi de la file → mise en file des rappels → mise en
file des récapitulatifs → nouvel envoi (pour que les messages créés à l'instant partent
sans attendre la minute suivante). Chaque étape est isolée : si l'une échoue,
l'erreur est journalisée et les suivantes sont quand même exécutées. Le code de
sortie est alors différent de 0, ce qui signale l'incident à la supervision.
"""

import logging
import time

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection

from core.services import confirmation, link_resend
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
            self.expire_unconfirmed(failures)
            self.resend_links(failures)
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

    def expire_unconfirmed(self, failures):
        """Étape 0 : annule les réservations en ligne non confirmées à temps (core/services/confirmation.py).

        Appelée directement (pas par call_command) et AVANT l'envoi : une demande de confirmation devenue inutile
        est retirée de la file avant de partir. Sans réservation en attente, une seule requête, rien d'autre.
        Isolée comme les autres étapes : une panne ici n'empêche pas l'envoi des e-mails.
        """
        try:
            count = confirmation.expire_overdue()
        except Exception as exc:  # même règle que les étapes suivantes
            failures.append("0. expire_unconfirmed")
            logger.exception("Étape « expire_unconfirmed » (réservations non confirmées) en échec.")
            self.stderr.write(
                f"Échec de l'étape « expire_unconfirmed » (réservations non confirmées) : {type(exc).__name__}"
            )
            self.reset_connection_if_broken()
            return
        if count:
            self.say(f"Réservations non confirmées annulées : {count}.")

    def resend_links(self, failures):
        """Étape 0 bis : demandes « Recevoir de nouveau mes liens » (core/services/link_resend.py).

        Faite ici, hors de la requête de la famille, pour que la page réponde la même chose, dans le même temps,
        que l'adresse soit connue ou non. Avant l'envoi : les e-mails mis en file partent dans la même minute. Sans
        demande en attente, une seule requête. Isolée comme les autres étapes.
        """
        try:
            count = link_resend.process_requests()
        except Exception as exc:  # même règle que les étapes suivantes
            failures.append("0 bis. resend_links")
            logger.error("Étape « resend_links » (renvoi des liens personnels) en échec : %s.", type(exc).__name__)
            self.stderr.write(f"Échec de l'étape « resend_links » (renvoi des liens personnels) : {type(exc).__name__}")
            self.reset_connection_if_broken()
            return
        if count:
            self.say(f"Liens personnels renvoyés à la demande des familles : {count}.")

    @staticmethod
    def reset_connection_if_broken():
        """Après une panne de base, Django ne referme pas toujours seul la connexion cassée : on la referme.

        La connexion suivante est ouverte automatiquement par l'étape d'après. (Si la connexion était vraiment
        perdue, PostgreSQL a déjà libéré le verrou de la commande avec elle.)
        """
        if not connection.in_atomic_block and connection.errors_occurred and not connection.is_usable():
            connection.close()
