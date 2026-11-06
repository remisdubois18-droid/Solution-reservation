import datetime as dt
import threading

from django.db import IntegrityError, close_old_connections, connection, transaction
from django.test import TestCase, TransactionTestCase

from core import timeutils
from core.models import AvailabilityException, Booking, BookingEvent, OutboundEmail, SiteSettings
from core.services import availability, tokens
from core.services.booking import (
    Actor,
    BookingError,
    InvalidStatus,
    PastCutoff,
    SlotUnavailable,
    StudentInput,
    VersionConflict,
    cancel_booking,
    create_booking,
    create_closure,
    family_can_change,
    move_booking,
    set_attendance,
    update_booking,
)
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday

STUDENT = StudentInput("Dupont", "Camille", "Famille@Example.invalid", "Piano", "Cycle 1", "0600000000")


class AvailabilityTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher(duration=30, windows=((1, "14:00", "16:00"),))
        self.tuesday = next_weekday(1)

    def test_creneaux_decoupes_selon_la_duree(self):
        slots = availability.free_slots(self.teacher, self.tuesday.date())
        self.assertEqual([s.start_label for s in slots], ["14:00", "14:30", "15:00", "15:30"])

    def test_duree_differente(self):
        slots = availability.free_slots(self.teacher, self.tuesday.date(), duration=45)
        self.assertEqual([s.start_label for s in slots], ["14:00", "14:45"])

    def test_creneau_reserve_retire(self):
        make_booking(self.teacher, self.tuesday.replace(hour=14, minute=30))
        slots = availability.free_slots(self.teacher, self.tuesday.date())
        self.assertEqual([s.start_label for s in slots], ["14:00", "15:00", "15:30"])

    def test_rdv_annule_libere_le_creneau(self):
        make_booking(self.teacher, self.tuesday.replace(hour=14, minute=30), status=Booking.Status.CANCELLED)
        self.assertEqual(len(availability.free_slots(self.teacher, self.tuesday.date())), 4)

    def test_fermeture_retire_les_creneaux(self):
        AvailabilityException.objects.create(
            teacher=self.teacher,
            kind="closed",
            starts_at=self.tuesday.replace(hour=14, minute=45),
            ends_at=self.tuesday.replace(hour=15, minute=15),
        )
        slots = availability.free_slots(self.teacher, self.tuesday.date())
        self.assertEqual([s.start_label for s in slots], ["14:00", "15:30"])

    def test_ouverture_ponctuelle(self):
        wednesday = self.tuesday + dt.timedelta(days=1)
        AvailabilityException.objects.create(
            teacher=self.teacher, kind="open", starts_at=wednesday.replace(hour=10), ends_at=wednesday.replace(hour=11)
        )
        slots = availability.free_slots(self.teacher, wednesday.date())
        self.assertEqual([s.start_label for s in slots], ["10:00", "10:30"])

    def test_pas_de_creneau_dans_le_passe(self):
        now = self.tuesday.replace(hour=15, minute=10)
        slots = availability.free_slots(self.teacher, self.tuesday.date(), now=now)
        self.assertEqual([s.start_label for s in slots], ["15:30"])

    def test_horizon_de_reservation(self):
        settings = SiteSettings.load()
        settings.booking_horizon_days = 3
        settings.save()
        self.assertEqual(availability.free_slots(self.teacher, self.tuesday.date()), [])
        self.assertTrue(availability.free_slots(self.teacher, self.tuesday.date(), enforce_horizon=False))

    def test_changement_d_heure_mars(self):
        """Le dernier dimanche de mars (passage à l'heure d'été), les créneaux restent aux heures locales."""
        teacher = make_teacher(windows=((6, "10:00", "11:00"),))
        sunday = dt.date(2027, 3, 28)
        slots = availability.free_slots_by_day(
            teacher, sunday, sunday, now=timeutils.aware(dt.date(2027, 3, 1), dt.time(0, 0)), enforce_horizon=False
        )[sunday]
        self.assertEqual([s.start_label for s in slots], ["10:00", "10:30"])
        self.assertEqual(slots[0].starts_at.utcoffset(), dt.timedelta(hours=2))


class CreateBookingTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher(duration=30, windows=((1, "14:00", "16:00"),))
        self.slot = next_weekday(1)

    def test_reservation_nominale(self):
        booking, created = create_booking(teacher_id=self.teacher.pk, starts_at=self.slot, student=STUDENT)
        self.assertTrue(created)
        self.assertEqual(booking.email, "famille@example.invalid")
        self.assertEqual(booking.duration, 30)
        self.assertEqual(booking.version, 1)
        self.assertEqual(booking.events.get().action, BookingEvent.Action.CREATED)

    def test_confirmation_et_notification_mises_en_file(self):
        booking, _ = create_booking(teacher_id=self.teacher.pk, starts_at=self.slot, student=STUDENT)
        kinds = set(OutboundEmail.objects.filter(booking=booking).values_list("kind", flat=True))
        self.assertEqual(kinds, {"family_confirmation", "teacher_event"})
        family = OutboundEmail.objects.get(booking=booking, kind="family_confirmation")
        self.assertIn(tokens.current_token(booking), family.body_text)
        self.assertIn(booking.reference, family.body_text)

    def test_creneau_deja_pris(self):
        create_booking(teacher_id=self.teacher.pk, starts_at=self.slot, student=STUDENT)
        with self.assertRaises(SlotUnavailable):
            create_booking(teacher_id=self.teacher.pk, starts_at=self.slot, student=STUDENT)

    def test_creneau_hors_planning(self):
        with self.assertRaises(SlotUnavailable):
            create_booking(teacher_id=self.teacher.pk, starts_at=self.slot.replace(hour=20), student=STUDENT)

    def test_creneau_non_aligne(self):
        with self.assertRaises(SlotUnavailable):
            create_booking(teacher_id=self.teacher.pk, starts_at=self.slot.replace(minute=10), student=STUDENT)

    def test_professeur_desactive(self):
        self.teacher.active = False
        self.teacher.save()
        with self.assertRaises(SlotUnavailable):
            create_booking(teacher_id=self.teacher.pk, starts_at=self.slot, student=STUDENT)

    def test_cle_d_idempotence(self):
        first, created1 = create_booking(
            teacher_id=self.teacher.pk, starts_at=self.slot, student=STUDENT, idempotency_key="abc"
        )
        second, created2 = create_booking(
            teacher_id=self.teacher.pk, starts_at=self.slot, student=STUDENT, idempotency_key="abc"
        )
        self.assertTrue(created1)
        self.assertFalse(created2)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Booking.objects.count(), 1)

    def test_limite_par_adresse_e_mail(self):
        settings = SiteSettings.load()
        settings.max_active_bookings_per_email = 1
        settings.save()
        create_booking(teacher_id=self.teacher.pk, starts_at=self.slot, student=STUDENT)
        with self.assertRaises(BookingError):
            create_booking(teacher_id=self.teacher.pk, starts_at=self.slot.replace(minute=30), student=STUDENT)

    def test_pas_de_limite_par_defaut(self):
        for minute in (0, 30):
            create_booking(teacher_id=self.teacher.pk, starts_at=self.slot.replace(minute=minute), student=STUDENT)
        self.assertEqual(Booking.objects.count(), 2)


