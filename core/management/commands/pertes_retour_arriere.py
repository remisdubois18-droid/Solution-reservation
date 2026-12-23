"""Ce qu'un retour à une version précédente fait perdre, dit en clair avant la confirmation (deploy/rollback.sh).

Pourquoi : annuler une migration supprime ce qu'elle avait ajouté, réglages compris. Des protections choisies par un
administrateur cessaient alors de s'appliquer sans que rien ne le dise.

La commande lit seulement la base : elle affiche une phrase par réglage réellement utilisé, et rien s'il n'y a rien à
perdre. Toute migration de `core` à partir de la 0039 (version 1.5.0) figure dans LOSSES ou dans NOTHING_LOST (test
core/tests/test_pertes_retour_arriere.py) : à compléter avec chaque nouvelle migration.

Usage : manage.py pertes_retour_arriere core.0050_renvoi_des_liens [core.0049_… …]   (migrations à annuler)
"""

from django.core.management.base import BaseCommand
from django.db.models import F

from core.models import FamilyRequest, Profile, SiteSettings
from core.permissions import Level
from core.services import school_closure


def _waiting_requests():
    count = FamilyRequest.objects.filter(handled_at__isnull=True, booking__anonymized_at__isnull=True).count()
    if count:
        yield (
            f"Demandes des familles sur leurs données ({count} en attente) : à traiter avant ce retour ; la purge de "
            "nuit de l'ancienne version ne les attend pas et peut les effacer avec leur rendez-vous."
        )


def _accessibility():
    site = SiteSettings.load()
    names = ("auditor", "non_compliant", "pages", "test_environment", "tools")
    if any(getattr(site, f"accessibility_{name}") for name in names):
        yield (
            "Déclaration d'accessibilité : les auditeurs, contenus non accessibles, pages vérifiées, outils et "
            "environnement de test saisis sont effacés."
        )
    # La 1.4.2 (dernière version sans la migration 0039) ne garde pas les rendez-vous d'une demande en attente.
    yield from _waiting_requests()


def _profiles():
    names = list(
        Profile.objects.filter(can_book=False)
        .exclude(bookings=Level.NONE)
        .order_by("name")
        .values_list("name", flat=True)
    )
    if names:
        yield (
            f"Profils limités à la consultation : ils peuvent de nouveau saisir des rendez-vous ({', '.join(names)})."
        )


def _links():
    days = SiteSettings.load().personal_link_days
    if days:
        yield (
            f"Lien personnel des familles : la validité de {days} jour(s) après le rendez-vous est effacée ; les liens "
            "marchent de nouveau jusqu'à l'anonymisation."
        )


def _school_closures():
    count = len(school_closure.upcoming_groups())
    if count:
        yield (
            f"Fermetures de l'établissement ({count} en cours ou à venir) : elles restent, mais comme des fermetures "
            "séparées de chaque professeur ; « Rouvrir pour tous » ne les connaît plus, même après une nouvelle mise à "
            "jour."
        )


def _min_notice():
    hours = SiteSettings.load().booking_min_notice_hours
    if hours:
        yield (
            f"Délai minimal de réservation en ligne ({hours} heure(s)) : effacé ; les familles peuvent de nouveau "
            "réserver jusqu'au dernier moment."
        )


def _requests():
    pending = FamilyRequest.objects.filter(handled_at__isnull=True, booking__anonymized_at__isnull=True)
    count = pending.exclude(email="").exclude(email=F("booking__email")).count()
    if count:
        yield (
            f"Demandes des familles sur leurs données ({count} en attente dont l'adresse a été corrigée depuis) : à "
            "traiter avant la prochaine purge de nuit, qui n'attendra plus pour les rendez-vous de l'ancienne adresse."
        )


# Numéro de la migration → ce que son annulation fait perdre.
LOSSES = {
    "0039": _accessibility,
    "0041": _profiles,
    "0043": _links,
    "0046": _school_closures,
    "0048": _min_notice,
    "0051": _requests,
}
# Migrations antérieures à la 0039, ou d'une autre application : pas de détail, une phrase générale.
OLDER = (
    "Ce retour va plus loin que la version 1.4.2 : d'autres réglages, propres aux versions quittées, sont perdus aussi "
    "(CHANGELOG.md, « Mise à jour » de chacune)."
)
# Rien à dire à l'administrateur : règle de la base, libellé, compteur technique, valeur recalculée.
NOTHING_LOST = {"0040", "0042", "0044", "0045", "0047", "0049", "0050"}


class Command(BaseCommand):
    help = "Dit ce que l'annulation de ces migrations fait perdre (deploy/rollback.sh). Ne modifie rien."

    def add_arguments(self, parser):
        parser.add_argument("migrations", nargs="+", metavar="application.migration")

    def handle(self, *args, **options):
        known = []
        older = False
        for label in options["migrations"]:
            app, _sep, name = label.partition(".")
            number = name[:4]
            if app == "core" and (number in LOSSES or number in NOTHING_LOST):
                known.append(number)
            else:
                older = True
        if "0039" in known:  # toutes les demandes en attente sont déjà annoncées
            known = [number for number in known if number != "0051"]
        for number in sorted(known):
            for sentence in LOSSES[number]() if number in LOSSES else ():
                self.stdout.write(sentence)
        if older:
            self.stdout.write(OLDER)
