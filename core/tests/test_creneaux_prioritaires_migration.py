"""Migration 0019 (créneaux prioritaires) : aller-retour ; au retour, les demandes prioritaires à confirmer sont
annulées avant que l'ancienne contrainte booking_no_overlap soit rétablie (elle les compterait comme des
rendez-vous à la même heure que le rendez-vous « Non » qu'elles visent)."""

import datetime as dt

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from core import timeutils
from core.models import Booking
from core.tests.factories import make_booking, make_teacher, next_weekday

BEFORE = [("core", "0018_instruments_liste_de_depart")]


class PriorityMigrationTests(TransactionTestCase):
    def setUp(self):
        self.executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate, None)

    def migrate(self, targets):
        self.executor.loader.build_graph()
        self.executor.migrate(targets or self.executor.loader.graph.leaf_nodes())
        self.executor.loader.build_graph()

    def columns(self, table):
        with connection.cursor() as cursor:
            return [c.name for c in connection.introspection.get_table_description(cursor, table)]

    def test_aller_retour_avec_une_demande_prioritaire(self):
        teacher = make_teacher()
        start = next_weekday(1, hour=14)
        no = make_booking(teacher, start, priority_answer="no", priority_reason="élèves qui préparent un examen")
        claim = make_booking(
            teacher, start, email="oui@example.invalid", status=Booking.Status.CLAIM, priority_answer="yes",
            confirm_by=timeutils.now() + dt.timedelta(minutes=30),
        )
        self.migrate(BEFORE)
        self.assertNotIn("priority_answer", self.columns("core_booking"))
        self.assertNotIn("replace_hours", self.columns("core_availabilityexception"))
        self.assertNotIn("priority_replace_hours", self.columns("core_sitesettings"))
        with connection.cursor() as cursor:
            cursor.execute("SELECT id, status FROM core_booking ORDER BY id")
            self.assertEqual(dict(cursor.fetchall()), {no.pk: "confirmed", claim.pk: "cancelled"})
        self.migrate(None)
        self.assertIn("priority_answer", self.columns("core_booking"))
        self.assertEqual(Booking.objects.get(pk=claim.pk).status, Booking.Status.CANCELLED)