class OverlapConstraintTests(TransactionTestCase):
    """La base de données elle-même interdit les chevauchements (ENF-05)."""

    def test_la_base_refuse_deux_rdv_qui_se_chevauchent(self):
        teacher = make_teacher()
        start = next_weekday(1)
        make_booking(teacher, start, minutes=30)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_booking(teacher, start + dt.timedelta(minutes=15), minutes=30)

    def test_rdv_consecutifs_autorises(self):
        teacher = make_teacher()
        start = next_weekday(1)
        make_booking(teacher, start, minutes=30)
        make_booking(teacher, start + dt.timedelta(minutes=30), minutes=30)
        self.assertEqual(Booking.objects.count(), 2)

    def test_professeurs_differents_autorises_en_meme_temps(self):
        start = next_weekday(1)
        make_booking(make_teacher(), start)
        make_booking(make_teacher(), start)
        self.assertEqual(Booking.objects.count(), 2)

    def test_rdv_annule_ne_bloque_pas(self):
        teacher = make_teacher()
        start = next_weekday(1)
        make_booking(teacher, start, status=Booking.Status.CANCELLED)
        make_booking(teacher, start)
        self.assertEqual(Booking.objects.count(), 2)

    def test_reservations_simultanees_un_seul_gagnant(self):
        """20 familles réservent le même créneau au même instant : une seule réussit."""
        teacher = make_teacher(windows=((1, "14:00", "16:00"),))
        slot = next_weekday(1)
        results, barrier = [], threading.Barrier(20)

        def worker(n):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                student = StudentInput("Nom", f"Prenom{n}", f"famille{n}@example.invalid", "Piano")
                create_booking(teacher_id=teacher.pk, starts_at=slot, student=student)
                results.append("ok")
            except SlotUnavailable:
                results.append("pris")
            except Exception as exc:  # noqa: BLE001
                results.append(f"erreur: {exc!r}")
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(results.count("ok"), 1, results)
        self.assertEqual(results.count("pris"), 19, results)
        self.assertEqual(Booking.objects.count(), 1)

    def test_reservations_simultanees_creneaux_differents(self):
        teacher = make_teacher(windows=((1, "14:00", "17:00"),))
        base = next_weekday(1)
        slots = [base + dt.timedelta(minutes=30 * i) for i in range(6)]
        results, barrier = [], threading.Barrier(6)

        def worker(slot):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                create_booking(
                    teacher_id=teacher.pk, starts_at=slot, student=StudentInput("N", "P", "a@example.invalid", "Piano")
                )
                results.append("ok")
            except Exception as exc:  # noqa: BLE001
                results.append(repr(exc))
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(s,)) for s in slots]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(results, ["ok"] * 6)


class ModifyBookingTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher(duration=30, windows=((1, "14:00", "17:00"),))
        self.slot = next_weekday(1)
        self.booking, _ = create_booking(teacher_id=self.teacher.pk, starts_at=self.slot, student=STUDENT)
        self.staff = Actor.staff(make_user("manager", contacts="all"))

    def test_deplacement_conserve_la_duree(self):
        new = self.slot.replace(hour=16)
        moved = move_booking(booking_id=self.booking.pk, new_starts_at=new, expected_version=1, actor=self.staff)
        self.assertEqual(moved.starts_at, new)
        self.assertEqual(moved.duration, 30)
        self.assertEqual(moved.version, 2)
        self.assertTrue(moved.events.filter(action="moved").exists())

    def test_deplacement_vers_creneau_occupe(self):
        make_booking(self.teacher, self.slot.replace(hour=16))
        with self.assertRaises(SlotUnavailable):
            move_booking(booking_id=self.booking.pk, new_starts_at=self.slot.replace(hour=16), expected_version=1, actor=self.staff)

    def test_deplacement_sur_son_propre_creneau_decale(self):
        """Un rendez-vous de 30 min peut glisser de 30 min : son ancien créneau compte comme libre."""
        moved = move_booking(
            booking_id=self.booking.pk,
            new_starts_at=self.slot + dt.timedelta(minutes=30),
            expected_version=1,
            actor=self.staff,
        )
        self.assertEqual(moved.starts_at, self.slot + dt.timedelta(minutes=30))

    def test_conflit_de_version(self):
        update_booking(
            booking_id=self.booking.pk, expected_version=1, actor=self.staff, changes={"instrument": "Alto"}, allow_contacts=True
        )
        with self.assertRaises(VersionConflict):
            move_booking(booking_id=self.booking.pk, new_starts_at=self.slot.replace(hour=16), expected_version=1, actor=self.staff)

    def test_annulation(self):
        cancelled = cancel_booking(booking_id=self.booking.pk, expected_version=1, actor=self.staff, reason="Maladie")
        self.assertEqual(cancelled.status, Booking.Status.CANCELLED)
        self.assertEqual(cancelled.cancellation_reason, "Maladie")
        self.assertTrue(OutboundEmail.objects.filter(booking=cancelled, kind="family_cancelled").exists())
        self.assertEqual(len(availability.free_slots(self.teacher, self.slot.date())), 6)

    def test_annulation_deux_fois(self):
        cancel_booking(booking_id=self.booking.pk, expected_version=1, actor=self.staff)
        with self.assertRaises(InvalidStatus):
            cancel_booking(booking_id=self.booking.pk, expected_version=2, actor=self.staff)

    def test_modification_des_informations_historisee(self):
        booking, diff = update_booking(
            booking_id=self.booking.pk,
            expected_version=1,
            actor=self.staff,
            changes={"instrument": "Alto", "student_first_name": "Camilla"},
            allow_contacts=False,
        )
        self.assertEqual(diff["instrument"], ["Piano", "Alto"])
        self.assertEqual(booking.version, 2)
        event = booking.events.filter(action="updated").get()
        self.assertEqual(event.changes["student_first_name"], ["Camille", "Camilla"])

    def test_la_classe_n_est_plus_enregistree_ni_modifiable(self):
        # STUDENT passe encore une classe (cinquième position) : elle est ignorée, le téléphone reste à sa place.
        self.assertEqual((self.booking.class_name, self.booking.phone), ("", "0600000000"))
        created = self.booking.events.get(action="created")
        self.assertNotIn("class_name", created.changes)
        with self.assertRaises(BookingError):
            update_booking(
                booking_id=self.booking.pk,
                expected_version=1,
                actor=self.staff,
                changes={"class_name": "Cycle 2"},
                allow_contacts=True,
            )
        self.booking.refresh_from_db()
        self.assertEqual((self.booking.class_name, self.booking.version), ("", 1))

    def test_modification_sans_changement(self):
        booking, diff = update_booking(
            booking_id=self.booking.pk, expected_version=1, actor=self.staff, changes={"instrument": "Piano"}, allow_contacts=False
        )
        self.assertEqual(diff, {})
        self.assertEqual(booking.version, 1)

    def test_coordonnees_protegees(self):
        with self.assertRaises(BookingError):
            update_booking(
                booking_id=self.booking.pk, expected_version=1, actor=self.staff, changes={"phone": "0102030405"}, allow_contacts=False
            )

    def test_changement_d_adresse_renvoie_un_lien(self):
        update_booking(
            booking_id=self.booking.pk,
            expected_version=1,
            actor=self.staff,
            changes={"email": "nouvelle@example.invalid"},
            allow_contacts=True,
        )
        mail = OutboundEmail.objects.get(booking=self.booking, to_address="nouvelle@example.invalid")
        self.assertEqual(mail.kind, "family_confirmation")

    def test_champ_inconnu_refuse(self):
        with self.assertRaises(BookingError):
            update_booking(
                booking_id=self.booking.pk, expected_version=1, actor=self.staff, changes={"status": "attended"}, allow_contacts=True
            )

    def test_presence_impossible_avant_le_rendez_vous(self):
        with self.assertRaises(InvalidStatus):
            set_attendance(booking_id=self.booking.pk, expected_version=1, actor=self.staff, status="attended")

    def test_presence_apres_le_rendez_vous(self):
        later = self.slot + dt.timedelta(hours=2)
        booking = set_attendance(booking_id=self.booking.pk, expected_version=1, actor=self.staff, status="attended", now=later)
        self.assertEqual(booking.status, Booking.Status.ATTENDED)
        booking = set_attendance(booking_id=self.booking.pk, expected_version=2, actor=self.staff, status="absent", now=later)
        self.assertEqual(booking.status, Booking.Status.ABSENT)

    def test_la_famille_ne_choisit_pas_un_autre_professeur(self):
        other = make_teacher(windows=((1, "14:00", "17:00"),))
        moved = move_booking(
            booking_id=self.booking.pk,
            new_starts_at=self.slot.replace(hour=16),
            expected_version=1,
            actor=Actor.family(),
            new_teacher_id=other.pk,
        )
        self.assertEqual(moved.teacher_id, self.teacher.pk)

    def test_deplacement_replanifie_les_rappels(self):
        OutboundEmail.objects.create(
            kind="family_reminder", dedupe_key="rappel-test", booking=self.booking, to_address="a@example.invalid", subject="x", body_text="x"
        )
        move_booking(booking_id=self.booking.pk, new_starts_at=self.slot.replace(hour=16), expected_version=1, actor=self.staff)
        self.assertEqual(OutboundEmail.objects.get(dedupe_key="rappel-test").status, "cancelled")


class FamilyCutoffTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher(windows=((1, "14:00", "17:00"),))
        self.slot = next_weekday(1)
        self.booking, _ = create_booking(teacher_id=self.teacher.pk, starts_at=self.slot, student=STUDENT)
        settings = SiteSettings.load()
        settings.family_cutoff_hours = 24
        settings.save()

    def test_avant_le_delai(self):
        now = self.slot - dt.timedelta(hours=30)
        self.assertTrue(family_can_change(self.booking, now=now))
        cancel_booking(booking_id=self.booking.pk, expected_version=1, actor=Actor.family(), now=now)

    def test_apres_le_delai_la_famille_est_refusee(self):
        now = self.slot - dt.timedelta(hours=10)
        self.assertFalse(family_can_change(self.booking, now=now))
        with self.assertRaises(PastCutoff):
            cancel_booking(booking_id=self.booking.pk, expected_version=1, actor=Actor.family(), now=now)
        with self.assertRaises(PastCutoff):
            move_booking(
                booking_id=self.booking.pk, new_starts_at=self.slot.replace(hour=16), expected_version=1, actor=Actor.family(), now=now
            )

    def test_un_agent_n_est_pas_soumis_au_delai(self):
        now = self.slot - dt.timedelta(hours=1)
        cancel_booking(booking_id=self.booking.pk, expected_version=1, actor=Actor.staff(make_user("admin")), now=now)


class ClosureTests(TestCase):
    def test_fermeture_avec_annulation_groupee(self):
        teacher = make_teacher(windows=((1, "14:00", "17:00"),))
        slot = next_weekday(1)
        inside, _ = create_booking(teacher_id=teacher.pk, starts_at=slot, student=STUDENT)
        outside, _ = create_booking(
            teacher_id=teacher.pk, starts_at=slot.replace(hour=16), student=StudentInput("A", "B", "b@example.invalid", "Alto")
        )
        closure, cancelled = create_closure(
            teacher_id=teacher.pk,
            starts_at=slot.replace(hour=13),
            ends_at=slot.replace(hour=15),
            reason="Absence du professeur",
            actor=Actor.staff(make_user("manager")),
            cancel_bookings=True,
        )
        self.assertEqual([b.pk for b in cancelled], [inside.pk])
        inside.refresh_from_db()
        outside.refresh_from_db()
        self.assertEqual(inside.status, "cancelled")
        self.assertEqual(outside.status, "confirmed")
        self.assertTrue(OutboundEmail.objects.filter(booking=inside, kind="family_cancelled").exists())
        self.assertNotIn("14:00", [s.start_label for s in availability.free_slots(teacher, slot.date())])

    def test_fermeture_sans_annulation(self):
        teacher = make_teacher(windows=((1, "14:00", "17:00"),))
        slot = next_weekday(1)
        booking, _ = create_booking(teacher_id=teacher.pk, starts_at=slot, student=STUDENT)
        create_closure(
            teacher_id=teacher.pk,
            starts_at=slot.replace(hour=13),
            ends_at=slot.replace(hour=15),
            reason="",
            actor=Actor.staff(make_user("manager")),
            cancel_bookings=False,
        )
        booking.refresh_from_db()
        self.assertEqual(booking.status, "confirmed")


