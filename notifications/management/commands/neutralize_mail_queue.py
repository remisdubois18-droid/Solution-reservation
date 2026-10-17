"""Neutralisation de la file d'e-mails après une restauration de sauvegarde (EF-16).

Usage :
    python manage.py neutralize_mail_queue --before 2026-10-15T08:30:00+02:00 [--yes]

Procédure de restauration : 1) arrêter les minuteurs ; 2) restaurer la base ;
3) lancer cette commande avec l'instant de l'incident ; 4) lancer
extend_unconfirmed (confirmation par e-mail) ; 5) redémarrer les minuteurs.
scripts/restore.sh fait tout cela. Les messages « en attente » créés avant cet instant ont peut-être
déjà été expédiés par l'ancien serveur : ils sont annulés pour ne pas être
envoyés une seconde fois. Il en va de même des rappels et récapitulatifs qui ont
pu partir avant l'incident (voir services.neutralize_queue).
"""

import datetime as dt

from django.core.management.base import BaseCommand, CommandError

from core import timeutils
from notifications import services


class Command(BaseCommand):
    help = "Annule les e-mails en attente créés avant l'instant de l'incident (à lancer après une restauration)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--before",
            required=True,
            help="Instant de l'incident, au format ISO 8601 avec fuseau, par exemple 2026-10-15T08:30:00+02:00.",
        )
        parser.add_argument("--yes", action="store_true", help="Ne pas demander de confirmation.")

    def handle(self, *args, **options):
        before = timeutils.parse_iso_datetime(options["before"])
        if before is None:
            raise CommandError(
                "Instant invalide : indiquez une date et une heure ISO 8601 avec fuseau horaire, "
                "par exemple 2026-10-15T08:30:00+02:00."
            )
        if before > timeutils.now() + dt.timedelta(minutes=1):
            raise CommandError(
                "Cet instant est dans le futur : indiquez le moment de l'incident, pas un moment à venir "
                "(sinon tous les messages en attente seraient annulés)."
            )
        count = services.pending_before(before).count()
        self.stdout.write(f"{count} e-mail(s) en attente ont été créés avant {before.isoformat()}.")
        self.stdout.write(
            "Ils seront annulés, ainsi que les rappels et récapitulatifs qui ont pu partir avant l'incident "
            "(ils ne seront pas recréés)."
        )
        if not options["yes"] and not self.confirmed():
            raise CommandError("Opération annulée : aucun message n'a été modifié.")

        # On prend le même verrou que l'envoi : on ne neutralise pas la file pendant qu'elle est en train de partir.
        with services.advisory_lock(services.LOCK_SEND) as acquired:
            if not acquired:
                raise CommandError("Un envoi d'e-mails est en cours : arrêtez les minuteurs puis recommencez.")
            report = services.neutralize_queue(before)
        self.stdout.write(f"{report.cancelled} e-mail(s) en attente annulé(s).")
        self.stdout.write(
            f"{report.reminders} rappel(s) et {report.digests} récapitulatif(s) peut-être déjà envoyés "
            "ne seront pas recréés."
        )
        self.stdout.write(
            "Lancez ensuite extend_unconfirmed (réservations en attente de confirmation), "
            "puis redémarrez les minuteurs."
        )

    @staticmethod
    def confirmed():
        try:
            answer = input("Ces messages ne partiront jamais. Tapez « oui » pour confirmer : ")
        except EOFError:
            raise CommandError("Aucune confirmation possible sans terminal : ajoutez --yes pour confirmer.") from None
        return answer.strip().lower() in {"oui", "o", "yes", "y"}
