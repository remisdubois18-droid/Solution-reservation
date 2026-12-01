"""Droit à l'effacement : anonymise tout de suite les données d'une famille (RGPD, article 17).

Usage :
    python manage.py erase_personal_data --reference ABCD2345
    python manage.py erase_personal_data --email famille@example.fr [--cancel-future]

Le nom, le prénom, l'e-mail et le téléphone sont remplacés ; l'instrument, la classe, le statut et
les dates sont conservés pour les statistiques (ils ne permettent plus d'identifier l'élève).
Un rendez-vous encore à venir est refusé, sauf avec --cancel-future (annulation sans e-mail).
À utiliser après avoir vérifié l'identité du demandeur ; informer le DPO.
"""

from django.core.management.base import CommandError

from notifications import services
from notifications.management.base import NotificationCommand


class Command(NotificationCommand):
    help = "Efface (anonymise) à la demande les données personnelles d'un rendez-vous ou d'une adresse e-mail."

    def add_arguments(self, parser):
        parser.add_argument("--reference", help="Référence du rendez-vous (8 caractères).")
        parser.add_argument("--email", help="Adresse e-mail de contact : tous les rendez-vous de la famille.")
        parser.add_argument(
            "--cancel-future",
            action="store_true",
            help="Annule (sans e-mail) les rendez-vous à venir avant de les anonymiser.",
        )

    def handle(self, *args, **options):
        try:
            report = services.erase_personal_data(
                reference=options["reference"], email=options["email"], cancel_future=options["cancel_future"]
            )
        except services.ErasureError as exc:
            raise CommandError(str(exc)) from exc
        self.say(f"Rendez-vous anonymisés : {report.bookings}")
        self.say(f"  historique expurgé : {report.events} ligne(s)")
        self.say(f"  liens personnels supprimés : {report.links}")
        self.say(f"  e-mails liés supprimés : {report.family_emails}")
        self.say(
            "Les créneaux personnels de l'agenda ne sont pas modifiés : s'ils citent cette personne (titre ou note), "
            "corrigez-les ou supprimez-les depuis l'agenda."
        )
        self.say(
            "Pensez à informer le délégué à la protection des données et à tenir à jour le registre des demandes "
            "d'exercice des droits."
        )
