"""Délai minimal avant un rendez-vous réservé en ligne (audit MET-03).

Réglage de l'administrateur (Paramètres → Réservation et rappels), en heures, 0 par défaut : sans délai, rien ne
change. Avec 2 heures, une famille ne se voit plus proposer, et ne peut plus enregistrer (requête forgée comprise), un
créneau qui commence dans moins de 2 heures ; un agent garde la saisie libre.

Le professeur est ouvert le mardi de 14 h à 17 h (créneaux de 30 minutes) ; « maintenant » est ce mardi à 13 h : le
créneau de 14 h commence dans 1 heure, celui de 15 h dans 2 heures.
"""

from unittest import mock

from django.test import TestCase

from administration.forms_admin import SiteSettingsForm
from core import timeutils
from core.models import Booking, SiteSettings
from core.services import availability
from core.services.booking import Actor, SlotUnavailable, StudentInput, create_booking, move_booking
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday
from public import protection
from public.tests.helpers import booking_post

STUDENT = StudentInput("Dupont", "Camille", "famille@example.invalid", "Piano")


class DelaiMinimalTestCase(TestCase):
    def setUp(self):
        self.teacher = make_teacher(duration=30, windows=((1, "14:00", "17:00"),))
        self.tuesday = next_weekday(1, 14, 0)
        self.now = self.tuesday.replace(hour=13)
        self.in_one_hour = self.tuesday.replace(hour=14)
        self.in_two_hours = self.tuesday.replace(hour=15)

    def set_notice(self, hours):
        SiteSettings.objects.filter(pk=SiteSettings.load().pk).update(public_min_notice_hours=hours)

    def starts(self, **options):
        slots = availability.free_slots(self.teacher, self.tuesday.date(), now=self.now, **options)
        return [slot.start_label for slot in slots]


class CreneauxProposesTests(DelaiMinimalTestCase):
    def test_zero_par_defaut_ne_change_rien(self):
        self.assertEqual(SiteSettings.load().public_min_notice_hours, 0)
        self.assertEqual(self.starts(for_family=True), self.starts())
        self.assertEqual(self.starts(for_family=True)[0], "14:00")

    def test_avec_deux_heures_le_creneau_dans_une_heure_n_est_plus_propose(self):
        self.set_notice(2)
        starts = self.starts(for_family=True)
        self.assertNotIn("14:00", starts)
        self.assertNotIn("14:30", starts)
        self.assertEqual(starts[0], "15:00")  # exactement 2 heures plus tard : encore proposé

    def test_les_agents_gardent_tous_les_creneaux(self):
        self.set_notice(2)
        self.assertEqual(self.starts()[0], "14:00")

    def test_find_slot_suit_la_meme_regle(self):
        self.set_notice(2)
        self.assertIsNone(availability.find_slot(self.teacher, self.in_one_hour, now=self.now, for_family=True))
        self.assertIsNotNone(availability.find_slot(self.teacher, self.in_two_hours, now=self.now, for_family=True))
        self.assertIsNotNone(availability.find_slot(self.teacher, self.in_one_hour, now=self.now))


