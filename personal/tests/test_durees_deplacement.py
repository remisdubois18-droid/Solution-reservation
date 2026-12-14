"""Lien personnel : déplacer un rendez-vous quand la durée change selon l'heure (version 0.7.0-rc2).

Un rendez-vous déplacé par la liste des créneaux prend le créneau choisi tel qu'il est proposé (début ET fin de la
grille d'arrivée) ; la page de confirmation dit la nouvelle durée, et la liste dit la durée des créneaux du jour.
Données fictives : le mardi de 14:00 à 17:00 en 30 minutes, le mercredi de 10:00 à 12:00 en 15 minutes.
"""

import datetime as dt

from django.urls import reverse

from core import timeutils
from core.models import WeeklyAvailability
from personal.tests.helpers import PersonalTestCase


class MoveDurationTests(PersonalTestCase):
    def setUp(self):
        super().setUp()
        WeeklyAvailability.objects.filter(teacher=self.teacher, weekday=2).update(duration=15)
        self.login_as_family()
        self.wednesday = timeutils.to_local(self.start).date() + dt.timedelta(days=1)

    def test_la_liste_dit_la_duree_des_creneaux_du_jour(self):
        response = self.client.get(reverse("personal:move"), {"jour": self.wednesday.isoformat()})
        slots = response.context["slots"]
        self.assertEqual(len(slots), 8)
        self.assertTrue(all(slot.duration == 15 for slot in slots))
        self.assertContains(response, "Durée d'un rendez-vous ce jour-là&nbsp;: 15 min.")

    def test_la_confirmation_dit_la_nouvelle_duree(self):
        iso = self.slot_iso(10, 15, day=self.wednesday)
        response = self.client.get(reverse("personal:move_confirm"), {"creneau": iso})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "15 minutes (au lieu de 30&nbsp;minutes)")

    def test_le_rendez_vous_prend_le_creneau_d_arrivee(self):
        data = {
            "creneau": self.slot_iso(10, 15, day=self.wednesday),
            "version": self.booking_now().version,
            "reference": self.booking.reference,
        }
        response = self.client.post(reverse("personal:move_confirm"), data, follow=True)
        self.assertRedirects(response, reverse("personal:home"))
        booking = self.booking_now()
        self.assertEqual(timeutils.to_local(booking.starts_at).strftime("%H:%M"), "10:15")
        self.assertEqual(booking.duration, 15)
        self.assertEqual(booking.events.filter(action="moved").count(), 1)

    def test_un_debut_hors_de_la_grille_est_refuse(self):
        iso = self.slot_iso(10, 20, day=self.wednesday)
        response = self.client.get(reverse("personal:move_confirm"), {"creneau": iso}, follow=True)
        self.assertContains(response, "plus disponible")
        self.assertEqual(self.booking_now().version, 1)
