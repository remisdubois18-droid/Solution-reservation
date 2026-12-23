"""Migration 0042 (audit RGP-06) : la contrainte « jamais deux rendez-vous qui se chevauchent » laisse de côté les
rendez-vous anonymisés. Le retour arrière ne doit pas échouer quand des rendez-vous anonymisés se superposent (ils
sont tous ramenés au premier jour de leur mois) : la base garde la nouvelle contrainte, qui protège tout autant."""

import datetime as dt

from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from core.models import Booking
from core.tests.factories import make_booking, make_teacher, next_weekday

BEFORE = [("core", "0038_dpo_sans_agenda")]


class AnonymisationMigrationTests(TransactionTestCase):
    def setUp(self):
        self.executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate, None)

    def migrate(self, targets):
        self.executor.loader.build_graph()
        self.executor.migrate(targets or self.executor.loader.graph.leaf_nodes())
        self.executor.loader.build_graph()

    def test_aller_retour_avec_des_rendez_vous_anonymises_superposes(self):
        teacher = make_teacher()
        start = next_weekday(1, hour=10) - dt.timedelta(days=400)
        first = make_booking(teacher, start)
        second = make_booking(teacher, start + dt.timedelta(hours=1), email="b@example.invalid")
        moment = start.replace(day=1, hour=0, minute=0)
        Booking.objects.filter(pk__in=[first.pk, second.pk]).update(
            anonymized_at=moment, starts_at=moment, ends_at=moment + dt.timedelta(minutes=30)
        )
        self.migrate(BEFORE)  # ne lève rien
        # Les rendez-vous non anonymisés restent protégés après le retour arrière.
        third = make_booking(teacher, next_weekday(2, hour=10))
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_booking(teacher, third.starts_at, email="c@example.invalid")
        self.migrate(None)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_booking(teacher, third.starts_at, email="d@example.invalid")
