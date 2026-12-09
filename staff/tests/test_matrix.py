"""Matrice des droits (EF-11) : qui voit et qui gère quoi, page par page et action par action.

Un seul endroit pour relire les règles de l'espace agents :

| Agent                         | Alice | Bruno |
|-------------------------------|-------|-------|
| Lecteur (tous)                | voit  | voit  |
| Lecteur (périmètre : Alice)   | voit  | rien  |
| Professeur d'Alice            | gère  | voit  |
| Professeur de Bruno           | voit  | gère  |
| Professeur de Carla + Alice   | gère  | voit  |
| Gestionnaire (tous)           | gère  | gère  |
| Gestionnaire (périmètre Alice)| gère  | rien  |
| Administrateur                | gère  | gère  |
"""

import datetime as dt

from core import timeutils
from core.models import Booking
from staff.tests.helpers import FAMILY_EMAIL, ActionTestCase

# nom de l'attribut du compte -> (Alice : voit, gère ; Bruno : voit, gère)
RIGHTS = {
    "reader": ((True, False), (True, False)),
    "reader_contacts": ((True, False), (True, False)),
    "reader_alice": ((True, False), (False, False)),
    "prof_alice": ((True, True), (True, False)),
    "prof_bruno": ((True, False), (True, True)),
    "prof_carla": ((True, True), (True, False)),
    "manager": ((True, True), (True, True)),
    "manager_alice": ((True, True), (False, False)),
    "admin": ((True, True), (True, True)),
}


class RightsMatrixTests(ActionTestCase):
    def teachers(self):
        return (("alice", self.alice), ("bruno", self.bruno))

    def expected(self, user_name, index):
        return RIGHTS[user_name][index]

    def new_booking(self, teacher, number):
        return self.future_booking(teacher, weeks_ahead=2 + number, minutes=30)

    def post_data(self, name, booking):
        day = timeutils.to_local(booking.starts_at).date()
        return {
            "staff:booking_edit": {
                "student_last_name": "Autre",
                "student_first_name": "Nom",
                "instrument": "Piano",
                "email": FAMILY_EMAIL,
            },
            "staff:booking_move": {
                "prof": booking.teacher_id,
                "creneau": timeutils.aware(day, dt.time(10, 0)).isoformat(),
            },
            "staff:booking_cancel": {"prevenir": "on", "motif": "Professeur absent"},
            "staff:booking_link": {"nouveau_lien": "on"},
        }[name]

    def test_consultation(self):
        for number, (user_name, rights) in enumerate(RIGHTS.items()):
            user = getattr(self, user_name)
            self.login(user)
            for index, (_name, teacher) in enumerate(self.teachers()):
                booking = self.new_booking(teacher, number)
                can_view, _can_manage = rights[index]
                for query in ({}, {"fragment": "1"}):
                    response = self.client.get(self.url("staff:booking_detail", booking.pk, **query))
                    expected = 200 if can_view else 404
                    self.assertEqual(response.status_code, expected, (user_name, teacher.display_name, query))

    def test_actions_get_et_post(self):
        actions = ("staff:booking_edit", "staff:booking_move", "staff:booking_cancel", "staff:booking_link")
        for number, (user_name, rights) in enumerate(RIGHTS.items()):
            user = getattr(self, user_name)
            for index, (_name, teacher) in enumerate(self.teachers()):
                can_view, can_manage = rights[index]
                for action_number, action in enumerate(actions):
                    booking = self.new_booking(teacher, number * 5 + action_number)
                    before = self.snapshot(booking)
                    self.login(user)
                    label = (user_name, teacher.display_name, action)
                    get = self.client.get(self.url(action, booking.pk))
                    post = self.post(action, booking, **self.post_data(action, booking))
                    if not can_view:
                        self.assertEqual((get.status_code, post.status_code), (404, 404), label)
                        self.assertUnchanged(booking, before)
                    elif not can_manage:
                        self.assertEqual((get.status_code, post.status_code), (403, 403), label)
                        self.assertUnchanged(booking, before)
                    else:
                        self.assertEqual(get.status_code, 200, label)
                        self.assertEqual(post.status_code, 302, label)
                        self.assertNotEqual(self.snapshot(booking), before, label)

    def test_presence(self):
        for number, (user_name, rights) in enumerate(RIGHTS.items()):
            user = getattr(self, user_name)
            for index, (_name, teacher) in enumerate(self.teachers()):
                can_view, can_manage = rights[index]
                booking = self.booking(teacher, timeutils.now() - dt.timedelta(days=5 + number, hours=index * 3))
                before = self.snapshot(booking)
                self.login(user)
                response = self.post("staff:booking_attendance", booking, statut="attended")
                label = (user_name, teacher.display_name)
                if not can_view:
                    self.assertEqual(response.status_code, 404, label)
                    self.assertUnchanged(booking, before)
                elif not can_manage:
                    self.assertEqual(response.status_code, 403, label)
                    self.assertUnchanged(booking, before)
                else:
                    self.assertEqual(response.status_code, 302, label)
                    self.assertEqual(self.refresh(booking).status, Booking.Status.ATTENDED, label)

    def test_saisie_d_un_rendez_vous(self):
        # Version 0.7.0-rc3 : chaque rôle consulte au moins un agenda, donc chacun peut ouvrir la saisie (créneau
        # libre seulement pour un agenda qu'il ne gère pas : staff/tests/test_create.py).
        for user_name in RIGHTS:
            user = getattr(self, user_name)
            self.login(user)
            response = self.client.get(self.url("staff:booking_create"))
            self.assertEqual(response.status_code, 200, user_name)

    def test_pages_de_consultation_ouvertes_a_tous_les_roles(self):
        for user_name in RIGHTS:
            self.login(getattr(self, user_name))
            for name in ("staff:home", "staff:agenda", "staff:bookings", "staff:notifications"):
                response = self.client.get(self.url(name), follow=True)
                self.assertEqual(response.status_code, 200, (user_name, name))

    def test_agenda_et_liste_ne_montrent_que_le_perimetre(self):
        for number, teacher in enumerate((self.alice, self.bruno, self.carla)):
            self.booking(teacher, timeutils.aware(timeutils.local_today() + dt.timedelta(days=2), dt.time(9 + number)))
        for user_name, rights in RIGHTS.items():
            self.login(getattr(self, user_name))
            response = self.client.get(self.url("staff:bookings"))
            shown = {row.teacher_name for row in response.context["rows"]}
            expected = set()
            if rights[0][0]:
                expected.add("Alice Martin")
            if rights[1][0]:
                expected.add("Bruno Durand")
            if user_name not in ("reader_alice", "manager_alice"):
                expected.add("Carla Petit")
            self.assertEqual(shown, expected, user_name)
