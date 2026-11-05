"""Index sur la date de l'historique des rendez-vous (constat qualite-code-performance#10).

Le récapitulatif des professeurs cherche chaque minute les événements des dernières 24 heures : sans index sur
« at », PostgreSQL relisait toute la table de l'historique, qui grossit avec les années.
"""

from django.db import connection
from django.test import TestCase

from core.models import BookingEvent


class BookingEventDateIndexTests(TestCase):
    def test_index_sur_la_date(self):
        with connection.cursor() as cursor:
            constraints = connection.introspection.get_constraints(cursor, BookingEvent._meta.db_table)
        indexed = [name for name, info in constraints.items() if info["index"] and info["columns"] == ["at"]]
        self.assertEqual(indexed, ["core_bookingevent_at_idx"])

    def test_la_recherche_des_dernieres_24_heures_utilise_l_index(self):
        # Sur une petite table, PostgreSQL préfère relire toute la table : on lui interdit ce choix pour vérifier
        # que l'index sert bien à la requête du récapitulatif (filtre sur une plage de dates).
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL enable_seqscan = off")
            cursor.execute(
                "EXPLAIN SELECT id FROM core_bookingevent WHERE at > now() - interval '1 day' AND at <= now()"
            )
            plan = "\n".join(row[0] for row in cursor.fetchall())
        self.assertIn("core_bookingevent_at_idx", plan)
