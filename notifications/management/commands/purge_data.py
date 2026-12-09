"""Conservation des données : anonymisation et purge automatiques (EF-20, ENF-06).

Usage :
    python manage.py purge_data [--dry-run] [--verbose]

À lancer chaque nuit (minuteur systemd, par exemple OnCalendar=*-*-* 03:15:00 avec
Persistent=true pour rattraper une nuit où le serveur était éteint). Les durées se
règlent dans les paramètres du site (conservation des données personnelles et des journaux).
Cette commande n'est PAS appelée par run_scheduled.
"""

from notifications import services
from notifications.management.base import NotificationCommand


class Command(NotificationCommand):
    help = (
        "Anonymise les anciens rendez-vous, supprime les anciens créneaux personnels de l'agenda et les journaux et "
        "files périmés."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run", action="store_true", help="Mode essai : indique ce qui serait traité, sans rien modifier."
        )
        parser.add_argument(
            "--verbose", action="store_true", help="Affiche aussi la référence de chaque rendez-vous anonymisé."
        )

    def handle(self, *args, **options):
        report = services.purge_old_data(dry_run=options["dry_run"])
        if report.locked:
            self.say("Une autre purge est déjà en cours : rien à faire pour cette exécution.")
            return
        verb = "seraient" if report.dry_run else "ont été"
        if report.dry_run:
            self.say("Mode essai : rien n'est modifié.")
        self.say(f"Rendez-vous anonymisés : {report.bookings}")
        if options["verbose"]:
            for reference in report.references:
                self.say(f"  - {reference}")
        self.say(f"  historique expurgé : {report.events} ligne(s)")
        self.say(f"  liens personnels supprimés : {report.links}")
        self.say(f"  e-mails liés supprimés : {report.family_emails}")
        self.say(f"Créneaux personnels de l'agenda : {report.personal_slots} supprimé(s)")
        self.say(f"Journal de sécurité : {report.security_events} entrée(s) supprimée(s)")
        self.say(f"Journal des consultations : {report.access_logs} entrée(s) supprimée(s)")
        self.say(f"Adresses bloquées : {report.blocked_addresses} adresse(s) débloquée(s)")
        self.say(f"Compteurs de limitation de débit : {report.rate_limits} supprimé(s)")
        self.say(f"Défis anti-robot expirés : {report.challenges} supprimé(s)")
        self.say(f"Anciens e-mails de la file : {report.old_emails} supprimé(s)")
        self.say(f"Purge terminée : ces données {verb} traitées.")