class PersonalLinkTests(TestCase):
    def setUp(self):
        teacher = make_teacher(windows=((1, "14:00", "17:00"),))
        self.booking, _ = create_booking(teacher_id=teacher.pk, starts_at=next_weekday(1), student=STUDENT)

    def test_le_jeton_n_est_pas_stocke_en_clair(self):
        token = tokens.current_token(self.booking)
        link = self.booking.links.get()
        self.assertNotIn(token, (link.token_hash, link.salt))
        self.assertEqual(tokens.resolve(token).booking_id, self.booking.pk)

    def test_meme_lien_dans_chaque_email(self):
        self.assertEqual(tokens.current_token(self.booking), tokens.current_token(self.booking))

    def test_revocation(self):
        token = tokens.current_token(self.booking)
        tokens.revoke_links(self.booking)
        self.assertIsNone(tokens.resolve(token))

    def test_nouveau_lien_invalide_l_ancien(self):
        old = tokens.current_token(self.booking)
        new = tokens.issue_link(self.booking)
        self.assertNotEqual(old, new)
        self.assertIsNone(tokens.resolve(old))
        self.assertIsNotNone(tokens.resolve(new))

    def test_jeton_invalide(self):
        for value in ("", "x", "a" * 500, None):
            self.assertIsNone(tokens.resolve(value))


class HardeningTests(TestCase):
    """Garde-fous ajoutés après la revue d'intégration."""

    def setUp(self):
        self.teacher = make_teacher(duration=30, windows=((1, "14:00", "17:00"),))
        self.slot = next_weekday(1)
        self.booking, _ = create_booking(teacher_id=self.teacher.pk, starts_at=self.slot, student=STUDENT)
        self.staff = Actor.staff(make_user("manager", contacts="all"))

    def test_un_rendez_vous_commence_ne_se_deplace_pas(self):
        later = self.slot + dt.timedelta(minutes=10)
        with self.assertRaises(InvalidStatus):
            move_booking(
                booking_id=self.booking.pk, new_starts_at=self.slot.replace(hour=16), expected_version=1, actor=self.staff, now=later
            )

    def test_un_rendez_vous_anonymise_ne_se_modifie_pas(self):
        Booking.objects.filter(pk=self.booking.pk).update(anonymized_at=timeutils.now())
        with self.assertRaises(InvalidStatus):
            update_booking(
                booking_id=self.booking.pk, expected_version=1, actor=self.staff, changes={"instrument": "Alto"}, allow_contacts=True
            )
        with self.assertRaises(InvalidStatus):
            move_booking(booking_id=self.booking.pk, new_starts_at=self.slot.replace(hour=16), expected_version=1, actor=self.staff)


class DaylightSavingSlotTests(TestCase):
    """Dimanches de changement d'heure : chaque créneau dure exactement la durée demandée."""

    def _slots(self, day, start, end, duration):
        teacher = make_teacher(duration=duration, windows=((6, start, end),))
        return availability.free_slots_by_day(
            teacher, day, day, now=timeutils.aware(dt.date(2026, 3, 1), dt.time(0, 0)), enforce_horizon=False
        )[day]

    def test_mars_l_heure_manquante_est_sautee(self):
        slots = self._slots(dt.date(2027, 3, 28), "01:00", "04:00", 30)
        self.assertEqual([s.start_label for s in slots], ["01:00", "01:30", "03:00", "03:30"])
        self.assertTrue(all(s.duration == 30 for s in slots))

    def test_octobre_l_heure_doublee_donne_deux_series_distinctes(self):
        slots = self._slots(dt.date(2026, 10, 25), "01:00", "04:00", 30)
        self.assertEqual(len(slots), 8)  # 4 heures réelles
        self.assertTrue(all(s.duration == 30 for s in slots))
        self.assertEqual(len({s.iso for s in slots}), 8)  # tous distincts (le décalage figure dans l'ISO)
        labels = [s.start_label for s in slots]
        self.assertEqual(labels.count("02:00"), 2)

    def test_duree_90_minutes_exacte(self):
        slots = self._slots(dt.date(2026, 10, 25), "01:00", "04:00", 90)
        self.assertTrue(all(s.duration == 90 for s in slots))

    def test_reservation_possible_sur_un_creneau_de_changement_d_heure(self):
        teacher = make_teacher(duration=30, windows=((6, "01:00", "04:00"),))
        slots = availability.free_slots_by_day(
            teacher,
            dt.date(2026, 10, 25),
            dt.date(2026, 10, 25),
            now=timeutils.aware(dt.date(2026, 3, 1), dt.time(0, 0)),
            enforce_horizon=False,
        )[dt.date(2026, 10, 25)]
        utc = dt.timezone.utc
        for slot in slots:
            parsed = timeutils.parse_iso_datetime(slot.iso)  # comme en production : décalage fixe
            self.assertEqual(parsed.astimezone(utc), slot.starts_at.astimezone(utc))
        # Et on peut réellement réserver, y compris dans l'heure répétée (deux « 02:00 » distincts).
        now = timeutils.aware(dt.date(2026, 10, 20), dt.time(0, 0))  # dans l'horizon de réservation
        for slot in [s for s in slots if s.start_label == "02:00"]:
            booking, _ = create_booking(
                teacher_id=teacher.pk,
                starts_at=timeutils.parse_iso_datetime(slot.iso),
                student=STUDENT,
                now=now,
            )
            self.assertEqual(booking.duration, 30)
        self.assertEqual(Booking.objects.count(), 2)


