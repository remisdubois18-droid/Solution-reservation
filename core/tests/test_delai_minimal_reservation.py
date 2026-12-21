"""Délai minimal avant un rendez-vous réservé en ligne (audit MET-03, chantier 22).

Décision du propriétaire : pas de délai pour l'instant, mais un réglage (heures, 0 par défaut) appliqué aux
familles seulement, à l'affichage des créneaux (free_slots_by_day) et à l'enregistrement (create_booking, et le
déplacement par le lien personnel). Ce qui est vérifié :
- 0 ne change rien ;
- avec 2 heures, un créneau qui commence dans 1 heure n'est plus proposé à une famille, et une réservation forgée
  sur ce créneau est refusée (service, puis formulaire public) ; un créneau qui commence dans 2 heures pile reste
  proposé ;
- un agent n'est pas concerné (créneaux de l'agenda, saisie d'un rendez-vous) ;
- une famille ne contourne pas le délai en déplaçant un rendez-vous par son lien personnel.
"""

import datetime as dt

from django.test import TestCase

from core import timeutils
from core.models import Booking, SiteSettings
from core.services import availability
from core.services.booking import Actor, SlotUnavailable, StudentInput, create_booking, move_booking
from core.tests.factories import make_booking, make_teacher, make_user, next_weekday
from public.tests.helpers import PublicTestCase, booking_post, form_url

STUDENT = StudentInput("Dupont", "Camille", "famille@example.invalid", "Piano", "", "")


def set_notice(hours):
    site = SiteSettings.load()
    site.booking_min_notice_hours = hours
    site.save()


class DelaiMinimalServiceTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher(duration=30, windows=((1, "14:00", "17:00"),))
        self.tuesday = next_weekday(1, 14, 0)
        # « Maintenant » : le mardi à 13 h. Le créneau de 14 h commence dans 1 heure, celui de 15 h dans 2 heures.
        self.now = self.tuesday.replace(hour=13)
        self.day = self.tuesday.date()

    def starts(self, family):
        slots = availability.free_slots(self.teacher, self.day, now=self.now, family=family)
        return [slot.start_label for slot in slots]

    def test_reglage_a_zero_par_defaut_rien_ne_change(self):
        self.assertEqual(SiteSettings.load().booking_min_notice_hours, 0)
        self.assertEqual(self.starts(family=True), self.starts(family=False))
        self.assertEqual(self.starts(family=True)[0], "14:00")

    def test_deux_heures_creneau_dans_une_heure_non_propose_a_la_famille(self):
        set_notice(2)
        family = self.starts(family=True)
        self.assertNotIn("14:00", family)
        self.assertNotIn("14:30", family)
        # 2 heures pile : encore proposé (« au moins 2 heures avant »).
        self.assertEqual(family[0], "15:00")
        # Un agent voit toujours tous les créneaux à venir.
        self.assertEqual(self.starts(family=False)[0], "14:00")

    def test_reservation_forgee_dans_le_delai_refusee(self):
        set_notice(2)
        with self.assertRaises(SlotUnavailable):
            create_booking(teacher_id=self.teacher.pk, starts_at=self.tuesday, student=STUDENT, now=self.now)
        self.assertFalse(Booking.objects.exists())
        booking, created = create_booking(
            teacher_id=self.teacher.pk, starts_at=self.tuesday.replace(hour=15), student=STUDENT, now=self.now
        )
        self.assertTrue(created)
        self.assertEqual(booking.source, Booking.Source.PUBLIC)

    def test_reservation_a_zero_acceptee_dans_l_heure(self):
        booking, created = create_booking(
            teacher_id=self.teacher.pk, starts_at=self.tuesday, student=STUDENT, now=self.now
        )
        self.assertTrue(created)

    def test_un_agent_n_est_pas_soumis_au_delai(self):
        set_notice(2)
        agent = Actor.staff(make_user("manager", contacts="all"))
        booking, created = create_booking(
            teacher_id=self.teacher.pk, starts_at=self.tuesday, student=STUDENT, actor=agent, now=self.now
        )
        self.assertTrue(created)
        self.assertEqual(booking.source, Booking.Source.STAFF)

    def test_deplacement_par_la_famille_soumis_au_delai(self):
        booking = make_booking(self.teacher, self.tuesday.replace(hour=16), status=Booking.Status.CONFIRMED)
        set_notice(2)
        with self.assertRaises(SlotUnavailable):
            move_booking(
                booking_id=booking.pk,
                new_starts_at=self.tuesday.replace(hour=14),
                expected_version=booking.version,
                actor=Actor.family(),
                now=self.now,
                keep_duration=False,
            )
        # Un agent peut, lui, le placer dans le délai.
        moved = move_booking(
            booking_id=booking.pk,
            new_starts_at=self.tuesday.replace(hour=14),
            expected_version=booking.version,
            actor=Actor.staff(make_user("manager", contacts="all")),
            now=self.now,
        )
        self.assertEqual(moved.starts_at, self.tuesday.replace(hour=14))

    def test_delai_qui_depasse_la_journee(self):
        # 30 heures : rien le mardi (13 h + 30 h = mercredi 19 h), la semaine suivante reste proposée.
        set_notice(30)
        self.assertEqual(self.starts(family=True), [])
        later = availability.free_slots(
            self.teacher, self.day + dt.timedelta(days=7), now=self.now, family=True
        )
        self.assertTrue(later)


    def test_delai_en_heures_vraies_au_changement_d_heure(self):
        # Nuit du 25 au 26 octobre 2026 : 3 h (heure d'été) redevient 2 h. Maintenant : samedi 22 h, heure de Paris.
        # 6 heures vraies plus tard, il est 3 h à Paris (et non 4 h).
        teacher = make_teacher(duration=60, windows=((6, "00:00", "06:00"),))
        now = timeutils.aware(dt.date(2026, 10, 24), dt.time(22, 0))
        set_notice(6)
        slots = availability.free_slots(teacher, dt.date(2026, 10, 25), now=now, family=True, enforce_horizon=False)
        first = slots[0].starts_at
        self.assertEqual(first.astimezone(dt.timezone.utc) - now.astimezone(dt.timezone.utc), dt.timedelta(hours=6))


class DelaiMinimalFormulairePublicTests(PublicTestCase):
    """Le formulaire public : une réservation forgée (créneau dans le délai) est refusée, rien n'est enregistré."""

    def test_reservation_forgee_refusee_par_le_formulaire(self):
        # Le créneau est dans 1 à 2 semaines : un délai de 720 heures (30 jours) le met dans le délai.
        set_notice(720)
        start = self.slot(14, 0)
        week_params = {"semaine": timeutils.monday_of(start.date()).isoformat(), "jour": start.date().isoformat()}
        set_notice(0)
        self.assertContains(self.client.get(f"/professeur/{self.teacher.pk}/", week_params), "/reserver/?debut=")
        set_notice(720)
        self.assertNotContains(self.client.get(f"/professeur/{self.teacher.pk}/", week_params), "/reserver/?debut=")
        response = self.client.post(form_url("", self.teacher, start), booking_post(start))
        self.assertContains(response, "Ce créneau n&#x27;est plus disponible", status_code=response.status_code)
        self.assertFalse(Booking.objects.exists())

    def test_reglage_a_zero_formulaire_accepte(self):
        start = self.slot(14, 0)
        response = self.client.post(form_url("", self.teacher, start), booking_post(start))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Booking.objects.count(), 1)
