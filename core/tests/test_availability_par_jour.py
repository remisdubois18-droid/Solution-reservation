"""Créneaux libres sur une longue période : même résultat, sans comparer chaque créneau à toute la période.

Constat qualite-code-performance#1 : free_slots_by_day comparait chaque créneau candidat à TOUS les rendez-vous de la
période. Le rapport « Remplissage » sur un an (appel avec un instant très ancien, horizon ignoré) devenait quadratique
et occupait un processus du serveur plusieurs secondes par professeur. Désormais un créneau n'est comparé qu'aux
rendez-vous et fermetures de sa journée de Paris.
"""

import datetime as dt
from unittest import mock

from django.test import TestCase

from core import timeutils
from core.models import AvailabilityException, Booking
from core.services import availability
from core.tests.factories import make_booking, make_teacher

LONG_AGO = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)
EVERY_DAY = tuple((weekday, "09:00", "18:00") for weekday in range(7))


def at(day, hour, minute=0):
    return timeutils.aware(day, dt.time(hour, minute))


class SameResultTests(TestCase):
    """Le calcul sur une période donne exactement les créneaux du calcul jour par jour (référence simple)."""

    def assert_same_as_day_by_day(self, teacher, first_day, last_day):
        kwargs = {"now": LONG_AGO, "enforce_horizon": False}
        by_period = availability.free_slots_by_day(teacher, first_day, last_day, **kwargs)
        day = first_day
        while day <= last_day:
            self.assertEqual(by_period[day], availability.free_slots(teacher, day, **kwargs), day)
            day += dt.timedelta(days=1)
        self.assertEqual(len(by_period), (last_day - first_day).days + 1)

    def test_rendez_vous_fermetures_et_ouvertures_a_cheval_sur_plusieurs_jours(self):
        teacher = make_teacher(duration=30, windows=EVERY_DAY + ((5, "00:00", "02:00"),))
        monday = dt.date(2026, 11, 2)
        # Rendez-vous ordinaires, un rendez-vous qui passe minuit (saisi par un agent), un annulé (ignoré).
        make_booking(teacher, at(monday, 10))
        make_booking(teacher, at(monday + dt.timedelta(days=1), 17, 30))
        make_booking(teacher, at(monday + dt.timedelta(days=4), 23, 45), minutes=60)  # vendredi → samedi 00:45
        make_booking(teacher, at(monday + dt.timedelta(days=2), 9), status=Booking.Status.CANCELLED)
        # Fermeture du mercredi 15 h au vendredi 10 h, ouverture du samedi 20 h au dimanche 1 h.
        AvailabilityException.objects.create(
            teacher=teacher,
            kind=AvailabilityException.Kind.CLOSED,
            starts_at=at(monday + dt.timedelta(days=2), 15),
            ends_at=at(monday + dt.timedelta(days=4), 10),
        )
        AvailabilityException.objects.create(
            teacher=teacher,
            kind=AvailabilityException.Kind.OPEN,
            starts_at=at(monday + dt.timedelta(days=5), 20),
            ends_at=at(monday + dt.timedelta(days=6), 1),
        )
        # Fermeture qui commence avant la période et finit après : tous les jours sont fermés.
        AvailabilityException.objects.create(
            teacher=teacher,
            kind=AvailabilityException.Kind.CLOSED,
            starts_at=at(monday + dt.timedelta(days=20), 0),
            ends_at=at(monday + dt.timedelta(days=40), 0),
        )
        self.assert_same_as_day_by_day(teacher, monday, monday + dt.timedelta(days=13))
        self.assert_same_as_day_by_day(teacher, monday + dt.timedelta(days=22), monday + dt.timedelta(days=24))
        slots = availability.free_slots_by_day(teacher, monday, monday + dt.timedelta(days=6), now=LONG_AGO,
                                               enforce_horizon=False)
        saturday = monday + dt.timedelta(days=5)
        # Le rendez-vous de vendredi 23 h 45 occupe samedi de 0 h à 0 h 45 : 00:00 et 00:30 pris, 01:00 libre.
        self.assertEqual([s.start_label for s in slots[saturday]][:3], ["01:00", "01:30", "09:00"])
        # Jeudi entièrement fermé ; mercredi libre jusqu'à 15 h seulement.
        self.assertEqual(slots[monday + dt.timedelta(days=3)], [])
        self.assertEqual(slots[monday + dt.timedelta(days=2)][-1].start_label, "14:30")
        # L'ouverture du samedi soir donne des créneaux jusqu'à minuit, puis le dimanche de 0 h à 1 h.
        self.assertIn("23:30", [s.start_label for s in slots[saturday]])
        self.assertEqual([s.start_label for s in slots[saturday + dt.timedelta(days=1)]][:2], ["00:00", "00:30"])

    def test_changements_d_heure(self):
        teacher = make_teacher(duration=30, windows=EVERY_DAY + ((6, "01:00", "04:00"),))
        # Dernier dimanche d'octobre 2026 (heure doublée) et de mars 2027 (heure manquante).
        for sunday in (dt.date(2026, 10, 25), dt.date(2027, 3, 28)):
            make_booking(teacher, at(sunday, 1, 30))
            make_booking(teacher, at(sunday - dt.timedelta(days=1), 23, 30), minutes=60)
            AvailabilityException.objects.create(
                teacher=teacher,
                kind=AvailabilityException.Kind.CLOSED,
                starts_at=at(sunday, 3),
                ends_at=at(sunday + dt.timedelta(days=1), 12),
            )
            self.assert_same_as_day_by_day(teacher, sunday - dt.timedelta(days=3), sunday + dt.timedelta(days=3))


class ComparisonCountTests(TestCase):
    """Nombre de comparaisons : proportionnel au nombre de créneaux, pas au produit créneaux × rendez-vous."""

    def test_trois_mois_charges_ne_comparent_chaque_creneau_qu_a_sa_journee(self):
        teacher = make_teacher(duration=30, windows=EVERY_DAY)
        first_day = dt.date(2026, 1, 5)
        days = 90
        Booking.objects.bulk_create(
            Booking(
                teacher=teacher,
                starts_at=at(first_day + dt.timedelta(days=d), hour),
                ends_at=at(first_day + dt.timedelta(days=d), hour) + dt.timedelta(minutes=30),
                student_last_name="Nom",
                student_first_name="Prénom",
                instrument="Piano",
                email="famille@example.invalid",
            )
            for d in range(days)
            for hour in (10, 15)
        )
        last_day = first_day + dt.timedelta(days=days - 1)
        with mock.patch.object(availability, "_overlaps", wraps=availability._overlaps) as overlaps:
            slots = availability.free_slots_by_day(teacher, first_day, last_day, now=LONG_AGO, enforce_horizon=False)
        free = sum(len(day_slots) for day_slots in slots.values())
        self.assertEqual(free, days * (18 - 2))
        # Avant : chaque créneau libre était comparé aux 180 rendez-vous (≈ 260 000 appels). Désormais : aux deux
        # rendez-vous de sa journée seulement (≈ 3 000 appels).
        self.assertLess(overlaps.call_count, 10 * days * 18)
