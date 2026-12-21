"""Droit à l'effacement : anonymise tout de suite les données d'une famille (RGPD, article 17).

Usage :
    python manage.py erase_personal_data --dossier DEM-2026-014 --reference ABCD2345
    python manage.py erase_personal_data --dossier DEM-2026-014 --email famille@example.fr [--cancel-future]

Le nom, le prénom, l'e-mail et le téléphone sont remplacés ; l'instrument (s'il est dans la liste officielle), le
statut, la durée et le mois sont conservés pour les statistiques (ils ne permettent plus d'identifier l'élève).
Un rendez-vous encore à venir est refusé, sauf avec --cancel-future (annulation sans e-mail).

Audit RGP-12 : le numéro de dossier du DPO (--dossier) est obligatoire. La commande crée le même reçu que la page
« Données personnelles » de l'administration (PrivacyRequest : numéro, date, références d'origine, nombres), visible
dans la liste des demandes traitées, et affiche les références à garder : c'est à partir de ces reçus que la
procédure de restauration fait rejouer les effacements. L'effacement et son reçu sont enregistrés ensemble (tout ou
rien). À utiliser après avoir vérifié l'identité du demandeur ; informer le DPO.
"""

from django.core.management.base import CommandError
from django.db import transaction

from administration import privacy
from administration.forms_rgpd import REQUEST_NUMBER_ERROR, normalize_request_number
from core.models import PrivacyRequest
from notifications import services
from notifications.management.base import NotificationCommand


class Command(NotificationCommand):
    help = "Efface (anonymise) à la demande les données personnelles d'un rendez-vous ou d'une adresse e-mail."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dossier",
            required=True,
            help="Numéro de la demande dans le dossier du DPO (par exemple DEM-2026-014), noté sur le reçu.",
        )
        parser.add_argument("--reference", help="Référence du rendez-vous (8 caractères).")
        parser.add_argument("--email", help="Adresse e-mail de contact : tous les rendez-vous de la famille.")
        parser.add_argument(
            "--cancel-future",
            action="store_true",
            help="Annule (sans e-mail) les rendez-vous à venir avant de les anonymiser.",
        )

    def handle(self, *args, **options):
        number = normalize_request_number(options["dossier"])
        search_by = PrivacyRequest.SearchBy.REFERENCE if options["reference"] else PrivacyRequest.SearchBy.EMAIL
        if number is None:
            raise CommandError(f"--dossier : {REQUEST_NUMBER_ERROR}")
        try:
            with transaction.atomic():
                report = services.erase_personal_data(
                    reference=options["reference"],
                    email=options["email"],
                    cancel_future=options["cancel_future"],
                    request_number=number,
                )
                receipt = PrivacyRequest.objects.create(
                    kind=PrivacyRequest.Kind.ERASURE,
                    request_number=number,
                    created_by=None,
                    created_by_name=PrivacyRequest.COMMAND_LABEL,
                    search_by=search_by,
                    counts=privacy.counts_for_receipt(report),
                    references=report.references,
                )
        except services.ErasureError as exc:
            raise CommandError(str(exc)) from exc
        self.say(f"Demande {number} : reçu n° {receipt.pk} enregistré (Administration, Données personnelles).")
        self.say(f"Rendez-vous anonymisés : {report.bookings}")
        self.say(f"  historique réduit : {report.events} ligne(s)")
        self.say(f"  liens personnels supprimés : {report.links}")
        self.say(f"  e-mails liés supprimés : {report.family_emails}")
        if report.cancelled:
            self.say(f"  rendez-vous à venir annulés : {report.cancelled}")
        # Toujours affichées, même avec -v 0 : sans elles, l'effacement ne pourrait pas être rejoué après une
        # restauration de sauvegarde.
        self.stdout.write(
            "Références d'origine à garder dans le dossier du DPO (pour refaire l'effacement après une "
            "restauration) : " + ", ".join(report.references)
        )
        self.say(
            "Les créneaux personnels de l'agenda ne sont pas modifiés : s'ils citent cette personne (titre ou note), "
            "corrigez-les ou supprimez-les depuis l'agenda."
        )
        self.say(
            "Pensez à informer le délégué à la protection des données et à tenir à jour le registre des demandes "
            "d'exercice des droits."
        )
