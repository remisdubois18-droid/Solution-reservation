"""Confirmation par e-mail, espace agents : une réservation en attente apparaît distinctement « en attente »,
se déplace et s'annule sans e-mail, et ne peut pas recevoir de présence."""

import datetime as dt

from core import timeutils
from core.models import Booking, OutboundEmail
from staff.tests.helpers import ActionTestCase, far


class PendingStaffTests(ActionTestCase):
    def setUp(self):
        super().setUp()
        self.pending = self.future_booking(
            status=Booking.Status.PENDING, confirm_by=timeutils.now() + dt.timedelta(minutes=30)
        )
        self.login(self.prof_alice)

    def test_statut_distinct_dans_la_liste_et_le_detail(self):
        self.future_booking(hour=16)  # réservation ordinaire : absente du filtre « en attente »
        response = self.client.get(self.url("staff:bookings", statut="en_attente", du="", au=""))
        self.assertContains(response, "En attente de confirmation")
        self.assertContains(response, f"/gestion/reservations/{self.pending.pk}/")
        self.assertContains(response, "1 rendez-vous trouvé")
        detail = self.client.get(self.url("staff:booking_detail", self.pending.pk))
        self.assertContains(detail, "En attente de confirmation")
        self.assertContains(detail, self.url("staff:booking_move", self.pending.pk))
        self.assertContains(detail, self.url("staff:booking_cancel", self.pending.pk))
        self.assertNotContains(detail, self.url("staff:booking_attendance", self.pending.pk))

    def test_statut_distinct_dans_l_agenda(self):
        monday = timeutils.monday_of(timeutils.to_local(self.pending.starts_at).date())
        response = self.client.get(self.url("staff:agenda", semaine=monday.isoformat(), prof=self.alice.pk))
        self.assertContains(response, "En attente de confirmation")

    def test_annulation_sans_case_prevenir_ni_e_mail(self):
        page = self.client.get(self.url("staff:booking_cancel", self.pending.pk))
        self.assertNotContains(page, 'name="prevenir"')
        self.assertContains(page, "la famille n'est pas prévenue")
        response = self.post("staff:booking_cancel", self.pending, prevenir="on", motif="Robot")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.refresh(self.pending).status, Booking.Status.CANCELLED)
        self.assertFalse(OutboundEmail.objects.filter(kind="family_cancelled").exists())
        self.assertNotIn("La famille a été prévenue par e-mail.", " ".join(self.messages_of(response)))

    def test_deplacement(self):
        new_start = self.pending.starts_at.replace(hour=16)
        response = self.post(
            "staff:booking_move", self.pending, prof=self.alice.pk, creneau=new_start.isoformat(), jour=""
        )
        self.assertEqual(response.status_code, 302, response.content[:500])
        booking = self.refresh(self.pending)
        self.assertEqual((booking.status, booking.starts_at), (Booking.Status.PENDING, new_start))
        self.assertFalse(OutboundEmail.objects.filter(kind="family_moved").exists())

    def test_presence_refusee(self):
        past = self.booking(starts_at=far(0, 10), status=Booking.Status.PENDING, confirm_by=far(0, 10))
        Booking.objects.filter(pk=past.pk).update(
            starts_at=timeutils.now() - dt.timedelta(hours=2), ends_at=timeutils.now() - dt.timedelta(hours=1)
        )
        past.refresh_from_db()
        self.post("staff:booking_attendance", past, statut=Booking.Status.CONFIRMED)
        self.post("staff:booking_attendance", past, statut=Booking.Status.ATTENDED)
        self.assertEqual(self.refresh(past).status, Booking.Status.PENDING)
