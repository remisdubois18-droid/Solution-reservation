"""Confirmation par e-mail : situations concurrentes, avec de vraies transactions et de vrais verrous PostgreSQL.

Ordre des verrous de l'application : professeur(s) PUIS rendez-vous. La confirmation et l'expiration ne prennent
que le verrou du rendez-vous (jamais celui d'un professeur ensuite) : elles ne peuvent pas interbloquer avec un
déplacement, une fermeture ou une annulation en masse.
"""

import datetime as dt
import logging
import threading

from django.db import close_old_connections, connection, transaction
from django.test import TransactionTestCase

from core import timeutils
from core.models import Booking, OutboundEmail, SiteSettings
from core.services import confirmation
from core.services.booking import Actor, StudentInput, cancel_many, create_booking, move_booking
from core.tests.factories import make_teacher, make_user, next_weekday


class ConfirmationConcurrencyTests(TransactionTestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        site = SiteSettings.load()
        site.require_email_confirmation = True
        site.save()
        self.teacher = make_teacher(windows=((1, "09:00", "18:00"),))
        self.slot = next_weekday(1, hour=10)
        self.now = timeutils.now()
        self.booking, _ = create_booking(
            teacher_id=self.teacher.pk,
            starts_at=self.slot,
            student=StudentInput("Martin", "Léa", "famille@example.invalid", "Violon"),
            now=self.now,
        )
        self.manager = make_user("manager", contacts="all")

    def run_threads(self, *targets):
        threads = [threading.Thread(target=target) for target in targets]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertFalse(any(thread.is_alive() for thread in threads), "interblocage ou attente sans fin")

    def holder(self, action, ready, release, results, name):
        """Fil qui exécute `action` dans une transaction et garde ses verrous jusqu'à `release`."""

        def run():
            close_old_connections()
            try:
                with transaction.atomic():
                    results[name] = action()
                    ready.set()
                    release.wait(timeout=10)
            except Exception as exc:  # noqa: BLE001
                results[name] = repr(exc)
                ready.set()
            finally:
                connection.close()

        return run

    def waiter(self, action, ready, release, results, name, delay=0.5):
        """Fil qui attend que l'autre tienne ses verrous, puis exécute `action` (qui devra attendre ou non)."""

        def run():
            close_old_connections()
            try:
                ready.wait(timeout=10)
                threading.Timer(delay, release.set).start()
                results[name] = action()
            except Exception as exc:  # noqa: BLE001
                results[name] = repr(exc)
            finally:
                connection.close()

        return run

    def test_confirmation_pendant_un_deplacement_par_un_agent(self):
        """L'agent tient les verrous (professeur puis rendez-vous) : la confirmation attend, puis confirme l'horaire
        déplacé ; rien n'est écrasé."""
        ready, release, results = threading.Event(), threading.Event(), {}

        def move():
            return move_booking(
                booking_id=self.booking.pk,
                new_starts_at=self.slot.replace(hour=15),
                expected_version=1,
                actor=Actor.staff(self.manager),
                now=self.now,
            ).version

        self.run_threads(
            self.holder(move, ready, release, results, "move"),
            self.waiter(lambda: confirmation.confirm(booking_id=self.booking.pk)[1], ready, release, results, "confirm"),
        )
        self.assertEqual(results, {"move": 2, "confirm": confirmation.CONFIRMED})
        self.booking.refresh_from_db()
        self.assertEqual(
            (self.booking.status, self.booking.starts_at, self.booking.version),
            (Booking.Status.CONFIRMED, self.slot.replace(hour=15), 3),
        )

    def test_expiration_pendant_une_confirmation_ne_bloque_pas_et_ne_touche_a_rien(self):
        """La famille confirme (verrou tenu) au moment où le minuteur passe : SKIP LOCKED, la tâche n'attend pas ; la
        réservation reste confirmée au passage suivant."""
        ready, release, results = threading.Event(), threading.Event(), {}
        overdue = self.booking.confirm_by + dt.timedelta(seconds=1)

        def confirm():
            return confirmation.confirm(booking_id=self.booking.pk, now=self.booking.confirm_by - dt.timedelta(seconds=1))[1]

        self.run_threads(
            self.holder(confirm, ready, release, results, "confirm"),
            self.waiter(lambda: confirmation.expire_overdue(now=overdue), ready, release, results, "expire", delay=2),
        )
        self.assertEqual(results, {"confirm": confirmation.CONFIRMED, "expire": 0})
        self.assertEqual(confirmation.expire_overdue(now=overdue), 0)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.CONFIRMED)

    def test_confirmation_pendant_l_expiration_est_refusee(self):
        """Le minuteur tient le verrou : la confirmation attend, puis voit le délai dépassé."""
        ready, release, results = threading.Event(), threading.Event(), {}
        at_deadline = self.booking.confirm_by

        self.run_threads(
            self.holder(lambda: confirmation.expire_overdue(now=at_deadline), ready, release, results, "expire"),
            self.waiter(
                lambda: confirmation.confirm(booking_id=self.booking.pk, now=at_deadline - dt.timedelta(seconds=1))[1],
                ready,
                release,
                results,
                "confirm",
            ),
        )
        self.assertEqual(results, {"expire": 1, "confirm": confirmation.EXPIRED})
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)

    def test_double_clic_simultane(self):
        ready, release, results = threading.Event(), threading.Event(), {}

        def confirm():
            return confirmation.confirm(booking_id=self.booking.pk)[1]

        self.run_threads(
            self.holder(confirm, ready, release, results, "first"),
            self.waiter(confirm, ready, release, results, "second"),
        )
        self.assertEqual(results, {"first": confirmation.CONFIRMED, "second": confirmation.ALREADY_CONFIRMED})
        self.assertEqual(OutboundEmail.objects.filter(kind="family_confirmation").count(), 1)
        self.assertEqual(OutboundEmail.objects.filter(kind="teacher_event").count(), 1)

    def test_annulation_en_masse_pendant_une_confirmation(self):
        """Annulation en masse (absence du professeur, robots) pendant que la famille confirme : pas d'interblocage ;
        le rendez-vous, confirmé entre-temps, est annulé ensuite et la famille prévenue."""
        ready, release, results = threading.Event(), threading.Event(), {}

        def bulk():
            return cancel_many(
                booking_ids=[self.booking.pk],
                allowed_teacher_ids=[self.teacher.pk],
                actor=Actor.staff(self.manager),
                reason="Absence du professeur",
                notify_family=True,
            ).cancelled

        self.run_threads(
            self.holder(lambda: confirmation.confirm(booking_id=self.booking.pk)[1], ready, release, results, "confirm"),
            self.waiter(bulk, ready, release, results, "bulk"),
        )
        self.assertEqual(results, {"confirm": confirmation.CONFIRMED, "bulk": [self.booking.pk]})
        self.booking.refresh_from_db()
        self.assertEqual((self.booking.status, self.booking.version), (Booking.Status.CANCELLED, 3))
        self.assertEqual(OutboundEmail.objects.filter(kind="family_cancelled").count(), 1)

    def test_confirmation_pendant_une_annulation_en_masse(self):
        """L'annulation en masse tient les verrous : la confirmation attend puis trouve la réservation annulée."""
        ready, release, results = threading.Event(), threading.Event(), {}

        def bulk():
            return cancel_many(
                booking_ids=[self.booking.pk],
                allowed_teacher_ids=[self.teacher.pk],
                actor=Actor.staff(self.manager),
                reason="Robots",
                notify_family=True,
            ).cancelled

        self.run_threads(
            self.holder(bulk, ready, release, results, "bulk"),
            self.waiter(lambda: confirmation.confirm(booking_id=self.booking.pk)[1], ready, release, results, "confirm"),
        )
        self.assertEqual(results, {"bulk": [self.booking.pk], "confirm": confirmation.CANCELLED})
        self.assertEqual(OutboundEmail.objects.filter(kind="family_cancelled").count(), 0)