class EnregistrementTests(DelaiMinimalTestCase):
    def test_zero_la_famille_reserve_dans_une_heure(self):
        booking, created = create_booking(
            teacher_id=self.teacher.pk, starts_at=self.in_one_hour, student=STUDENT, now=self.now
        )
        self.assertTrue(created)
        self.assertEqual(booking.starts_at, self.in_one_hour)

    def test_reservation_forgee_refusee(self):
        self.set_notice(2)
        with self.assertRaises(SlotUnavailable):
            create_booking(teacher_id=self.teacher.pk, starts_at=self.in_one_hour, student=STUDENT, now=self.now)
        self.assertFalse(Booking.objects.exists())
        booking, created = create_booking(
            teacher_id=self.teacher.pk, starts_at=self.in_two_hours, student=STUDENT, now=self.now
        )
        self.assertTrue(created)

    def test_un_agent_saisit_librement(self):
        self.set_notice(2)
        agent = make_user()
        booking, created = create_booking(
            teacher_id=self.teacher.pk,
            starts_at=self.in_one_hour,
            student=STUDENT,
            actor=Actor.staff(agent),
            now=self.now,
        )
        self.assertTrue(created)
        self.assertEqual(booking.source, Booking.Source.STAFF)

    def test_deplacement_par_la_famille_vers_un_creneau_trop_proche_refuse(self):
        booking = make_booking(self.teacher, self.tuesday.replace(hour=16))
        self.set_notice(2)
        with self.assertRaises(SlotUnavailable):
            move_booking(
                booking_id=booking.pk,
                new_starts_at=self.in_one_hour,
                expected_version=booking.version,
                actor=Actor.family(),
                now=self.now,
                keep_duration=False,
            )
        booking.refresh_from_db()
        self.assertEqual(booking.starts_at, self.tuesday.replace(hour=16))

    def test_deplacement_par_un_agent_reste_libre(self):
        booking = make_booking(self.teacher, self.tuesday.replace(hour=16))
        self.set_notice(2)
        moved = move_booking(
            booking_id=booking.pk,
            new_starts_at=self.in_one_hour,
            expected_version=booking.version,
            actor=Actor.staff(make_user()),
            now=self.now,
        )
        self.assertEqual(moved.starts_at, self.in_one_hour)


class FormulairePublicTests(DelaiMinimalTestCase):
    """Envoi du formulaire public (requête forgée : le créneau n'était pas proposé)."""

    def setUp(self):
        super().setUp()
        for name in ("BOOKING_LIMIT", "CONSULT_LIMIT"):
            patcher = mock.patch.object(protection, name, 10_000)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(timeutils, "now", return_value=self.now)
        patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, starts_at):
        return self.client.post(f"/professeur/{self.teacher.pk}/reserver/", booking_post(starts_at))

    def test_zero_la_reservation_en_ligne_passe(self):
        self.post(self.in_one_hour)
        self.assertTrue(Booking.objects.filter(starts_at=self.in_one_hour).exists())

    def test_deux_heures_la_requete_forgee_ne_cree_rien(self):
        self.set_notice(2)
        response = self.post(self.in_one_hour)
        self.assertIn(response.status_code, (200, 409))
        self.assertFalse(Booking.objects.exists())

    def test_deux_heures_la_semaine_ne_montre_plus_le_creneau(self):
        self.set_notice(2)
        response = self.client.get(
            f"/professeur/{self.teacher.pk}/",
            {"semaine": timeutils.monday_of(self.tuesday.date()).isoformat(), "jour": self.tuesday.date().isoformat()},
        )
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertNotIn("<span>14:00</span>", content)
        self.assertNotIn("<span>14:30</span>", content)
        self.assertIn("<span>15:00</span>", content)


class ReglageAdministrateurTests(TestCase):
    def form(self, value):
        site = SiteSettings.load()
        return SiteSettingsForm({"public_min_notice_hours": value}, instance=site, subject="reservation")

    def test_le_reglage_est_dans_le_sujet_reservation(self):
        self.assertIn("public_min_notice_hours", self.form("").fields)

    def test_valeurs(self):
        for value, expected in (("", 0), ("0", 0), ("2", 2), ("720", 720)):
            form = SiteSettingsForm(
                {**self.reservation_data(), "public_min_notice_hours": value},
                instance=SiteSettings.load(),
                subject="reservation",
            )
            self.assertTrue(form.is_valid(), form.errors)
            self.assertEqual(form.cleaned_data["public_min_notice_hours"], expected)
        for value in ("-1", "721"):
            form = SiteSettingsForm(
                {**self.reservation_data(), "public_min_notice_hours": value},
                instance=SiteSettings.load(),
                subject="reservation",
            )
            self.assertFalse(form.is_valid())
            self.assertIn("public_min_notice_hours", form.errors)

    def reservation_data(self):
        site = SiteSettings.load()
        return {
            "booking_horizon_days": site.booking_horizon_days,
            "family_cutoff_hours": site.family_cutoff_hours,
            "max_active_bookings_per_email": site.max_active_bookings_per_email,
            "confirmation_minutes": site.confirmation_minutes,
            "reminder_hours": site.reminder_hours,
            "priority_replace_hours": site.priority_replace_hours,
        }

