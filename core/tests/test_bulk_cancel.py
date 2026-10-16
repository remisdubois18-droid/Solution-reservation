"""Annulation en masse (EF-23) : service core.services.booking.cancel_many.

Contrôles : annulation et traces, liens révoqués, e-mails (envoyés ou non), refus des rendez-vous
commencés, anonymisés ou hors périmètre, idempotence, volumes, concurrence avec un déplacement.
"""

import datetime as dt
import threading
import time

from django.db import close_old_connections, connection, transaction
from django.db.models import Q
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext

from core import timeutils
from core.models import Booking, BookingEvent, OutboundEmail, PersonalLink
from core.services import tokens
from core.services.booking import (
    Actor,
    InvalidStatus,
    VersionConflict,
    cancel_many,
    move_booking,
    notify_teachers_of_bulk,
)
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday


def bulk(ids, teachers, user, notify=False, **extra):
    return cancel_many(
        booking_ids=ids,
        allowed_teacher_ids={teacher.pk for teacher in teachers},
        actor=Actor.staff(user),
        reason="Réservation frauduleuse",
        notify_family=notify,
        **extra,
    )


class CancelManyTests(TestCase):
    def setUp(self):
        self.alice = make_teacher("Alice", windows=((1, "09:00", "18:00"),))
        self.bruno = make_teacher("Bruno", windows=((1, "09:00", "18:00"),))
        self.manager = make_user("manager", contacts="all")
        self.slot = next_weekday(1, hour=10)

    def booking(self, teacher=None, hour=10, **extra):
        values = {"email": "robot@spam.example", **extra}
        booking = make_booking(teacher or self.alice, self.slot.replace(hour=hour), **values)
        tokens.issue_link(booking)
        return booking

    def test_annule_trace_et_revoque_les_liens(self):
        first, second = self.booking(hour=10), self.booking(hour=11)
        result = bulk([first.pk, second.pk], [self.alice], self.manager, operation_id=42)
        self.assertEqual(result.cancelled, [first.pk, second.pk])
        self.assertEqual(result.skipped, [])
        for booking in (first, second):
            booking.refresh_from_db()
            self.assertEqual(booking.status, Booking.Status.CANCELLED)
            self.assertEqual(booking.cancellation_reason, "Réservation frauduleuse")
            self.assertEqual(booking.version, 2)
            event = booking.events.get(action=BookingEvent.Action.CANCELLED)
            self.assertEqual(event.changes, {"motif": "Réservation frauduleuse", "operation": 42})
            self.assertEqual(event.actor, self.manager)
            self.assertTrue(booking.events.filter(action=BookingEvent.Action.LINK_REVOKED).exists())
            self.assertFalse(PersonalLink.objects.filter(booking=booking, revoked_at__isnull=True).exists())

    def test_les_creneaux_sont_liberes(self):
        booking = self.booking()
        bulk([booking.pk], [self.alice], self.manager)
        make_booking(self.alice, booking.starts_at, email="vraie.famille@example.fr")  # la contrainte l'accepte

    def test_sans_prevenir_aucun_e_mail_et_e_mails_en_attente_annules(self):
        booking = self.booking()
        pending = OutboundEmail.objects.create(
            kind="family_confirmation", dedupe_key="c1", booking=booking, to_address=booking.email, subject="s",
            body_text="b",
        )
        teacher_mail = OutboundEmail.objects.create(
            kind="teacher_event", dedupe_key="t1", booking=booking, to_address="prof@example.fr", subject="s",
            body_text="b",
        )
        bulk([booking.pk], [self.alice], self.manager, notify=False)
        pending.refresh_from_db()
        teacher_mail.refresh_from_db()
        self.assertEqual(pending.status, OutboundEmail.Status.CANCELLED)
        self.assertEqual(teacher_mail.status, OutboundEmail.Status.PENDING)
        self.assertFalse(OutboundEmail.objects.filter(kind="family_cancelled").exists())
        # Pas de notification « à chaque événement » au professeur : un récapitulatif unique à la place.
        self.assertFalse(OutboundEmail.objects.filter(kind="teacher_event").exclude(pk=teacher_mail.pk).exists())

    def test_en_prevenant_un_e_mail_par_famille(self):
        first, second = self.booking(hour=10), self.booking(hour=11, email="autre@spam.example")
        bulk([first.pk, second.pk], [self.alice], self.manager, notify=True)
        mails = OutboundEmail.objects.filter(kind="family_cancelled", status=OutboundEmail.Status.PENDING)
        self.assertEqual(sorted(mails.values_list("to_address", flat=True)), ["autre@spam.example", "robot@spam.example"])
        self.assertIn("Réservation frauduleuse", mails.first().body_text)

    def test_recapitulatif_unique_par_professeur(self):
        ids = [self.booking(hour=10).pk, self.booking(hour=11).pk, self.booking(self.bruno, hour=10).pk]
        notify_teachers_of_bulk(operation_id=7, booking_ids=ids, reason="Motif")
        notify_teachers_of_bulk(operation_id=7, booking_ids=ids, reason="Motif")  # rejoué : pas de doublon
        mails = OutboundEmail.objects.filter(kind="teacher_bulk_cancelled")
        self.assertEqual(mails.count(), 2)
        alice_mail = mails.get(to_address=self.alice.notification_email)
        self.assertIn("2 rendez-vous de votre agenda viennent d'être annulés", alice_mail.body_text)
        self.assertEqual(alice_mail.subject, "2 rendez-vous annulés dans votre agenda")

    def test_refuse_commences_annules_anonymises_et_hors_perimetre(self):
        now = timeutils.now()
        started = make_booking(self.alice, now - dt.timedelta(minutes=10), email="robot@spam.example")
        cancelled = self.booking(hour=10, status=Booking.Status.CANCELLED)
        anonymized = self.booking(hour=11, anonymized_at=now)
        attended = self.booking(hour=12, status=Booking.Status.ATTENDED)
        elsewhere = self.booking(self.bruno, hour=10)
        good = self.booking(hour=13)
        ids = [started.pk, cancelled.pk, anonymized.pk, attended.pk, elsewhere.pk, good.pk]
        result = bulk(ids, [self.alice], self.manager)
        self.assertEqual(result.cancelled, [good.pk])
        self.assertEqual(sorted(result.skipped), sorted(ids[:-1]))
        elsewhere.refresh_from_db()
        started.refresh_from_db()
        self.assertEqual(elsewhere.status, Booking.Status.CONFIRMED)
        self.assertEqual(started.status, Booking.Status.CONFIRMED)

    def test_critere_reverifie_sous_verrou(self):
        matching, changed = self.booking(hour=10), self.booking(hour=11, email="vraie@famille.fr")
        result = bulk(
            [matching.pk, changed.pk], [self.alice], self.manager, still_matching=Q(email__iendswith="@spam.example")
        )
        self.assertEqual((result.cancelled, result.skipped), ([matching.pk], [changed.pk]))

    def test_idempotent(self):
        booking = self.booking()
        bulk([booking.pk], [self.alice], self.manager)
        again = bulk([booking.pk], [self.alice], self.manager)
        self.assertEqual((again.cancelled, again.skipped), ([], [booking.pk]))
        booking.refresh_from_db()
        self.assertEqual(booking.version, 2)
        self.assertEqual(booking.events.filter(action=BookingEvent.Action.CANCELLED).count(), 1)

    def test_ordre_des_verrous_professeurs_puis_rendez_vous(self):
        ids = [self.booking(hour=10).pk, self.booking(self.bruno, hour=10).pk]
        with CaptureQueriesContext(connection) as queries:
            bulk(ids, [self.alice, self.bruno], self.manager)
        locks = [query["sql"] for query in queries if "FOR UPDATE" in query["sql"]]
        self.assertEqual(len(locks), 2, locks)
        self.assertIn('FROM "core_teacher"', locks[0])
        self.assertIn('FROM "core_booking"', locks[1])
        self.assertIn('ORDER BY "core_teacher"."id" ASC', locks[0])


