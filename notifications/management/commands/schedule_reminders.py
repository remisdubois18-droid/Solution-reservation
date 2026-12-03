"""Mise en file des rappels de rendez-vous (EF-16).

Usage :
    python manage.py schedule_reminders [--dry-run]

Le délai (nombre d'heures avant le rendez-vous) se règle dans les paramètres du
site ; 0 désactive les rappels. Les règles détaillées sont dans
notifications/services.py, fonction queue_reminders.
"""

from notifications import services
from notifications.management.base import NotificationCommand


class Command(NotificationCommand):
    help = (
        "Met en file les rappels des rendez-vous qui approchent (délai choisi dans les Réglages, « Réservation et "
        "rappels »)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run", action="store_true", help="Mode essai : indique ce qui serait mis en file, sans rien écrire."
        )

    def handle(self, *args, **options):
        report = services.queue_reminders(dry_run=options["dry_run"])
        if report.locked:
            self.say("Une autre mise en file est déjà en cours : rien à faire pour cette exécution.")
        elif report.disabled:
            self.say("Rappels désactivés dans les Réglages, « Réservation et rappels » (délai de 0 heure).")
        else:
            prefix = "Mode essai : " if report.dry_run else ""
            self.say(
                f"{prefix}Rappels : {report.queued} mis en file, {report.already_queued} déjà préparés, "
                f"{report.too_late} sans rappel (réservation ou déplacement trop proche du rendez-vous)."
            )
