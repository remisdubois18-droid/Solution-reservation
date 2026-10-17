"""Essai à blanc du retour arrière des migrations, utilisé par deploy/rollback.sh et deploy/upgrade.sh.

Pourquoi : « sqlmigrate --backwards » (scripts/lib/common.sh, check_reversible) ne voit que le CODE des migrations.
Certaines annulations sont pourtant refusées par les DONNÉES : core 0005 tant qu'un compte est en mode « Compte
Microsoft » (la contrainte d'origine l'interdit), core 0004 si un secret de double authentification est illisible
(clé retirée de RESCO_TOTP_OLD_KEYS, valeur altérée). Sans cet essai, rollback.sh arrêtait le site, puis l'annulation
échouait : site arrêté jusqu'à une intervention, et parfois schéma à moitié défait.

Ce que fait la commande : les migrations sont annulées POUR DE VRAI, dans l'ordre de reverse_migrations, mais dans UNE
SEULE transaction, puis tout est défait (exception levée exprès) : rien n'est modifié, quel que soit le résultat.
Elle tourne pendant que le site est en service : les verrous pris sur les tables (quelques dixièmes de seconde)
n'attendent jamais plus de 5 secondes (lock_timeout) ; un délai dépassé est un refus (on ne devine pas), et
l'essai peut être relancé à un moment plus calme.

Usage : manage.py essai_retour_arriere core=0003_blocage_annulation_masse [autre_application=zero …]
Code de sortie : 0 si le retour arrière passerait, 1 (message) sinon.
"""

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor


class _DryRunDone(Exception):  # noqa: N818 — signal interne, pas une erreur
    """Levée exprès à la fin de l'essai pour annuler toute la transaction."""


class Command(BaseCommand):
    help = "Vérifie, sans rien modifier, que le retour arrière des migrations passerait (deploy/rollback.sh)."

    def add_arguments(self, parser):
        parser.add_argument(
            "cibles",
            nargs="+",
            metavar="application=migration",
            help="Application et migration à atteindre (« zero » : retirer toutes ses migrations), dans l'ordre.",
        )

    def handle(self, *args, **options):
        targets = []
        for text in options["cibles"]:
            app, sep, name = text.partition("=")
            if not sep or not app or not name:
                raise CommandError(f"Cible mal écrite : « {text} » (attendu : application=migration).")
            targets.append((app, None if name == "zero" else name))
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    # Site en service : ne jamais bloquer longtemps les requêtes des agents et des familles.
                    cursor.execute("SET LOCAL lock_timeout = '5s'")
                for target in targets:
                    # Un exécuteur neuf par application : il relit l'état des migrations dans la transaction.
                    MigrationExecutor(connection).migrate([target])
                raise _DryRunDone
        except _DryRunDone:
            pass
        except Exception as error:  # noqa: BLE001 — tout refus est rapporté ; rien n'a été modifié
            first_line = (str(error).strip().splitlines() or [type(error).__name__])[0]
            raise CommandError(
                f"Le retour arrière serait refusé ({type(error).__name__} : {first_line}). Rien n'a été modifié. "
                "S'il s'agit d'un délai de verrou dépassé (« lock timeout »), relancez à un moment plus calme."
            ) from error
        described = ", ".join(f"« {app} » jusqu'à « {name or 'zero'} »" for app, name in targets)
        self.stdout.write(f"Retour arrière possible : {described} (essai annulé, rien n'a été modifié).")