class VolumeTests(TestCase):
    """Plusieurs centaines de rendez-vous : sans erreur, par lots, en un temps raisonnable."""

    def test_six_cents_rendez_vous(self):
        teachers = [make_teacher(f"Prof {n}") for n in range(4)]
        base = next_weekday(1, hour=8)
        bookings = []
        for index in range(600):
            teacher = teachers[index % 4]
            start = base + dt.timedelta(minutes=30 * (index // 4))
            bookings.append(
                Booking(
                    teacher=teacher,
                    starts_at=start,
                    ends_at=start + dt.timedelta(minutes=30),
                    student_last_name="Robot",
                    student_first_name=f"N{index}",
                    instrument="Piano",
                    email=f"robot{index}@spam.example",
                )
            )
        created = Booking.objects.bulk_create(bookings)
        ids = [booking.pk for booking in created]
        user = make_user("admin", contacts="all")
        begin = time.monotonic()
        with CaptureQueriesContext(connection) as queries:
            result = bulk(ids, teachers, user, notify=True, batch_size=100)
        elapsed = time.monotonic() - begin
        self.assertEqual(len(result.cancelled), 600)
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CANCELLED).count(), 600)
        self.assertEqual(OutboundEmail.objects.filter(kind="family_cancelled").count(), 600)
        self.assertLess(len(queries) / 600, 20, "trop de requêtes par rendez-vous")
        self.assertLess(elapsed, 25)  # sous le délai de gunicorn (30 s)
        # 6 lots de 100 : 6 verrouillages de rendez-vous.
        booking_locks = [q for q in queries if "FOR UPDATE" in q["sql"] and 'FROM "core_booking"' in q["sql"]]
        self.assertEqual(len(booking_locks), 6)


