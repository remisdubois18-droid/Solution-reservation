"""Contrôles en base (audit MET-05) : bornes et statuts vérifiés par PostgreSQL, garde-fou du calcul des créneaux,
migration qui signale les données invalides avant d'ajouter les contraintes."""

import datetime as dt
import importlib

from django.apps import apps as global_apps
from django.db import IntegrityError, connection, transaction
from django.db.models import CheckConstraint
from django.test import TestCase

from core.models import Booking, OutboundEmail, Teacher, WeeklyAvailability
from core.services import availability
from core.tests.factories import make_booking, make_teacher, next_weekday

migration = importlib.import_module("core.migrations.0039_controles_en_base")


def raw_update(table, column, value, pk):
    """Écrit une valeur sans passer par l'application (comme un import ou une correction à la main)."""
    table, column = connection.ops.quote_name(table), connection.ops.quote_name(column)
    with transaction.atomic(), connection.cursor() as cursor:
        # Noms de table et de colonne fixés par les tests ci-dessous (jamais une saisie) ; la valeur est un paramètre.
        cursor.execute(f"UPDATE {table} SET {column} = %s WHERE id = %s", [value, pk])  # noqa: S608


class ContraintesTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher("Alice Martin", duration=30, windows=((1, "14:00", "17:00"),))

    def assertRefused(self, table, column, value, pk):
        with self.assertRaises(IntegrityError):
            raw_update(table, column, value, pk)

    def test_duree_habituelle_entre_5_et_240(self):
        for value in (0, 4, 241):
            with self.subTest(value=value):
                self.assertRefused("core_teacher", "default_duration", value, self.teacher.pk)
        for value in (5, 240):
            raw_update("core_teacher", "default_duration", value, self.teacher.pk)

    def test_heure_du_recapitulatif_au_plus_23(self):
        self.assertRefused("core_teacher", "digest_hour", 24, self.teacher.pk)
        raw_update("core_teacher", "digest_hour", 23, self.teacher.pk)

    def test_jour_de_la_semaine_au_plus_6(self):
        rule = WeeklyAvailability.objects.get(teacher=self.teacher)
        self.assertRefused("core_weeklyavailability", "weekday", 7, rule.pk)
        raw_update("core_weeklyavailability", "weekday", 6, rule.pk)

    def test_statut_de_rendez_vous_connu(self):
        booking = make_booking(self.teacher, next_weekday(1, hour=14))
        self.assertRefused("core_booking", "status", "perdu", booking.pk)
        for status in Booking.Status.values:
            raw_update("core_booking", "status", status, booking.pk)

    def test_statut_d_e_mail_connu(self):
        email = OutboundEmail.objects.create(kind="test", dedupe_key="k1", to_address="a@example.invalid",
                                             subject="s", body_text="b")
        self.assertRefused("core_outboundemail", "status", "parti", email.pk)
        for status in OutboundEmail.Status.values:
            raw_update("core_outboundemail", "status", status, email.pk)

    def test_listes_ecrites_en_toutes_lettres_a_jour(self):
        """La classe Meta ne voit pas Status : les listes de statuts de la contrainte doivent rester complètes."""
        for model, name in ((Booking, "booking_status_valid"), (OutboundEmail, "outbound_email_status_valid")):
            constraint = next(c for c in model._meta.constraints if c.name == name)
            self.assertIsInstance(constraint, CheckConstraint)
            (_lookup, values), = constraint.condition.children
            with self.subTest(model=model.__name__):
                self.assertEqual(sorted(values), sorted(model.Status.values))
        self.assertEqual(sorted(migration.BOOKING_STATUSES), sorted(Booking.Status.values))
        self.assertEqual(sorted(migration.EMAIL_STATUSES), sorted(OutboundEmail.Status.values))


class GardeFouDureeTests(TestCase):
    def test_duree_nulle_ne_bloque_pas_le_calcul(self):
        """Avant : boucle sans fin (page bloquée). La valeur est forcée en mémoire, la base la refusant désormais."""
        teacher = make_teacher("Alice Martin", duration=30, windows=((1, "14:00", "17:00"),))
        teacher.default_duration = 0
        day = next_weekday(1).date()
        with self.assertLogs("core.services.availability", "ERROR"):
            slots = availability.free_slots_by_day(teacher, day, day, rules=[
                WeeklyAvailability(teacher=teacher, weekday=1, start_time=dt.time(14), end_time=dt.time(17))
            ])
        self.assertEqual(slots[day], [])


class MigrationSignaleTests(TestCase):
    def test_donnees_valides_rien_a_signaler(self):
        make_teacher("Alice Martin", duration=30, windows=((1, "14:00", "17:00"),))
        self.assertEqual(migration.invalid_rows(global_apps), [])
        migration.check_data(global_apps, None)

    def test_donnees_invalides_la_migration_s_arrete_et_les_cite(self):
        teacher = make_teacher("Alice Martin", duration=30)
        # Contrainte retirée le temps du test, pour simuler une base d'avant la migration.
        with connection.cursor() as cursor:
            cursor.execute("ALTER TABLE core_teacher DROP CONSTRAINT teacher_default_duration_bounds")
        raw_update("core_teacher", "default_duration", 0, teacher.pk)
        found = migration.invalid_rows(global_apps)
        self.assertEqual(found, [("professeur (core_teacher) : durée habituelle hors de 5 à 240 minutes", [teacher.pk])])
        with self.assertRaisesMessage(RuntimeError, f"identifiant(s) {teacher.pk}"):
            migration.check_data(global_apps, None)
        self.assertEqual(Teacher.objects.get(pk=teacher.pk).default_duration, 0)  # rien n'est corrigé à sa place
