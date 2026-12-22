"""Contrôles en base (audit du 21/12/2026, MET-05).

- La base refuse une durée habituelle hors de 5 à 240 minutes, une heure de récapitulatif au-delà de 23, un jour de la
  semaine au-delà de 6 et un statut inconnu (rendez-vous, e-mail).
- free_slots_by_day ne tourne plus sans fin avec une durée nulle (garde-fou, même si la base l'interdit désormais).
- La migration 0045 vérifie les données existantes avant d'ajouter les contraintes et s'arrête, sans rien modifier,
  si une ligne les violerait ; elle reste réversible.
"""

import datetime as dt

from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from core import timeutils
from core.models import Booking, OutboundEmail, Teacher, WeeklyAvailability
from core.services import availability
from core.tests.factories import make_booking, make_teacher, next_weekday

BEFORE = [("core", "0038_dpo_sans_agenda")]
AFTER = [("core", "0045_controles_en_base")]


class ContraintesTests(TestCase):
    def assertRefused(self, function):
        with self.assertRaises(IntegrityError), transaction.atomic():
            function()

    def test_duree_habituelle_entre_5_et_240(self):
        teacher = make_teacher()
        for value in (0, 4, 241):
            with self.subTest(durée=value):
                self.assertRefused(lambda value=value: Teacher.objects.filter(pk=teacher.pk).update(
                    default_duration=value))
        for value in (5, 240):
            Teacher.objects.filter(pk=teacher.pk).update(default_duration=value)

    def test_heure_du_recapitulatif_au_plus_23(self):
        teacher = make_teacher()
        self.assertRefused(lambda: Teacher.objects.filter(pk=teacher.pk).update(digest_hour=24))
        Teacher.objects.filter(pk=teacher.pk).update(digest_hour=23)

    def test_jour_de_la_semaine_au_plus_6(self):
        teacher = make_teacher(windows=())
        self.assertRefused(lambda: WeeklyAvailability.objects.create(
            teacher=teacher, weekday=7, start_time=dt.time(9), end_time=dt.time(10)))
        WeeklyAvailability.objects.create(teacher=teacher, weekday=6, start_time=dt.time(9), end_time=dt.time(10))

    def test_statut_d_un_rendez_vous(self):
        booking = make_booking(make_teacher(), next_weekday(1))
        self.assertRefused(lambda: Booking.objects.filter(pk=booking.pk).update(status="inconnu"))
        for status in Booking.Status.values:
            Booking.objects.filter(pk=booking.pk).update(status=status)

    def test_statut_d_un_e_mail(self):
        email = OutboundEmail.objects.create(
            kind="essai", dedupe_key="essai", to_address="a@example.invalid", subject="s", body_text="t"
        )
        self.assertRefused(lambda: OutboundEmail.objects.filter(pk=email.pk).update(status="perdu"))
        for status in OutboundEmail.Status.values:
            OutboundEmail.objects.filter(pk=email.pk).update(status=status)

    def test_listes_de_la_base_egales_aux_choix(self):
        """Les listes écrites dans Meta.constraints suivent les statuts du modèle (une classe Meta ne voit pas Status)."""

        def listed(model, name):
            constraint = next(c for c in model._meta.constraints if c.name == name)
            return sorted(dict(constraint.condition.children)["status__in"])

        self.assertEqual(listed(Booking, "booking_status_valid"), sorted(Booking.Status.values))
        self.assertEqual(listed(OutboundEmail, "outbound_email_status_valid"), sorted(OutboundEmail.Status.values))


class GardeFouDureeNulleTests(TestCase):
    def test_duree_nulle_aucun_creneau_et_pas_de_boucle_sans_fin(self):
        teacher = make_teacher(windows=((1, "14:00", "17:00"),))
        teacher.default_duration = 0  # valeur en mémoire seulement : la base la refuse
        day = timeutils.to_local(next_weekday(1)).date()
        slots = availability.free_slots_by_day(teacher, day, day)
        self.assertEqual(slots.get(day, []), [])

    def test_duree_imposee_negative_ignoree(self):
        teacher = make_teacher(windows=((1, "14:00", "17:00"),))
        day = timeutils.to_local(next_weekday(1)).date()
        slots = availability.free_slots_by_day(teacher, day, day, duration=-30)
        self.assertEqual(slots.get(day, []), [])


class MigrationControlesTests(TransactionTestCase):
    def setUp(self):
        self.executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate, None)

    def migrate(self, targets):
        self.executor.loader.build_graph()
        self.executor.migrate(targets or self.executor.loader.graph.leaf_nodes())
        self.executor.loader.build_graph()

    def test_aller_refuse_tant_qu_une_donnee_est_invalide_puis_retour(self):
        teacher = make_teacher()
        self.migrate(BEFORE)
        with connection.cursor() as cursor:
            cursor.execute("UPDATE core_teacher SET default_duration = 0, digest_hour = 30 WHERE id = %s", [teacher.pk])
        with self.assertRaises(RuntimeError) as raised:
            self.migrate(AFTER)
        message = str(raised.exception)
        self.assertIn("durée habituelle", message)
        self.assertIn("récapitulatif", message)
        self.assertIn(str(teacher.pk), message)
        # Rien n'a été ajouté : la donnée est toujours là, aucune contrainte n'est en place.
        with connection.cursor() as cursor:
            cursor.execute("SELECT default_duration FROM core_teacher WHERE id = %s", [teacher.pk])
            self.assertEqual(cursor.fetchone()[0], 0)
            cursor.execute("SELECT count(*) FROM pg_constraint WHERE conname = 'teacher_default_duration_bounds'")
            self.assertEqual(cursor.fetchone()[0], 0)
            cursor.execute("UPDATE core_teacher SET default_duration = 30, digest_hour = 7 WHERE id = %s", [teacher.pk])
        self.migrate(AFTER)
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM pg_constraint WHERE conname = 'teacher_default_duration_bounds'")
            self.assertEqual(cursor.fetchone()[0], 1)
        # Retour arrière : les contraintes sont retirées, les données gardées.
        self.migrate(BEFORE)
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM pg_constraint WHERE conname = 'teacher_default_duration_bounds'")
            self.assertEqual(cursor.fetchone()[0], 0)
            cursor.execute("SELECT default_duration FROM core_teacher WHERE id = %s", [teacher.pk])
            self.assertEqual(cursor.fetchone()[0], 30)