class ConcurrencyTests(TransactionTestCase):
    """Annulation en masse pendant qu'une famille déplace un rendez-vous : ni interblocage, ni écrasement."""

    def setUp(self):
        self.teacher = make_teacher(windows=((1, "09:00", "18:00"),))
        self.slot = next_weekday(1, hour=10)
        self.booking = make_booking(self.teacher, self.slot, email="robot@spam.example")
        tokens.issue_link(self.booking)
        self.manager = make_user("manager", contacts="all")

    def run_threads(self, *targets):
        threads = [threading.Thread(target=target) for target in targets]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertFalse(any(thread.is_alive() for thread in threads), "interblocage ou attente sans fin")

    def test_deplacement_en_cours_puis_annulation_en_masse(self):
        """La famille tient le verrou (déplacement pas encore validé) : l'annulation attend, puis annule."""
        moved, release, results = threading.Event(), threading.Event(), {}

        def family():
            close_old_connections()
            try:
                with transaction.atomic():
                    move_booking(
                        booking_id=self.booking.pk,
                        new_starts_at=self.slot.replace(hour=15),
                        expected_version=1,
                        actor=Actor.family(),
                    )
                    moved.set()
                    release.wait(timeout=10)
                results["family"] = "ok"
            except Exception as exc:  # noqa: BLE001
                results["family"] = repr(exc)
            finally:
                connection.close()

        def staff():
            close_old_connections()
            try:
                moved.wait(timeout=10)
                threading.Timer(0.5, release.set).start()  # la famille valide pendant que l'annulation attend
                results["bulk"] = bulk([self.booking.pk], [self.teacher], self.manager)
            except Exception as exc:  # noqa: BLE001
                results["bulk"] = repr(exc)
            finally:
                connection.close()

        self.run_threads(family, staff)
        self.assertEqual(results["family"], "ok")
        self.assertEqual(results["bulk"].cancelled, [self.booking.pk])
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.assertEqual(self.booking.version, 3)  # déplacé (2) puis annulé (3) : rien n'est écrasé

    def test_deplacement_hors_criteres_pendant_l_attente(self):
        """Déplacé hors de la période recherchée pendant l'attente : le rendez-vous n'est pas annulé."""
        moved, release, results = threading.Event(), threading.Event(), {}
        period_end = self.slot.replace(hour=12)

        def family():
            close_old_connections()
            try:
                with transaction.atomic():
                    move_booking(
                        booking_id=self.booking.pk,
                        new_starts_at=self.slot.replace(hour=15),
                        expected_version=1,
                        actor=Actor.family(),
                    )
                    moved.set()
                    release.wait(timeout=10)
            finally:
                connection.close()

        def staff():
            close_old_connections()
            try:
                moved.wait(timeout=10)
                threading.Timer(0.5, release.set).start()
                results["bulk"] = bulk(
                    [self.booking.pk], [self.teacher], self.manager, still_matching=Q(starts_at__lt=period_end)
                )
            finally:
                connection.close()

        self.run_threads(family, staff)
        self.assertEqual(results["bulk"].skipped, [self.booking.pk])
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.CONFIRMED)

    def test_annulation_en_cours_puis_deplacement_refuse(self):
        """L'annulation tient les verrous : le déplacement attend, puis est refusé proprement."""
        cancelled, release, results = threading.Event(), threading.Event(), {}

        def staff():
            close_old_connections()
            try:
                with transaction.atomic():
                    results["bulk"] = bulk([self.booking.pk], [self.teacher], self.manager)
                    cancelled.set()
                    release.wait(timeout=10)
            finally:
                connection.close()

        def family():
            close_old_connections()
            try:
                cancelled.wait(timeout=10)
                threading.Timer(0.5, release.set).start()
                move_booking(
                    booking_id=self.booking.pk,
                    new_starts_at=self.slot.replace(hour=15),
                    expected_version=1,
                    actor=Actor.family(),
                )
                results["family"] = "déplacé"
            except (InvalidStatus, VersionConflict):
                results["family"] = "refusé"
            except Exception as exc:  # noqa: BLE001
                results["family"] = repr(exc)
            finally:
                connection.close()

        self.run_threads(staff, family)
        self.assertEqual(results["bulk"].cancelled, [self.booking.pk])
        self.assertEqual(results["family"], "refusé")
        self.booking.refresh_from_db()
        self.assertEqual((self.booking.status, self.booking.starts_at), (Booking.Status.CANCELLED, self.slot))


