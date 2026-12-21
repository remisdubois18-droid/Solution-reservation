"""Rapport « Remplissage » : horaires, ouvertures et fermetures, rendez-vous de tous les professeurs lus en trois
requêtes, et non trois par professeur (audit MET-06, chantier 22). Résultat identique à une lecture professeur par
professeur."""

import datetime as dt

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from core import timeutils
from core.models import AvailabilityException, Booking, SiteSettings
from core.services import availability
from core.tests.factories import make_booking, make_teacher
from reports import queries

NOW = timeutils.aware(dt.date(2026, 12, 1), dt.time(9, 0))
FIRST_MONDAY = dt.date(2026, 3, 2)
LAST_DAY = FIRST_MONDAY + dt.timedelta(days=27)


class OccupancyQueriesTests(TestCase):
    def setUp(self):
        self.teachers = []
        SiteSettings.load()  # réglages déjà créés : les comptes de requêtes ne comptent pas leur création

    def add_teacher(self):
        n = len(self.teachers)
        teacher = make_teacher(duration=30, windows=((1, "14:00", "17:00"), (3, "09:00", "11:00")))
        tuesday = timeutils.aware(FIRST_MONDAY + dt.timedelta(days=1 + 7 * (n % 4)), dt.time(14, 0))
        make_booking(teacher, tuesday)
        make_booking(teacher, tuesday + dt.timedelta(hours=1), status=Booking.Status.CANCELLED)
        AvailabilityException.objects.create(
            teacher=teacher,
            kind=AvailabilityException.Kind.CLOSED,
            starts_at=tuesday + dt.timedelta(days=7),
            ends_at=tuesday + dt.timedelta(days=7, hours=2),
        )
        AvailabilityException.objects.create(
            teacher=teacher,
            kind=AvailabilityException.Kind.OPEN,
            starts_at=tuesday + dt.timedelta(days=4),
            ends_at=tuesday + dt.timedelta(days=4, hours=1),
        )
        self.teachers.append(teacher)

    def filters(self):
        return queries.Filters(
            first_day=FIRST_MONDAY, last_day=LAST_DAY, teacher_ids=frozenset(t.pk for t in self.teachers)
        )

    def count_queries(self):
        with CaptureQueriesContext(connection) as captured:
            queries.occupancy_rows(self.filters(), NOW)
        return len(captured)

    def test_nombre_de_requetes_independant_du_nombre_de_professeurs(self):
        for _ in range(2):
            self.add_teacher()
        few = self.count_queries()
        for _ in range(6):
            self.add_teacher()
        self.assertEqual(self.count_queries(), few)

    def test_lecture_d_avance_identique_a_la_lecture_par_professeur(self):
        for _ in range(4):
            self.add_teacher()
        preloaded = availability.preload_teachers([t.pk for t in self.teachers], FIRST_MONDAY, LAST_DAY)
        for teacher in self.teachers:
            options = dict(now=queries.LONG_AGO, enforce_horizon=False)
            with self.subTest(teacher=teacher.pk):
                expected = availability.free_slots_by_day(teacher, FIRST_MONDAY, LAST_DAY, **options)
                with self.assertNumQueries(1):  # le seul SiteSettings.load ; rien d'autre n'est relu
                    got = availability.free_slots_by_day(
                        teacher, FIRST_MONDAY, LAST_DAY, preloaded=preloaded[teacher.pk], personal_blocks=[], **options
                    )
                self.assertEqual(got, expected)
                self.assertTrue(any(got.values()))

    def test_lecture_d_avance_refusee_avec_un_rendez_vous_exclu(self):
        self.add_teacher()
        preloaded = availability.preload_teachers([self.teachers[0].pk], FIRST_MONDAY, LAST_DAY)
        with self.assertRaises(ValueError):
            availability.free_slots_by_day(
                self.teachers[0], FIRST_MONDAY, LAST_DAY, preloaded=preloaded[self.teachers[0].pk], exclude_booking_id=1
            )
