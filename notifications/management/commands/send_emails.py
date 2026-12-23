"""Envoi des e-mails en attente dans la file (EF-16).

Usage :
    python manage.py send_emails [--limit N] [--dry-run]

Normalement lancée toutes les minutes par `run_scheduled` (minuteur systemd).
"""

from django.core.management.base import CommandError

from notifications import services
from notifications.management.base import NotificationCommand


class Command(NotificationCommand):
    help = "Envoie les e-mails en attente (par lots de 50, avec nouvelles tentatives en cas de panne)."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=None, help="Nombre maximal de messages à traiter.")
        parser.add_argument(
            "--dry-run", action="store_true", help="Mode essai : indique ce qui partirait, sans rien envoyer."
        )

    def handle(self, *args, **options):
        limit = options["limit"]
        if limit is not None and limit < 1:
            raise CommandError("--limit doit être un nombre supérieur ou égal à 1.")
        report = services.send_pending_emails(limit=limit, dry_run=options["dry_run"])

        if report.locked:
            self.say("Un autre envoi est déjà en cours : rien à faire pour cette exécution.")
        elif report.paused:
            self.say("Envoi suspendu quelques minutes : le serveur de messagerie n'a pas répondu à temps.")
        elif report.dry_run:
            self.say(f"Mode essai : {report.sent} message(s) seraient envoyés, {report.cancelled} seraient annulés.")
        else:
            # Mêmes états que la page « E-mails » de l'administration : « En attente » (nouvel essai programmé),
            # « En échec » (après MAX_ATTEMPTS tentatives : à renvoyer ou à annuler depuis cette page).
            self.say(
                f"E-mails : {report.sent} envoyé(s), {report.retry} en attente d'un nouvel essai, "
                f"{report.failed} en échec (après {services.MAX_ATTEMPTS} essais ou refus définitif), "
                f"{report.cancelled} annulé(s)."
            )
            if report.smtp_down:
                self.say("Le serveur de messagerie est injoignable : nouvel essai à la prochaine exécution.")
            if report.timed_out:
                self.say("Le serveur de messagerie n'a pas répondu à temps : envoi arrêté, nouvel essai plus tard.")
            if report.out_of_time:
                self.say("Durée d'envoi atteinte : les messages restants partiront à la prochaine exécution.")