class PurgeTests(TestCase):
    def test_les_anciennes_operations_sont_purgees_avec_les_journaux(self):
        from core.models import BulkCancellation, SiteSettings
        from notifications.services import PurgeReport, _delete_old_logs

        old = BulkCancellation.objects.create(key="a" * 32, reason="x", criteria=["Adresse e-mail : a@b.fr"])
        BulkCancellation.objects.filter(pk=old.pk).update(created_at=timeutils.now() - dt.timedelta(days=500))
        recent = BulkCancellation.objects.create(key="b" * 32, reason="x")
        _delete_old_logs(PurgeReport(), timeutils.now(), SiteSettings.load())
        self.assertEqual(list(BulkCancellation.objects.values_list("pk", flat=True)), [recent.pk])


class ErasureLockOrderTests(TestCase):
    def test_effacement_verrouille_professeurs_puis_rendez_vous_par_identifiant(self):
        """Même ordre que l'annulation en masse : pas d'interblocage entre les deux."""
        from notifications.services import erase_personal_data

        teacher = make_teacher(windows=((1, "09:00", "18:00"),))
        slot = next_weekday(1, hour=10)
        later = make_booking(teacher, slot.replace(hour=15), email="famille@example.fr")  # id plus petit
        make_booking(teacher, slot, email="famille@example.fr")
        with CaptureQueriesContext(connection) as queries:
            erase_personal_data(email="famille@example.fr", cancel_future=True)
        locks = [query["sql"] for query in queries if "FOR UPDATE" in query["sql"]]
        self.assertIn('FROM "core_teacher"', locks[0])
        self.assertIn('FROM "core_booking"', locks[1])
        self.assertIn('ORDER BY "core_booking"."id" ASC', locks[1])
        later.refresh_from_db()
        self.assertIsNotNone(later.anonymized_at)