class LockOrderTests(TestCase):
    def test_deplacement_verrouille_le_professeur_avant_le_rendez_vous(self):
        """Même ordre que la fermeture groupée : professeur puis rendez-vous (pas d'interblocage possible)."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        teacher = make_teacher(windows=((1, "14:00", "17:00"),))
        slot = next_weekday(1)
        booking, _ = create_booking(teacher_id=teacher.pk, starts_at=slot, student=STUDENT)
        with CaptureQueriesContext(connection) as queries:
            move_booking(
                booking_id=booking.pk,
                new_starts_at=slot.replace(hour=16),
                expected_version=1,
                actor=Actor.staff(make_user("manager", contacts="all")),
            )
        locks = [q["sql"] for q in queries if "FOR UPDATE" in q["sql"]]
        self.assertIn("core_teacher", locks[0])
        self.assertIn("core_booking", locks[1])


class MovedEmailTests(TestCase):
    """E-mail « Rendez-vous déplacé » : l'ancien horaire est rappelé, le lien dit à quoi il sert (ux-familles#13)."""

    def test_ancien_horaire_rappele_et_une_seule_ligne_vide(self):
        teacher = make_teacher("Alice Martin", duration=30, windows=((1, "14:00", "17:00"),))
        start = next_weekday(1, hour=14)
        booking = make_booking(teacher, start, email="famille@example.fr")
        move_booking(
            booking_id=booking.pk, new_starts_at=start + dt.timedelta(hours=1), expected_version=1,
            actor=Actor.family(),
        )
        body = OutboundEmail.objects.get(kind="family_moved").body_text
        self.assertIn("Ancien horaire, annulé : ", body)
        self.assertIn("14:00 – 14:30.", body)
        self.assertNotIn(" avec Alice Martin", body)  # même professeur : il n'est pas répété
        self.assertIn("Horaire : 15:00 – 15:30", body)
        self.assertIn("Pour consulter, déplacer ou annuler ce rendez-vous", body)
        self.assertNotIn("\n\n\n", body)


