import datetime as dt
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from core import timeutils
from core.models import Booking, BookingEvent, OutboundEmail, PersonalLink
from core.services import tokens
from core.services.booking import StudentInput, create_booking
from core.tests.factories import make_booking, make_teacher, next_weekday
from notifications import services


class ErasureTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher(windows=((1, "14:00", "17:00"),))
        self.past = timeutils.now() - dt.timedelta(days=3)

    def _past_booking(self, **extra):
        values = dict(student_last_name="Durand", student_first_name="Mia", email="famille@example.invalid", phone="0600000000")
        values.update(extra)
        return make_booking(self.teacher, self.past, **values)

    def test_effacement_par_reference(self):
        booking = self._past_booking()
        tokens.issue_link(booking)
        report = services.erase_personal_data(reference=booking.reference.lower())
        booking.refresh_from_db()
        self.assertEqual(report.bookings, 1)
        self.assertEqual(booking.student_last_name, "Anonymisé")
        self.assertEqual(booking.phone, "")
        self.assertNotIn("famille@", booking.email)
        self.assertEqual(booking.instrument, "Violon")  # conservé pour les statistiques
        self.assertFalse(PersonalLink.objects.filter(booking=booking).exists())

    def test_effacement_de_toute_la_famille_par_e_mail(self):
        first = self._past_booking()
        second = make_booking(self.teacher, self.past - dt.timedelta(days=1), email="famille@example.invalid")
        other = make_booking(self.teacher, self.past - dt.timedelta(days=2), email="autre@example.invalid")
        report = services.erase_personal_data(email="Famille@Example.invalid")
        self.assertEqual(report.bookings, 2)
        other.refresh_from_db()
        self.assertEqual(other.student_last_name, "Martin")
        for booking in (first, second):
            booking.refresh_from_db()
            self.assertIsNotNone(booking.anonymized_at)

    def test_rendez_vous_a_venir_refuse_sans_option(self):
        booking, _ = create_booking(
            teacher_id=self.teacher.pk,
            starts_at=next_weekday(1),
            student=StudentInput("Durand", "Mia", "famille@example.invalid", "Piano"),
        )
        with self.assertRaises(services.ErasureError):
            services.erase_personal_data(reference=booking.reference)
        booking.refresh_from_db()
        self.assertEqual(booking.student_last_name, "Durand")

    def test_rendez_vous_a_venir_annule_sans_e_mail_puis_efface(self):
        booking, _ = create_booking(
            teacher_id=self.teacher.pk,
            starts_at=next_weekday(1),
            student=StudentInput("Durand", "Mia", "famille@example.invalid", "Piano"),
        )
        services.erase_personal_data(reference=booking.reference, cancel_future=True)
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CANCELLED)
        self.assertIsNotNone(booking.anonymized_at)
        self.assertFalse(OutboundEmail.objects.filter(booking=booking, kind="family_cancelled").exists())
        # Rien de personnel ne survit dans l'historique.
        text = " ".join(str(event.changes) for event in BookingEvent.objects.filter(booking=booking))
        self.assertNotIn("Durand", text)
        self.assertNotIn("famille@", text)

    def test_demande_invalide(self):
        with self.assertRaises(services.ErasureError):
            services.erase_personal_data()
        with self.assertRaises(services.ErasureError):
            services.erase_personal_data(reference="X", email="a@b.fr")
        with self.assertRaises(services.ErasureError):
            services.erase_personal_data(reference="INCONNU1")

    def test_idempotent(self):
        booking = self._past_booking()
        services.erase_personal_data(reference=booking.reference)
        with self.assertRaises(services.ErasureError):
            services.erase_personal_data(reference=booking.reference)

    def test_commande(self):
        booking = self._past_booking()
        out = StringIO()
        call_command("erase_personal_data", "--reference", booking.reference, stdout=out)
        self.assertIn("Rendez-vous anonymisés : 1", out.getvalue())
        with self.assertRaises(CommandError):
            call_command("erase_personal_data", "--reference", booking.reference, stdout=out)

    def test_journal_sans_donnees_personnelles(self):
        from core.models import SecurityEvent

        booking = self._past_booking()
        services.erase_personal_data(reference=booking.reference)
        event = SecurityEvent.objects.filter(kind="erase_personal_data").get()
        self.assertEqual(event.detail, {"bookings": 1, "cancelled_future": 0})
