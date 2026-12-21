"""Révoque et réémet les liens personnels des familles, après une fuite des clés (audit AUT-04).

Usage :
    resco-manage reissue_links --essai                 compte, sans rien modifier ni envoyer
    resco-manage reissue_links [--yes]                 révoque et réémet les liens des rendez-vous à venir
    resco-manage reissue_links --revoquer-les-autres   en plus, révoque sans nouvel envoi les liens encore actifs des
                                                       rendez-vous passés ou annulés
    resco-manage reissue_links --depuis 'AAAA-MM-JJTHH:MM:SS+01:00'
                                                       reprise après une interruption : laisse tels quels les
                                                       rendez-vous dont le lien a été réémis depuis cet instant
                                                       (affiché par la commande au début de l'opération)

À lancer APRÈS avoir changé RESCO_LINK_KEY dans /etc/resco/resco.env et redémarré le service (procédure :
docs/exploitation/incident.md, §6.3, ligne « Fuite de /etc/resco/resco.env avec la base »). Changer la clé seule ne
coupe AUCUN lien déjà calculé : la vérification d'un lien se fait par l'empreinte gardée en base, que la clé ne change
pas. Seule la révocation coupe un lien ; la nouvelle clé garantit que les nouveaux liens ne peuvent pas être recalculés
avec l'ancienne. Détail : core/services/links_reissue.py.
"""

import datetime as dt

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core.services import links_reissue


class Command(BaseCommand):
    help = (
        "Révoque les liens personnels des rendez-vous à venir et envoie un nouveau lien aux familles "
        "(après une fuite de RESCO_LINK_KEY avec la base). --essai : compte sans rien modifier."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--essai", action="store_true", help="Compter seulement : rien n'est révoqué, rien n'est envoyé."
        )
        parser.add_argument(
            "--revoquer-les-autres",
            action="store_true",
            help="Révoquer aussi, sans nouvel envoi, les liens encore actifs des rendez-vous passés ou annulés.",
        )
        parser.add_argument(
            "--depuis",
            metavar="INSTANT",
            help=(
                "Reprise après une interruption : instant de début affiché par la commande interrompue ; les "
                "rendez-vous dont le lien a été réémis depuis ne reçoivent pas de second lien."
            ),
        )
        parser.add_argument("--yes", action="store_true", help="Ne pas demander de confirmation.")

    def handle(self, *args, **options):
        dry_run = options["essai"]
        revoke_others = options["revoquer_les_autres"]
        since = self._instant(options["depuis"]) if options["depuis"] else None
        if not settings.RESCO_LINK_KEY:
            self.stderr.write(
                "Attention : RESCO_LINK_KEY est vide, les liens sont calculés avec RESCO_SECRET_KEY. Après une fuite, "
                "renseignez d'abord une NOUVELLE RESCO_LINK_KEY dans /etc/resco/resco.env et redémarrez le service."
            )
        preview = links_reissue.reissue(dry_run=True, revoke_others=revoke_others, since=since)
        self._write_counts(preview, title="Essai : rien n'a été modifié ni envoyé." if dry_run else "À faire :")
        if dry_run:
            return
        if preview.reissued == 0 and preview.other_links_revoked == 0:
            self.stdout.write("Aucun lien à réémettre ni à révoquer.")
            return
        if not options["yes"] and not self.confirmed():
            raise CommandError("Opération annulée : aucun lien n'a été révoqué, aucun e-mail n'est parti.")
        # Instant pris APRÈS la confirmation : un rendez-vous commencé pendant l'attente n'est plus « à venir ».
        started = timezone.now()
        self.stdout.write(
            f"Début de l'opération : {started.isoformat(timespec='seconds')}. Si elle est interrompue, relancez-la "
            f"avec --depuis '{started.isoformat(timespec='seconds')}' : les familles déjà servies ne recevront pas "
            "de second lien."
        )
        report = links_reissue.reissue(revoke_others=revoke_others, now=started, since=since or started)
        self._write_counts(report, title="Fait :")
        if report.failed:
            raise CommandError(
                f"{len(report.failed)} rendez-vous en échec (liens inchangés) : {', '.join(report.failed)}. Relancez "
                f"avec --depuis '{(since or started).isoformat(timespec='seconds')}' (seuls les rendez-vous pas "
                "encore servis sont traités), ou utilisez « Révoquer le lien », avec l'envoi d'un nouveau lien, sur "
                "leur fiche."
            )

    @staticmethod
    def _instant(text):
        try:
            value = dt.datetime.fromisoformat(text)
        except ValueError:
            raise CommandError(
                f"--depuis : instant illisible ({text!r}) ; recopiez celui affiché par la commande."
            ) from None
        if timezone.is_naive(value):
            value = timezone.make_aware(value)
        if value > timezone.now():
            raise CommandError("--depuis : cet instant est dans le futur ; recopiez celui affiché par la commande.")
        return value

    def _write_counts(self, report, *, title):
        write = self.stdout.write
        write(title)
        write(f"  {report.new_link_emails} rendez-vous confirmé(s) : lien révoqué, nouveau lien envoyé par e-mail.")
        write(
            f"  {report.confirmation_requests} réservation(s) en attente de confirmation : lien révoqué, nouvelle "
            "demande de confirmation envoyée."
        )
        if report.without_email:
            write(
                f"  {report.without_email} rendez-vous sans adresse e-mail : lien révoqué et réémis, rien n'est envoyé "
                "(la famille l'obtient auprès du conservatoire)."
            )
        if report.already_reissued:
            write(f"  {report.already_reissued} rendez-vous déjà servis depuis --depuis : laissés tels quels.")
        if report.changed_meanwhile:
            write(
                f"  {report.changed_meanwhile} rendez-vous changé(s) pendant l'opération (lien révoqué par un agent, "
                "annulation…) : laissés tels quels."
            )
        if report.revoked_by_staff:
            write(
                f"  {report.revoked_by_staff} rendez-vous dont un agent a révoqué le lien : laissés tels quels "
                "(aucun lien actif)."
            )
        if report.other_links_revoked:
            write(f"  {report.other_links_revoked} rendez-vous passé(s) ou annulé(s) : lien révoqué, sans envoi.")
        elif report.others_with_active_link:
            write(
                f"  {report.others_with_active_link} rendez-vous passé(s) ou annulé(s) avec un lien encore actif : "
                "non traités (option --revoquer-les-autres pour les révoquer sans nouvel envoi)."
            )

    @staticmethod
    def confirmed():
        try:
            answer = input("Tapez « oui » pour révoquer ces liens et envoyer les nouveaux aux familles : ")
        except EOFError:
            raise CommandError("Aucune confirmation possible sans terminal : ajoutez --yes pour confirmer.") from None
        return answer.strip().lower() in {"oui", "o", "yes", "y"}
