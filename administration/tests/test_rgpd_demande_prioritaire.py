"""Effacement à la demande et demande prioritaire en attente de confirmation (revue finale de la 0.5.0).

Une demande prioritaire (`claim`) n'occupe pas le créneau, mais elle est annulée par l'effacement comme une réservation
en attente. L'aperçu doit donc l'annoncer (« Sera annulé », « 1 à venir ») et demander le choix d'annulation ; sans ce
choix, ni la page ni le service ne l'annulent en silence.
"""

import datetime as dt
from html import unescape

from administration import privacy
from administration.tests.test_rgpd_interface import RgpdTestCase
from core import timeutils
from core.models import Booking
from core.tests.factories import make_booking, next_weekday
from notifications import services

CLAIM_EMAIL = "claim.only@example.invalid"


class DemandePrioritaireSeuleTests(RgpdTestCase):
    def setUp(self):
        super().setUp()
        self.claim = make_booking(
            self.teacher,
            next_weekday(2, hour=14),
            student_last_name="Prioritaire",
            student_first_name="Seule",
            email=CLAIM_EMAIL,
            status=Booking.Status.CLAIM,
            priority_reason="élèves qui préparent un examen",
            priority_answer=Booking.PriorityAnswer.YES,
            confirm_by=timeutils.now() + dt.timedelta(hours=2),
        )

    def test_apercu_annonce_la_demande(self):
        result = privacy.preview(privacy.Criterion(email=CLAIM_EMAIL))
        self.assertEqual(result.bookings, [self.claim])
        self.assertEqual(result.upcoming, [self.claim])
        self.assertEqual(result.past, [])
        # Jamais annoncée au professeur : il n'est pas prévenu de son annulation.
        self.assertFalse(result.teachers_notified)

    def test_page_annonce_sera_annule_et_demande_le_choix(self):
        response = self.search(email=CLAIM_EMAIL)
        self.assertEqual(response.status_code, 200)
        page = unescape(response.content.decode())
        self.assertIn("1 (dont 0 passés ou annulés, 1 à venir)", page)
        self.assertIn("Sera annulé", page)
        self.assertIn('name="effacement-upcoming"', page)
        self.assertIn("pas encore confirmée est annulée sans aucun e-mail", page)
        # Le professeur n'a jamais été prévenu de la demande : la page ne promet pas de le prévenir.
        self.assertNotIn("Prévenus par e-mail de l'annulation", page)

    def test_effacement_sans_choix_refuse(self):
        response = self.erase(criterion={"email": CLAIM_EMAIL}, upcoming=None)
        self.assertEqual(response.status_code, 400)
        self.claim.refresh_from_db()
        self.assertEqual(self.claim.status, Booking.Status.CLAIM)
        self.assertIsNone(self.claim.anonymized_at)

    def test_effacement_avec_choix_annule_et_anonymise(self):
        response = self.erase(criterion={"email": CLAIM_EMAIL})
        self.assertEqual(response.status_code, 302)
        self.claim.refresh_from_db()
        self.assertEqual(self.claim.status, Booking.Status.CANCELLED)
        self.assertIsNotNone(self.claim.anonymized_at)

    def test_service_refuse_sans_cancel_future(self):
        with self.assertRaises(services.ErasureError) as raised:
            services.erase_personal_data(email=CLAIM_EMAIL, cancel_future=False)
        self.assertIn(self.claim.reference, str(raised.exception))
        self.claim.refresh_from_db()
        self.assertEqual(self.claim.status, Booking.Status.CLAIM)
        self.assertIsNone(self.claim.anonymized_at)

    def test_service_avec_cancel_future(self):
        report = services.erase_personal_data(email=CLAIM_EMAIL, cancel_future=True)
        self.assertEqual(report.cancelled, 1)
        self.claim.refresh_from_db()
        self.assertEqual(self.claim.status, Booking.Status.CANCELLED)

    def test_demande_terminee_n_est_pas_a_venir(self):
        Booking.objects.filter(pk=self.claim.pk).update(
            starts_at=timeutils.now() - dt.timedelta(hours=2), ends_at=timeutils.now() - dt.timedelta(hours=1)
        )
        result = privacy.preview(privacy.Criterion(email=CLAIM_EMAIL))
        self.assertEqual(result.upcoming, [])
        services.erase_personal_data(email=CLAIM_EMAIL, cancel_future=False)
        self.claim.refresh_from_db()
        self.assertIsNotNone(self.claim.anonymized_at)

    def test_rendez_vous_confirme_prevenu(self):
        # Témoin : un rendez-vous confirmé à venir garde la phrase sur les professeurs prévenus.
        make_booking(self.teacher, next_weekday(4, hour=9), email=CLAIM_EMAIL)
        result = privacy.preview(privacy.Criterion(email=CLAIM_EMAIL))
        self.assertEqual(len(result.upcoming), 2)
        self.assertTrue(result.teachers_notified)
        self.assertContains(self.search(email=CLAIM_EMAIL), "Prévenus par e-mail de l'annulation")
