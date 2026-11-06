"""Nouvelle échéance des réservations en attente de confirmation, après une restauration de sauvegarde.

Usage :
    python manage.py extend_unconfirmed [--yes]

Lancée par scripts/restore.sh (dans les deux modes), après neutralize_mail_queue et AVANT le redémarrage des
minuteurs. Une réservation confirmée par la famille après la sauvegarde est de nouveau « en attente de
confirmation » dans la base restaurée, avec une échéance souvent passée : sans cette commande, le premier passage
du minuteur (run_scheduled, chaque minute) l'annulerait sans prévenir personne. Chaque réservation en attente reçoit
24 heures (jamais au-delà du début du rendez-vous) ; les agents la vérifient ensuite avec la famille
(core/services/confirmation.py, extend_after_restore ; docs/exploitation/sauvegarde-restauration.md, §6).
Sans réservation en attente (confirmation par e-mail jamais activée), la commande ne fait rien.
"""

from django.core.management.base import BaseCommand, CommandError

from core.models import Booking
from core.services import confirmation


class Command(BaseCommand):
    help = (
        "Donne une nouvelle échéance (24 heures) aux réservations en attente de confirmation "
        "(à lancer après une restauration, avant de redémarrer les minuteurs)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--yes", action="store_true", help="Ne pas demander de confirmation.")

    def handle(self, *args, **options):
        # Demandes prioritaires à confirmer comprises (confirmation.extend_after_restore les prolonge aussi).
        pending = Booking.objects.filter(status__in=Booking.AWAITING_STATUSES).count()
        self.stdout.write(f"{pending} réservation(s) en attente de confirmation.")
        if pending == 0:
            return
        if not options["yes"] and not self.confirmed():
            raise CommandError("Opération annulée : aucune réservation n'a été modifiée.")
        count = confirmation.extend_after_restore()
        self.stdout.write(
            f"{count} réservation(s) en attente reçoivent une nouvelle échéance : "
            f"{confirmation.RESTORE_GRACE_HOURS} heures, sans dépasser le début du rendez-vous."
        )
        self.stdout.write(
            "Certaines ont peut-être été confirmées par la famille après la sauvegarde : vérifiez-les avec les "
            "familles (liste « Réservations », filtre « En attente de confirmation »)."
        )

    @staticmethod
    def confirmed():
        try:
            answer = input("Tapez « oui » pour donner une nouvelle échéance à ces réservations : ")
        except EOFError:
            raise CommandError("Aucune confirmation possible sans terminal : ajoutez --yes pour confirmer.") from None
        return answer.strip().lower() in {"oui", "o", "yes", "y"}
