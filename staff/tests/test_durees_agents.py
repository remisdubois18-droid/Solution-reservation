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
        # Durée courte écrite sur chaque créneau, cachée aux lecteurs d'écran : ils la lisent une fois, en toutes lettres.
        self.assertIn('– 09:15<span aria-hidden="true"> · 15 min</span>', html)
        self.assertIn('– 15:00<span aria-hidden="true"> · 1 h</span>', html)
        self.assertIn(", 15 minutes", html)
        self.assertIn(", 1 heure", html)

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
        self.assertEqual(query["duree"], ["60"])

    def test_creneaux_prioritaires_depuis_l_agenda_enregistres_au_premier_envoi(self):
        # Clic sur 14:00 (horaires de 14:00 à 16:00 en 1 heure), « Ajouter des créneaux prioritaires à partir de
        # 14:00 » : le formulaire arrive avec 14:00 – 15:00 ET des rendez-vous d'une heure ; l'envoyer tel quel
        # enregistre (avant : durée habituelle cochée, refus au premier envoi).
        self.login(self.manager)
        response = self.client.get(
            reverse("staff:agenda_actions"), {"prof": self.alice.pk, "jour": self.day.isoformat(), "heure": "14:00"}
        )
        link = next(
            action.url for action in response.context["content"].actions
            if "ouvertures/nouvelle" in action.url and "prioritaire=1" in action.url
        )
        self.assertEqual(parse_qs(urlsplit(link).query)["duree"], ["60"])
        form = self.client.get(link).context["form"]
        values = {name: form[name].value() for name in form.fields}
        self.assertEqual((values["duration_choice"], values["duration"]), ("autre", 60))
        data = {
            "date": self.day.isoformat(), "start_time": "14:00", "end_time": "15:00", "reason": "",
            "priority": "on", "priority_reason": values["priority_reason"], "replacement": values["replacement"],
            "replace_hours": values["replace_hours"], "duration_choice": values["duration_choice"],
            "duration": values["duration"],
        }
        saved = self.client.post(urlsplit(link).path, data)
        self.assertEqual(saved.status_code, 302)
        opening = AvailabilityException.objects.get(teacher=self.alice, kind="open")
        self.assertEqual((opening.priority, opening.duration), (True, 60))

    def states(self, hour):
        response = self.client.get(
            reverse("staff:agenda_actions"), {"prof": self.alice.pk, "jour": self.day.isoformat(), "heure": hour}
        )
        return [state.text.replace("\u00a0", " ") for state in response.context["content"].states]

    def test_fenetre_des_actions_creneaux_prioritaires_sur_des_horaires_d_une_autre_duree(self):
        # Créneaux prioritaires d'une heure, puis horaires habituels de 30 minutes ajoutés sur les mêmes heures (même
        # début : les horaires habituels l'emportent). La fenêtre dit la durée vraiment proposée aux familles.
        WeeklyAvailability.objects.filter(teacher=self.alice, weekday=1).delete()
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=self.at(14), ends_at=self.at(16), duration=60, priority=True,
            priority_reason="élèves qui préparent un examen",
        )
        WeeklyAvailability.objects.create(
            teacher=self.alice, weekday=1, start_time=dt.time(14), end_time=dt.time(17)
        )
        texts = self.states("14:30")
        self.assertIn(
            "Créneaux prioritaires de 14:00 à 16:00, rendez-vous d'une heure prévus, mais d'autres heures de ce jour-là "
            "ont une autre durée : les familles voient des rendez-vous de 30 minutes sur ces heures. Corrigez-le sur la "
            "page Disponibilités.",
            texts,
        )
        self.assertTrue(any(text.startswith("Créneau prioritaire libre, de 14:30 à 15:00") for text in texts))

    def test_fenetre_des_actions_sans_conflit_de_duree(self):
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=self.at(16), ends_at=self.at(18), duration=60
        )
        self.assertIn("Créneaux ponctuels de 16:00 à 18:00, rendez-vous d'une heure.", self.states("16:30"))
