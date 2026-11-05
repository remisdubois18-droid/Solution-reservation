"""Rapport « Annulations » : l'auteur de l'annulation n'est cherché que pour les rendez-vous annulés, une seule fois.

Constat qualite-code-performance#4 : la recherche du dernier événement « annulation » était faite pour CHAQUE
rendez-vous de la période (annulé ou non) et Django la recopiait trois fois dans la requête (famille, agent, système).
Sur une grosse base, PostgreSQL compilait en plus la requête à la volée (JIT), ce qui coûtait plus que le calcul : la
compilation à la volée est coupée pour les connexions de l'application (resco/settings.py).
"""

import datetime as dt

from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.models import BookingEvent
from reports import queries
from reports.tests.helpers import ReportsTestCase, Status, book, cancel_event, url

NOW = dt.datetime(2026, 5, 1, tzinfo=dt.timezone.utc)


class CancellationQueryTests(ReportsTestCase):
    def filters(self):
        return queries.Filters(
            first_day=dt.date(2026, 3, 1),
            last_day=dt.date(2026, 4, 30),
            teacher_ids=frozenset({self.alice.pk, self.bruno.pk}),
        )

    def test_historique_lu_une_seule_fois_et_pour_les_seuls_annules(self):
        with CaptureQueriesContext(connection) as context:
            queries.cancellations_by_teacher(self.filters(), NOW)
        sql = [query["sql"] for query in context.captured_queries]
        self.assertEqual(sum(text.count('FROM "core_bookingevent"') for text in sql), 1, sql)
        with_history = next(text for text in sql if 'FROM "core_bookingevent"' in text)
        self.assertIn("\"core_booking\".\"status\" = 'cancelled'", with_history)

    def test_dernier_auteur_et_auteur_inconnu(self):
        # Annulé deux fois dans l'historique (annulation, puis remise et nouvelle annulation) : le DERNIER auteur
        # compte. Un annulé sans événement « annulation » (données anciennes) n'a pas d'auteur connu.
        twice = book(self.alice, "2026-03-17", "14:00", Status.CANCELLED)
        cancel_event(twice, BookingEvent.ActorType.FAMILY)
        cancel_event(twice, BookingEvent.ActorType.SYSTEM)
        book(self.alice, "2026-03-17", "14:30", Status.CANCELLED)
        response = self.client.get(url("report", "annulations"), {"du": "2026-03-01", "au": "2026-04-30"})
        table = response.context["result"].tables[0]
        alice = next(row for row in table.rows if row["label"] == "Alice Martin")
        self.assertEqual(
            (alice["total"], alice["cancelled"], alice["by_family"], alice["by_staff"], alice["by_system"]),
            (11, 3, 1, 0, 1),
        )
        self.assertEqual(alice["unknown"], 1)
        self.assertEqual((table.total["cancelled"], table.total["unknown"]), (4, 1))
        self.assertContains(response, "Auteur inconnu")

    def test_sans_historique_les_annules_restent_comptes(self):
        rows = {row["teacher_id"]: row for row in queries.cancellations_by_teacher(self.filters(), NOW)}
        self.assertEqual((rows[self.alice.pk]["by_family"], rows[self.bruno.pk]["by_staff"]), (1, 1))
        BookingEvent.objects.all().delete()
        rows = {row["teacher_id"]: row for row in queries.cancellations_by_teacher(self.filters(), NOW)}
        for teacher in (self.alice, self.bruno):
            row = rows[teacher.pk]
            self.assertEqual((row["cancelled"], row["by_family"], row["by_staff"], row["by_system"]), (1, 0, 0, 0))


class JitTests(ReportsTestCase):
    def test_compilation_a_la_volee_coupee_pour_l_application(self):
        with connection.cursor() as cursor:
            cursor.execute("SHOW jit")
            self.assertEqual(cursor.fetchone()[0], "off")