class AddressLimitRaceTests(TransactionTestCase):
    """Plafond « rendez-vous à venir par adresse » : tenu même pour deux demandes simultanées chez deux professeurs,
    et compté sur la boîte aux lettres (variantes « +… » comprises). Audit bugs-fonctionnels#7."""

    def setUp(self):
        site = SiteSettings.load()
        site.max_active_bookings_per_email = 1
        site.save()

    def test_deux_professeurs_en_meme_temps_un_seul_rendez_vous(self):
        from unittest import mock

        from core.services import booking as booking_service

        teachers = [make_teacher(windows=((1, "14:00", "16:00"),)) for _ in range(2)]
        slot = next_weekday(1)
        results = []
        # Entre le comptage et l'enregistrement, chaque demande attend l'autre (2 s au plus) : sans verrou par adresse,
        # les deux comptaient « 0 » et passaient.
        barrier = threading.Barrier(2)
        real_required_for = booking_service.confirmation.required_for

        def slow_required_for(actor, settings):
            try:
                barrier.wait(timeout=2)
            except threading.BrokenBarrierError:
                pass
            return real_required_for(actor, settings)

        def worker(teacher):
            close_old_connections()
            try:
                create_booking(
                    teacher_id=teacher.pk, starts_at=slot,
                    student=StudentInput("Nom", "Prénom", "famille@example.invalid", "Piano"),
                )
                results.append("créé")
            except booking_service.LimitReached:
                results.append("plafond")
            except Exception as exc:  # noqa: BLE001
                results.append(repr(exc))
            finally:
                connection.close()

        with mock.patch.object(booking_service.confirmation, "required_for", slow_required_for):
            threads = [threading.Thread(target=worker, args=(teacher,)) for teacher in teachers]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)
        self.assertEqual(sorted(results), ["créé", "plafond"], results)
        self.assertEqual(Booking.objects.count(), 1)

    def test_variantes_plus_comptees_avec_l_adresse(self):
        from core.services.booking import LimitReached

        teacher = make_teacher(windows=((1, "14:00", "16:00"),))
        slot = next_weekday(1)
        create_booking(teacher_id=teacher.pk, starts_at=slot,
                       student=StudentInput("Nom", "Léa", "jean@example.invalid", "Piano"))
        with self.assertRaises(LimitReached):
            create_booking(teacher_id=teacher.pk, starts_at=slot + dt.timedelta(minutes=30),
                           student=StudentInput("Nom", "Lucas", "jean+lucas@example.invalid", "Piano"))
        # Une autre boîte du même domaine n'est pas concernée.
        create_booking(teacher_id=teacher.pk, starts_at=slot + dt.timedelta(minutes=30),
                       student=StudentInput("Nom", "Lucas", "jeanne@example.invalid", "Piano"))
        self.assertEqual(Booking.objects.count(), 2)


class DaylightSavingBookingTests(TestCase):
    """Nuit du passage à l'heure d'hiver : créneaux dans l'ordre réel, durée juste juste après la réservation, et
    e-mail sans durée négative (audit bugs-fonctionnels#11)."""

    DAY = dt.date(2026, 10, 25)

    def test_creneaux_dans_l_ordre_des_instants(self):
        teacher = make_teacher(duration=30, windows=((6, "01:00", "04:00"),))
        slots = availability.free_slots_by_day(
            teacher, self.DAY, self.DAY, now=timeutils.aware(dt.date(2026, 3, 1), dt.time(0, 0)), enforce_horizon=False
        )[self.DAY]
        utc = [slot.starts_at.astimezone(dt.timezone.utc) for slot in slots]
        self.assertEqual(utc, sorted(utc))
        self.assertTrue(all(slot.duration == 30 for slot in slots))

    def test_duree_en_memoire_et_e_mail(self):
        teacher = make_teacher(duration=30, windows=((6, "01:00", "04:00"),))
        now = timeutils.aware(dt.date(2026, 10, 20), dt.time(0, 0))
        slots = availability.free_slots_by_day(teacher, self.DAY, self.DAY, now=now, enforce_horizon=False)[self.DAY]
        # Le créneau qui commence à 02:30 (heure d'été) et finit à 02:00 (heure d'hiver).
        crossing = next(s for s in slots if s.start_label == "02:30" and s.end_label == "02:00")
        booking, _ = create_booking(
            teacher_id=teacher.pk, starts_at=timeutils.parse_iso_datetime(crossing.iso), student=STUDENT, now=now
        )
        self.assertEqual(booking.duration, 30)  # en mémoire, juste après la réservation
        body = OutboundEmail.objects.get(kind="family_confirmation", booking=booking).body_text
        self.assertIn("(30 min)", body)
        self.assertNotIn("-30", body)
