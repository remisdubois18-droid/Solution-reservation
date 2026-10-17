"""Annulation des réservations en ligne non confirmées à temps (confirmation par e-mail).

Usage :
    python manage.py expire_unconfirmed [--dry-run]

Lancée chaque minute par `run_scheduled` (première étape). Une réservation « en attente de confirmation » dont
l'échéance est passée est annulée : son créneau redevient libre et l'historique du rendez-vous le note.
Personne n'est prévenu (l'adresse n'a jamais été vérifiée, le professeur n'a jamais été averti).
Sans réservation en attente (confirmation par e-mail désactivée), la commande ne fait rien.
"""

from core.services import confirmation
from notifications.management.base import NotificationCommand


class Command(NotificationCommand):
    help = "Annule les réservations en ligne qui n'ont pas été confirmées par e-mail dans le délai."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run", action="store_true", help="Mode essai : compte les réservations à annuler, sans rien modifier."
        )

    def handle(self, *args, **options):
        count = confirmation.expire_overdue(dry_run=options["dry_run"])
        prefix = "Mode essai : " if options["dry_run"] else ""
        self.say(f"{prefix}Réservations non confirmées annulées : {count}.")
