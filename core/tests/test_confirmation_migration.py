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


class ConfirmationMigrationMarkerTests(TransactionTestCase):
    """Revue E×F×G : retour arrière de la 0008 puis nouvelle mise à jour (cas normal après un correctif). Les colonnes
    recréées sont vides ; les réservations jamais confirmées, reconnues à leur motif d'annulation, doivent retrouver
    leur marque (confirm_by renseigné, confirmed_at vide) : anonymisation 30 jours après l'annulation et absence des
    rapports existants. Sans cela, l'adresse non vérifiée était gardée 12 mois."""

    def setUp(self):
        self.executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate, None)

    def migrate(self, targets):
        self.executor.loader.build_graph()
        self.executor.migrate(targets or self.executor.loader.graph.leaf_nodes())
        self.executor.loader.build_graph()

    def test_le_motif_recopie_dans_la_migration_est_celui_du_service(self):
        import importlib

        from core.services import confirmation

        migration = importlib.import_module("core.migrations.0008_confirmation_reservations")
        self.assertEqual(migration.SERVICE_EXPIRED_REASON, confirmation.EXPIRED_REASON)

    def test_aller_retour_aller_garde_la_marque_des_reservations_jamais_confirmees(self):
        from core.services import confirmation
        from notifications import services

        teacher = make_teacher()
        now = timeutils.now()
        past = now - dt.timedelta(minutes=5)
        expired = make_booking(
            teacher, next_weekday(1, hour=9), status=Booking.Status.CANCELLED, confirm_by=past, cancelled_at=past,
            cancellation_reason=confirmation.EXPIRED_REASON, email="adresse.inventee@tiers.invalid",
        )
        pending = make_booking(  # annulée par le retour arrière lui-même
            teacher, next_weekday(1, hour=10), status=Booking.Status.PENDING, confirm_by=now + dt.timedelta(minutes=30),
            email="b@example.invalid",
        )
        ordinary = make_booking(
            teacher, next_weekday(1, hour=11), status=Booking.Status.CANCELLED, cancelled_at=past,
            cancellation_reason="Absence du professeur", email="c@example.invalid",
        )
        confirmed_then_cancelled = make_booking(
            teacher, next_weekday(1, hour=12), status=Booking.Status.CANCELLED, confirm_by=past, confirmed_at=past,
            cancelled_at=now, cancellation_reason="Empêchement", email="d@example.invalid",
        )
        self.migrate(BEFORE)
        self.migrate(None)
        marks = {booking.pk: booking.never_confirmed for booking in Booking.objects.all()}
        self.assertEqual(
            marks, {expired.pk: True, pending.pk: True, ordinary.pk: False, confirmed_then_cancelled.pk: False}
        )
        restored = Booking.objects.get(pk=expired.pk)
        self.assertEqual(restored.confirm_by, restored.cancelled_at)
        self.assertIsNone(restored.confirmed_at)
        # Conséquence : anonymisée 30 jours après l'annulation (les rapports existants l'écartent par la même marque,
        # reports/queries.py : filtered_bookings).
        Booking.objects.filter(pk=expired.pk).update(cancelled_at=now - dt.timedelta(days=31))
        services.purge_old_data()
        self.assertIsNotNone(Booking.objects.get(pk=expired.pk).anonymized_at)
        self.assertIsNone(Booking.objects.get(pk=ordinary.pk).anonymized_at)
