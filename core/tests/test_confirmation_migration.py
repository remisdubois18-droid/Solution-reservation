"""Migration 0008 (confirmation par e-mail) : aller-retour ; au retour, les réservations en attente sont annulées
(une ancienne version ne connaît pas ce statut et les laisserait bloquer leur créneau pour toujours)."""

import datetime as dt

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from core import timeutils
from core.models import Booking
from core.tests.factories import make_booking, make_teacher, next_weekday

# Migration précédente dans la chaîne fusionnée 0006 → 0007 → 0008.
BEFORE = [("core", "0007_sessions_simultanees")]


class ConfirmationMigrationTests(TransactionTestCase):
    def setUp(self):
        self.executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate, None)

    def migrate(self, targets):
        self.executor.loader.build_graph()
        self.executor.migrate(targets or self.executor.loader.graph.leaf_nodes())
        self.executor.loader.build_graph()

    def column_exists(self, table, column):
        with connection.cursor() as cursor:
            return column in [c.name for c in connection.introspection.get_table_description(cursor, table)]

    def test_aller_retour(self):
        teacher = make_teacher()
        pending = make_booking(
            teacher,
            next_weekday(1, hour=10),
            status=Booking.Status.PENDING,
            confirm_by=timeutils.now() + dt.timedelta(minutes=30),
        )
        confirmed = make_booking(teacher, next_weekday(1, hour=11), email="b@example.invalid")
        self.migrate(BEFORE)
        self.assertFalse(self.column_exists("core_booking", "confirm_by"))
        self.assertFalse(self.column_exists("core_sitesettings", "require_email_confirmation"))
        with connection.cursor() as cursor:
            cursor.execute("SELECT id, status FROM core_booking ORDER BY id")
            statuses = dict(cursor.fetchall())
        self.assertEqual(statuses, {pending.pk: "cancelled", confirmed.pk: "confirmed"})
        self.migrate(None)
        self.assertTrue(self.column_exists("core_booking", "confirm_by"))
        self.assertEqual(Booking.objects.get(pk=pending.pk).status, Booking.Status.CANCELLED)


class ConfirmationMigrationQueueTests(ConfirmationMigrationTests):
    def test_retour_arriere_retire_les_demandes_en_file(self):
        from core.models import OutboundEmail

        teacher = make_teacher()
        pending = make_booking(
            teacher, next_weekday(1, hour=10), status=Booking.Status.PENDING,
            confirm_by=timeutils.now() + dt.timedelta(minutes=30),
        )
        OutboundEmail.objects.create(kind="family_confirm_request", dedupe_key="x", to_address="a@example.invalid",
                                     subject="s", body_text="b", booking=pending)
        self.migrate(BEFORE)
        with connection.cursor() as cursor:
            cursor.execute("SELECT status FROM core_outboundemail WHERE dedupe_key = 'x'")
            self.assertEqual(cursor.fetchone()[0], "cancelled")
