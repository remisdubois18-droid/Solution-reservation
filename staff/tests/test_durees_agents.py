"""Espace agents : durées différentes selon les heures (version 0.7.0-rc2).

Alice reçoit le mardi de 9:00 à 12:00 en 15 minutes et de 14:00 à 16:00 en 1 heure (durée habituelle : 30 minutes).
« Nouveau rendez-vous » propose les créneaux de chaque durée et le rendez-vous prend celle du créneau choisi ; la page
« Déplacer » (liste des créneaux) prend le créneau d'arrivée tel qu'il est proposé ; la fenêtre « Que voulez-vous
faire ? » prend la durée du bloc qui contient l'heure cliquée. Données fictives.
"""

import datetime as dt
import uuid
from html import unescape
from urllib.parse import parse_qs, urlsplit

from django.urls import reverse

from core import timeutils
from core.models import AvailabilityException, Booking, WeeklyAvailability
from core.tests.factories import make_booking, next_weekday
from staff.tests.helpers import ActionTestCase


class AgentDurationTests(ActionTestCase):
    def setUp(self):
        super().setUp()
        WeeklyAvailability.objects.filter(teacher=self.alice, weekday=1).delete()
        for start, end, minutes in ((9, 12, 15), (14, 16, 60)):
            WeeklyAvailability.objects.create(
                teacher=self.alice, weekday=1, start_time=dt.time(start), end_time=dt.time(end), duration=minutes
            )
        self.day = timeutils.to_local(next_weekday(1)).date()
        self.login(self.prof_alice)

    def at(self, hour, minute=0):
        return timeutils.aware(self.day, dt.time(hour, minute))

    def create(self, start):
        data = {
            "prof": self.alice.pk,
            "creneau": start.isoformat(),
            "jour": self.day.isoformat(),
            "cle": uuid.uuid4().hex,
            "student_last_name": "Dupont",
            "student_first_name": "Camille",
            "email": "famille.dupont@example.invalid",
            "instrument": "Piano",
            "phone": "",
        }
        return self.client.post(reverse("staff:booking_create"), data)

    def test_nouveau_rendez_vous_propose_chaque_duree(self):
        response = self.client.get(self.url("staff:booking_create", prof=self.alice.pk, jour=self.day.isoformat()))
        slots = response.context["picker"].slots
        self.assertEqual([slot.duration for slot in slots], [15] * 12 + [60] * 2)
        html = unescape(self.html(response)).replace(" ", " ")
        self.assertIn("(durée : 15 minutes ou 1 heure)", html)
        self.assertIn("– 09:15 · 15 min", html)
        self.assertIn("– 15:00 · 1 h", html)

    def test_le_rendez_vous_prend_la_duree_du_creneau(self):
        self.create(self.at(14))
        self.assertEqual(Booking.objects.get(teacher=self.alice).duration, 60)
        self.create(self.at(9, 15))
        self.assertEqual(Booking.objects.get(starts_at=self.at(9, 15)).duration, 15)
        self.create(self.at(9, 20))  # hors de la grille : rien n'est créé
        self.assertEqual(Booking.objects.filter(teacher=self.alice).count(), 2)

    def test_deplacer_prend_le_creneau_d_arrivee(self):
        booking = make_booking(self.alice, self.at(9, 0), minutes=15)
        page = self.client.get(self.url("staff:booking_move", booking.pk, prof=self.alice.pk, jour=self.day.isoformat()))
        self.assertEqual({slot.duration for slot in page.context["picker"].slots}, {15, 60})
        data = {
            "prof": self.alice.pk,
            "creneau": self.at(14).isoformat(),
            "version": booking.version,
            "prevenir": "on",
            "prevenir_vu": "1",
        }
        self.client.post(reverse("staff:booking_move", args=[booking.pk]), data)
        booking.refresh_from_db()
        self.assertEqual((booking.starts_at, booking.ends_at), (self.at(14), self.at(15)))

    def test_fenetre_des_actions_duree_du_bloc_clique(self):
        AvailabilityException.objects.create(
            teacher=self.alice, kind="closed", starts_at=self.at(9), ends_at=self.at(12)
        )
        response = self.client.get(
            reverse("staff:agenda_actions"), {"prof": self.alice.pk, "jour": self.day.isoformat(), "heure": "10:15"}
        )
        reopen = [
            parse_qs(urlsplit(link.url).query) for link in response.context["content"].actions if "rouvrir" in link.url
        ]
        self.assertTrue(reopen)
        start = timeutils.parse_iso_datetime(reopen[0]["debut"][0])
        end = timeutils.parse_iso_datetime(reopen[0]["fin"][0])
        self.assertEqual((start, end), (self.at(10, 15), self.at(10, 30)))

    def test_creneaux_ponctuels_preremplis_a_la_duree_du_bloc(self):
        response = self.client.get(
            reverse("staff:agenda_actions"), {"prof": self.alice.pk, "jour": self.day.isoformat(), "heure": "15:00"}
        )
        urls = [
            link.url for link in response.context["content"].actions
            if "ouvertures/nouvelle" in link.url and "prioritaire" not in link.url
        ]
        query = parse_qs(urlsplit(urls[0]).query)
        self.assertEqual((query["debut"], query["fin"]), (["15:00"], ["16:00"]))
