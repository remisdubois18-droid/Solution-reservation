"""Mise en file des récapitulatifs quotidiens des professeurs (EF-17).

Usage :
    python manage.py send_digests [--dry-run]

Un professeur qui a coché « récapitulatif quotidien » reçoit au plus un message
par jour, à partir de l'heure qu'il a choisie, s'il y a quelque chose à lui dire.
"""

from notifications import services
from notifications.management.base import NotificationCommand


class Command(NotificationCommand):
    help = "Met en file le récapitulatif quotidien des professeurs qui l'ont demandé."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run", action="store_true", help="Mode essai : indique ce qui serait mis en file, sans rien écrire."
        )

    def handle(self, *args, **options):
        report = services.queue_digests(dry_run=options["dry_run"])
        if report.locked:
            self.say("Une autre mise en file est déjà en cours : rien à faire pour cette exécution.")
            return
        prefix = "Mode essai : " if report.dry_run else ""
        self.say(
            f"{prefix}Récapitulatifs : {report.queued} mis en file, {report.nothing_to_say} sans rien à dire, "
            f"{report.already_done} déjà faits aujourd'hui, {report.too_early} pas encore à l'heure."
        )
