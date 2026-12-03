"""Rapport « Remplissage » : il suit le découpage par bloc, chaque bloc à sa durée (version 0.7.0-rc2).

Exemple du propriétaire : le mardi de 9:00 à 12:00 en 15 minutes (12 créneaux) et de 14:00 à 16:00 en 1 heure
(2 créneaux), soit 14 créneaux proposés par mardi. Avant, toute la journée était découpée à la durée du professeur
(30 minutes : 10 créneaux). Données fictives, dates passées (le rapport compte aussi les semaines écoulées).
"""

import datetime as dt

from django.test import TestCase

from core import timeutils
from core.models import WeeklyAvailability
from core.tests.factories import make_booking, make_teacher
from reports import queries

NOW = timeutils.aware(dt.date(2026, 12, 1), dt.time(9, 0))
FIRST_MONDAY = dt.date(2026, 3, 2)


class OccupancyDurationTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher("Inès Lambert", duration=30, windows=())
        for start, end, minutes in ((9, 12, 15), (14, 16, 60)):
            WeeklyAvailability.objects.create(
                teacher=self.teacher, weekday=1, start_time=dt.time(start), end_time=dt.time(end), duration=minutes
            )

    def rows(self):
        filters = queries.Filters(
            first_day=FIRST_MONDAY, last_day=FIRST_MONDAY + dt.timedelta(days=13), teacher_ids=frozenset({self.teacher.pk})
        )
        return {row["week"]: (row["offered"], row["booked"]) for row in queries.occupancy_rows(filters, NOW)}

    def test_creneaux_proposes_par_bloc(self):
        self.assertEqual(set(self.rows().values()), {(14, 0)})

    def test_rendez_vous_d_une_heure_compte_un_creneau(self):
        tuesday = FIRST_MONDAY + dt.timedelta(days=1)
        make_booking(self.teacher, timeutils.aware(tuesday, dt.time(14)), minutes=60)
        rows = self.rows()
        self.assertEqual(rows[FIRST_MONDAY], (14, 1))
        self.assertEqual(rows[FIRST_MONDAY + dt.timedelta(days=7)], (14, 0))
