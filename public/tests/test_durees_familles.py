"""Familles : la durée affichée est celle de chaque créneau (version 0.7.0-rc2, durées différentes selon les heures).

Le mardi de 14:00 à 15:00 en 30 minutes (durée habituelle du professeur), puis de 15:00 à 17:00 en 1 heure : la page
des créneaux dit les deux durées, chaque bouton écrit la sienne, et un rendez-vous pris dure la durée de son créneau.
Une journée à une seule durée garde la pastille d'avant (« 30 min »). Aucune durée affichée n'est fausse.
"""

import datetime as dt
from html import unescape

from core.models import Booking, WeeklyAvailability
from public.tests.helpers import PublicTestCase, parse, slot_starts


def monday_iso(moment):
    day = moment.date()
    return (day - dt.timedelta(days=day.weekday())).isoformat()


class FamilyDurationTests(PublicTestCase):
    def setUp(self):
        super().setUp()
        WeeklyAvailability.objects.filter(teacher=self.teacher).update(end_time=dt.time(15, 0))
        WeeklyAvailability.objects.create(
            teacher=self.teacher, weekday=1, start_time=dt.time(15, 0), end_time=dt.time(17, 0), duration=60
        )

    def tuesday_page(self):
        params = {"semaine": monday_iso(self.tuesday), "jour": self.tuesday.date().isoformat()}
        return self.client.get(self.url(f"/professeur/{self.teacher.pk}/"), params)

    def test_journee_aux_durees_differentes(self):
        response = self.tuesday_page()
        self.assertEqual(len(slot_starts(response)), 4)  # 14:00, 14:30, 15:00, 16:00
        self.assertShows(response, '<span class="duration-pill">4 créneaux libres · 30 min ou 1 h</span>')
        self.assertShows(response, "la durée d'un rendez-vous change selon l'heure (30 min ou 1 h)")
        html = unescape(response.content.decode())
        self.assertIn("– 14:30 · 30 min</span>", html)
        self.assertIn("– 16:00 · 1 h</span>", html)
        self.assertIn("– 17:00 · 1 h</span>", html)
        text = parse(response).text.replace(" ", " ")
        self.assertIn("1 heure, réserver ce créneau", text)

    def test_journee_a_une_seule_duree(self):
        WeeklyAvailability.objects.filter(teacher=self.teacher, duration=60).update(duration=None)
        response = self.tuesday_page()
        self.assertShows(response, '<span class="duration-pill">6 créneaux libres · 30 min</span>')
        self.assertNotShows(response, "change selon l'heure")
        self.assertNotShows(response, "– 14:30 · 30 min</span>")

    def test_le_formulaire_annonce_la_duree_du_creneau_choisi(self):
        response = self.client.get(self.booking_url(self.slot(15, 0)))
        self.assertShows(response, "Durée&nbsp;: 60 minutes".replace("&nbsp;", " "))
        self.assertShows(response, "15:00 – 16:00")

    def test_un_rendez_vous_dure_la_duree_de_son_creneau(self):
        self.post_booking(self.slot(16, 0))
        booking = Booking.objects.get(teacher=self.teacher)
        self.assertEqual(booking.duration, 60)
        self.post_booking(self.slot(14, 30), email="autre.famille@example.invalid")
        self.assertEqual(Booking.objects.get(teacher=self.teacher, email="autre.famille@example.invalid").duration, 30)

    def test_un_debut_hors_de_la_grille_n_est_pas_reservable(self):
        response = self.client.get(self.booking_url(self.slot(15, 30)))
        self.assertShows(response, "plus disponible")
        self.post_booking(self.slot(15, 30))
        self.assertFalse(Booking.objects.exists())
