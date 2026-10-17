"""Confirmation par e-mail : corrections issues de la relecture adversariale (un test par correction)."""

import datetime as dt
from unittest import mock

from core.models import Booking, BookingEvent, OutboundEmail
from core.services import booking as booking_service
from core.services import confirmation
from core.services.booking import (
    Actor,
    cancel_many,
    create_closure,
    move_booking,
    notify_teachers_of_bulk,
    update_booking,
)
from core.tests.factories import make_booking, make_user
from core.tests.test_confirmation_service import REQUEST, ConfirmationTestCase, emails
from notifications import services


class ReviewFixesTests(ConfirmationTestCase):
    def setUp(self):
        super().setUp()
        self.enable()
        self.booking = self.book()
        self.manager = make_user("manager", contacts="all")

    def test_fermeture_ignore_une_reservation_annulee_entre_la_lecture_et_le_verrou(self):
        stale = Booking.objects.get(pk=self.booking.pk)
        confirmation.expire_overdue(now=self.booking.confirm_by)  # le minuteur passe entre-temps
        with mock.patch.object(booking_service, "bookings_in_period", return_value=[stale]):
            closure, cancelled = create_closure(
                teacher_id=self.teacher.pk,
                starts_at=self.slot - dt.timedelta(hours=1),
                ends_at=self.slot + dt.timedelta(hours=1),
                reason="Absence",
                actor=Actor.staff(self.manager),
                cancel_bookings=True,
                now=self.now,
            )
        self.assertIsNotNone(closure.pk)
        self.assertEqual(cancelled, [])

    def test_recapitulatif_d_annulation_en_masse_sans_les_reservations_en_attente(self):
        self.teacher.notify_each_event = True
        self.teacher.save()
        ordinary = make_booking(self.teacher, self.slot.replace(hour=10), email="vraie@example.invalid")
        ids = [self.booking.pk, ordinary.pk]
        cancel_many(booking_ids=ids, allowed_teacher_ids=[self.teacher.pk], actor=Actor.staff(self.manager),
                    reason="Robots", notify_family=False, now=self.now)
        notify_teachers_of_bulk(operation_id=1, booking_ids=ids, reason="Robots")
        message = OutboundEmail.objects.get(kind="teacher_bulk_cancelled")
        self.assertIn("Un rendez-vous de votre agenda", message.body_text)

    def test_deplacement_par_un_agent_refait_la_demande_avec_le_nouvel_horaire(self):
        move_booking(booking_id=self.booking.pk, new_starts_at=self.slot.replace(hour=16), expected_version=1,
                     actor=Actor.staff(self.manager), now=self.now)
        requests = emails(REQUEST)
        self.assertEqual([m.status for m in requests], [OutboundEmail.Status.CANCELLED, OutboundEmail.Status.PENDING])
        self.assertIn("16:00", requests[1].body_text)

    def test_nouvelle_adresse_delai_entier(self):
        later = self.now + dt.timedelta(minutes=25)
        with mock.patch("core.timeutils.now", return_value=later):
            update_booking(booking_id=self.booking.pk, expected_version=1, actor=Actor.staff(self.manager),
                           changes={"email": "nouvelle@example.invalid"}, allow_contacts=True)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.confirm_by, later + dt.timedelta(minutes=30))

    def test_recapitulatif_sans_le_deplacement_fait_avant_la_confirmation(self):
        move_booking(booking_id=self.booking.pk, new_starts_at=self.slot.replace(hour=16), expected_version=1,
                     actor=Actor.staff(self.manager), now=self.now)
        BookingEvent.objects.filter(booking=self.booking, action=BookingEvent.Action.MOVED).update(
            at=self.now - dt.timedelta(minutes=1)
        )
        confirmation.confirm(booking_id=self.booking.pk, now=self.now)
        changes = services._recent_changes(self.teacher, self.now + dt.timedelta(minutes=1))
        self.assertEqual([change.label for change in changes], ["Nouvelle réservation"])
