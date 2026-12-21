import datetime as dt
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from core import timeutils
from core.models import Booking, BookingEvent, OutboundEmail, PersonalLink
from core.services import tokens
from core.services.booking import Actor, StudentInput, create_booking, record_event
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
        # « Violon » n'est pas dans une liste officielle (liste vide ici) : il est donc effacé aussi.
        self.assertEqual(booking.instrument, "Non précisé")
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
        call_command("erase_personal_data", "--dossier", "DEM-1", "--reference", booking.reference, stdout=out)
        self.assertIn("Rendez-vous anonymisés : 1", out.getvalue())
        with self.assertRaises(CommandError):
            call_command("erase_personal_data", "--dossier", "DEM-1", "--reference", booking.reference, stdout=out)

    def test_journal_sans_donnees_personnelles(self):
        from core.models import SecurityEvent

        booking = self._past_booking()
        services.erase_personal_data(reference=booking.reference)
        event = SecurityEvent.objects.filter(kind="erase_personal_data").get()
        self.assertEqual(event.detail, {"bookings": 1, "cancelled_future": 0})


class RetentionHardeningTests(TestCase):
    """Corrections de la revue : corps d'e-mail effacé à l'envoi, texte libre, récapitulatifs, sessions."""

    def setUp(self):
        self.teacher = make_teacher(windows=((1, "14:00", "17:00"),))

    def test_le_corps_de_l_e_mail_est_efface_apres_l_envoi(self):
        from django.core import mail as django_mail

        booking, _ = create_booking(
            teacher_id=self.teacher.pk,
            starts_at=next_weekday(1),
            student=StudentInput("Durand", "Mia", "famille@example.invalid", "Piano"),
        )
        queued = OutboundEmail.objects.get(booking=booking, kind="family_confirmation")
        self.assertIn("/rendez-vous/", queued.body_text)
        services.send_pending_emails()
        queued.refresh_from_db()
        self.assertEqual(queued.status, OutboundEmail.Status.SENT)
        self.assertNotIn("/rendez-vous/", queued.body_text)
        self.assertNotIn("Durand", queued.body_text)
        # ... mais le message réellement envoyé contenait bien le lien.
        sent = [m for m in django_mail.outbox if m.to == ["famille@example.invalid"]]
        self.assertTrue(sent and "/rendez-vous/" in sent[0].body)

    def test_texte_libre_non_conserve_a_l_anonymisation(self):
        from core.models import Instrument, SchoolClass

        Instrument.objects.create(name="Violon")
        SchoolClass.objects.create(name="Cycle 1")
        past = timeutils.now() - dt.timedelta(days=3)
        libre = make_booking(self.teacher, past, instrument="Flûte (Mme Durand, suivi psy)", class_name="CM2 de Mme X")
        liste = make_booking(self.teacher, past - dt.timedelta(days=1), instrument="Violon", class_name="Cycle 1")
        services.erase_personal_data(email="famille@example.invalid")
        libre.refresh_from_db()
        liste.refresh_from_db()
        self.assertEqual(libre.instrument, "Non précisé")
        self.assertEqual(libre.class_name, "")
        self.assertEqual((liste.instrument, liste.class_name), ("Violon", "Cycle 1"))

    def test_texte_libre_efface_de_l_historique(self):
        past = timeutils.now() - dt.timedelta(days=3)
        booking = self._with_history(make_booking(self.teacher, past, instrument="Secret libre"))
        services.erase_personal_data(reference=booking.reference)
        text = " ".join(str(e.changes) for e in BookingEvent.objects.filter(booking=booking))
        self.assertNotIn("Secret libre", text)

    def _with_history(self, booking):
        record_event(booking, Actor.system("test"), BookingEvent.Action.UPDATED, {"instrument": ["Secret libre", "Alto"]})
        return booking

    def test_recapitulatif_en_attente_annule_a_l_effacement(self):
        past = timeutils.now() - dt.timedelta(days=3)
        booking = make_booking(self.teacher, past)
        digest = OutboundEmail.objects.create(
            kind="teacher_digest",
            dedupe_key=f"digest:{self.teacher.pk}:2026-01-01",
            to_address="prof@example.invalid",
            subject="Récapitulatif",
            body_text="Mia Martin 14:00",
        )
        services.erase_personal_data(reference=booking.reference)
        digest.refresh_from_db()
        self.assertEqual(digest.status, OutboundEmail.Status.CANCELLED)
        self.assertNotIn("Mia", digest.body_text)

    def test_purge_supprime_les_sessions_expirees(self):
        from django.contrib.sessions.backends.db import SessionStore
        from django.contrib.sessions.models import Session

        store = SessionStore()
        store["x"] = "y"
        store.create()
        Session.objects.filter(session_key=store.session_key).update(expire_date=timeutils.now() - dt.timedelta(days=1))
        services.purge_old_data()
        self.assertFalse(Session.objects.filter(session_key=store.session_key).exists())
