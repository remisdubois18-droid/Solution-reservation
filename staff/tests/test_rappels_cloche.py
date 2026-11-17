"""Rappels « comme Outlook » (version 0.6.2) : cloche de l'en-tête, fenêtre de rappel, page « Mes rappels », suite
donnée à un rappel (ouvrir, rappeler dans 5 min / 15 min / 1 h, ignorer) gardée côté serveur pour le compte, droits,
son au choix dans « Personnaliser mon agenda ». Heure figée partout où elle compte.

Le comportement dans le navigateur (fenêtre qui s'ouvre seule, titre de l'onglet, annonce, raccourci clavier, son)
est vérifié dans Chromium (e2e) ; ici, ce que le serveur promet au script et ce qui marche sans script.
"""

import datetime as dt
import re
from unittest import mock

from django.test import Client

from core import timeutils
from core.models import AgendaDisplay, AgendaReminder, AgendaReminderState, Booking, PersonalSlot
from core.services import categories
from staff.tests.helpers import StaffTestCase, far

NOW = far(1, 13, 45)  # mardi de la semaine lointaine, 13:45 : le rendez-vous de 14:00 a son rappel « 15 minutes »


def frozen(moment=NOW):
    return mock.patch.object(timeutils, "now", return_value=moment)


class ReminderTestCase(StaffTestCase):
    def setUp(self):
        super().setUp()
        self.lesson = self.booking(starts_at=far(1, 14), student_first_name="Léa", student_last_name="Martin")
        self.reminder = AgendaReminder.objects.create(user=self.prof_alice, booking=self.lesson, minutes=15)
        self.key = f"booking-{self.lesson.pk}-15-{int(self.lesson.starts_at.timestamp())}"

    def entries(self, user, now=NOW):
        return categories.agent_reminders(user, now)

    def data(self, user, now=NOW, client=None):
        client = client or self.login(user)
        with frozen(now):
            response = client.get(self.url("staff:agenda_reminders"), HTTP_X_RESCO_AUTOMATIQUE="1")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def act(self, user, action, key=None, now=NOW, json=True, client=None, **extra):
        client = client or self.login(user)
        data = {"cle": key or self.key, "action": action, **extra}
        headers = {"HTTP_ACCEPT": "application/json"} if json else {}
        with frozen(now):
            return client.post(self.url("staff:reminder_action"), data, **headers)

    def page(self, user, name="staff:agenda", now=NOW, **query):
        self.login(user)
        with frozen(now):
            response = self.client.get(self.url(name, **query))
        self.assertEqual(response.status_code, 200)
        return self.html(response)


# ---------------------------------------------------------------------------
# Services : états d'un rappel et suite donnée
# ---------------------------------------------------------------------------


class StateTests(ReminderTestCase):
    def state(self, user=None, now=NOW):
        entry = next(entry for entry in self.entries(user or self.prof_alice, now) if entry.key == self.key)
        return entry.state

    def test_etats_au_fil_de_la_journee(self):
        self.assertEqual(self.state(now=far(1, 13, 40)), categories.UPCOMING)
        self.assertEqual(self.state(now=far(1, 13, 45)), categories.PENDING)
        self.assertEqual(self.state(now=far(1, 14, 10)), categories.PENDING)  # en cours : encore à traiter
        self.assertEqual(self.state(now=far(1, 14, 30)), categories.PAST)
        self.assertEqual(categories.pending_count(self.prof_alice, NOW), 1)

    def test_ignorer_et_ouvrir_le_marquent_traite(self):
        for action in ("dismiss", "open"):
            entry = self.entries(self.prof_alice)[0]
            categories.set_reminder_state(self.prof_alice, entry, action, now=NOW)
            self.assertEqual(self.state(), categories.DONE)
            self.assertEqual(categories.pending_count(self.prof_alice, NOW), 0)
            AgendaReminderState.objects.all().delete()

    def test_reporter_le_fait_revenir_a_la_nouvelle_heure(self):
        entry = self.entries(self.prof_alice)[0]
        until = categories.set_reminder_state(self.prof_alice, entry, "snooze", minutes=5, now=NOW)
        self.assertEqual(until, NOW + dt.timedelta(minutes=5))
        later = self.entries(self.prof_alice, NOW + dt.timedelta(minutes=2))[0]
        self.assertEqual((later.state, later.snoozed, later.alert_at), (categories.UPCOMING, True, until))
        self.assertEqual(self.state(now=NOW + dt.timedelta(minutes=5)), categories.PENDING)
        # Ignoré ensuite : traité, le report n'a plus d'effet.
        categories.set_reminder_state(self.prof_alice, entry, "dismiss", now=NOW + dt.timedelta(minutes=6))
        self.assertEqual(self.state(now=NOW + dt.timedelta(minutes=7)), categories.DONE)

    def test_reports_proposes_seulement(self):
        entry = self.entries(self.prof_alice)[0]
        for minutes in (0, 7, 1440, None):
            with self.assertRaises(ValueError):
                categories.set_reminder_state(self.prof_alice, entry, "snooze", minutes=minutes, now=NOW)
        with self.assertRaises(ValueError):
            categories.set_reminder_state(self.prof_alice, entry, "supprimer", now=NOW)
        self.assertFalse(AgendaReminderState.objects.exists())

    def test_element_deplace_nouveau_rappel(self):
        entry = self.entries(self.prof_alice)[0]
        categories.set_reminder_state(self.prof_alice, entry, "dismiss", now=NOW)
        Booking.objects.filter(pk=self.lesson.pk).update(
            starts_at=far(1, 13, 55), ends_at=far(1, 14, 25)
        )
        moved = self.entries(self.prof_alice)[0]
        self.assertNotEqual(moved.key, self.key)
        self.assertEqual(moved.state, categories.PENDING)

    def test_lignes_perimees_supprimees_au_passage(self):
        old = AgendaReminderState.objects.create(
            user=self.prof_alice, key="booking-1-15-0", done_at=NOW, expires_at=NOW - dt.timedelta(days=2)
        )
        other = AgendaReminderState.objects.create(
            user=self.manager, key="booking-1-15-0", done_at=NOW, expires_at=NOW - dt.timedelta(days=2)
        )
        categories.set_reminder_state(self.prof_alice, self.entries(self.prof_alice)[0], "dismiss", now=NOW)
        self.assertFalse(AgendaReminderState.objects.filter(pk=old.pk).exists())
        # Celles d'un autre agent ne sont pas touchées (il les nettoiera à son tour).
        self.assertTrue(AgendaReminderState.objects.filter(pk=other.pk).exists())
        state = AgendaReminderState.objects.get(user=self.prof_alice)
        self.assertEqual(state.expires_at, self.lesson.ends_at + dt.timedelta(days=1))

    def test_liste_du_jour(self):
        # Rappel du matin déjà passé : gardé dans la liste du jour ; rappel « 1 jour avant » d'un élément de demain
        # qui ne se montre que demain : lu (pour la fenêtre après minuit), mais pas dans la liste du jour.
        morning = self.booking(starts_at=far(1, 9))
        AgendaReminder.objects.create(user=self.prof_alice, booking=morning, minutes=15)
        tomorrow = self.booking(starts_at=far(2, 9))
        AgendaReminder.objects.create(user=self.prof_alice, booking=tomorrow, minutes=60)
        entries = {entry.due.item_id: entry for entry in self.entries(self.prof_alice)}
        self.assertEqual(entries[morning.pk].state, categories.PAST)
        self.assertTrue(entries[morning.pk].today)
        self.assertEqual(entries[tomorrow.pk].state, categories.UPCOMING)
        self.assertFalse(entries[tomorrow.pk].today)
        self.assertTrue(entries[self.lesson.pk].today)

    def test_titre_eleve_et_instrument_ou_titre_du_creneau(self):
        slot = PersonalSlot.objects.create(
            teacher=self.alice, starts_at=far(1, 16, 30), ends_at=far(1, 17, 30), title="Réunion pédagogique"
        )
        AgendaReminder.objects.create(user=self.prof_alice, personal_slot=slot, minutes=60)
        titles = [entry.due.title for entry in self.entries(self.prof_alice)]
        self.assertIn("Léa Martin – Violon", titles)
        self.assertIn("Réunion pédagogique", titles)

    def test_delai_ecrit(self):
        start, end = far(1, 14), far(1, 14, 30)
        self.assertEqual(categories.delay_text(start, end, far(1, 13, 45)), "dans 15 minutes")
        self.assertEqual(categories.delay_text(start, end, far(1, 13, 59)), "dans 1 minute")
        self.assertEqual(categories.delay_text(start, end, far(1, 12)), "dans 2 heures")
        self.assertEqual(categories.delay_text(start, end, far(1, 14, 5)), "en cours")
        self.assertEqual(categories.delay_text(start, end, far(1, 14, 30)), "terminé")
        self.assertEqual(categories.delay_text(far(2, 9), far(2, 10), far(1, 18)), "demain à 09:00")


# ---------------------------------------------------------------------------
# État par compte : sur tous les postes de l'agent, et seulement pour lui
# ---------------------------------------------------------------------------


class PerAccountTests(ReminderTestCase):
    def test_ignore_sur_un_poste_ne_revient_sur_aucun_autre(self):
        office, home = Client(), Client()
        self.login(self.prof_alice, office)
        self.login(self.prof_alice, home)
        self.assertEqual(self.data(self.prof_alice, client=home)["pending"], 1)
        response = self.act(self.prof_alice, "ignorer", client=office)
        self.assertEqual(response.status_code, 200)
        data = self.data(self.prof_alice, client=home)
        self.assertEqual(data["pending"], 0)
        self.assertTrue(data["reminders"][0]["done"])
        with frozen():
            page = home.get(self.url("staff:bookings")).content.decode()
        self.assertIn('class="reminder-badge" aria-hidden="true" hidden', page)

    def test_un_collegue_garde_son_rappel(self):
        # Carla gère aussi l'agenda d'Alice et a choisi le même rappel : ce qu'en fait Alice ne la concerne pas.
        AgendaReminder.objects.create(user=self.prof_carla, booking=self.lesson, minutes=15)
        self.act(self.prof_alice, "ignorer")
        self.assertEqual(self.data(self.prof_carla)["pending"], 1)
        self.assertEqual(AgendaReminderState.objects.get().user, self.prof_alice)

    def test_ouvrir_compte_aussi_comme_traite(self):
        response = self.act(self.prof_alice, "ouvrir", json=False)
        self.assertRedirects(
            response, self.url("staff:booking_detail", self.lesson.pk), fetch_redirect_response=False
        )
        self.assertEqual(self.data(self.prof_alice)["pending"], 0)


# ---------------------------------------------------------------------------
# Liste lue par le script
# ---------------------------------------------------------------------------


class DataTests(ReminderTestCase):
    def test_contenu(self):
        data = self.data(self.prof_alice)
        self.assertEqual(data["now"], int(NOW.timestamp() * 1000))
        self.assertEqual(data["pending"], 1)
        self.assertFalse(data["sound"])
        (entry,) = data["reminders"]
        self.assertEqual(entry["key"], self.key)
        self.assertEqual(entry["time"], "14:00")
        self.assertEqual(entry["alert_time"], "13:45")
        self.assertEqual(entry["title"], "Léa Martin – Violon")
        self.assertEqual(entry["state"], "pending")
        self.assertEqual(entry["url"], self.url("staff:booking_detail", self.lesson.pk))
        self.assertEqual(entry["ends_at"], int(self.lesson.ends_at.timestamp() * 1000))
        # Agenda du professeur lui-même : son nom n'est pas répété.
        self.assertEqual(entry["teacher"], "")
        # Ni e-mail ni téléphone de la famille.
        self.assertNotIn("example.invalid", str(data))

    def test_nom_du_professeur_pour_l_agenda_d_un_autre(self):
        for user in (self.manager, self.prof_carla):
            AgendaReminder.objects.create(user=user, booking=self.lesson, minutes=15)
            self.assertEqual(self.data(user)["reminders"][0]["teacher"], "Alice Martin")

    def test_son_choisi(self):
        AgendaDisplay.objects.create(user=self.prof_alice, reminder_sound=True)
        self.assertTrue(self.data(self.prof_alice)["sound"])

    def test_agenda_plus_visible(self):
        AgendaReminder.objects.create(user=self.manager_alice, booking=self.lesson, minutes=15)
        self.manager_alice.perimeter.clear()
        self.assertEqual(self.data(self.manager_alice)["reminders"], [])

    def test_lecture_automatique_ne_prolonge_pas_la_session(self):
        from core.middleware import SESSION_ACTIVITY, SESSION_LOGIN_AT

        self.login(self.prof_alice)
        session = self.client.session
        stamp = int(NOW.timestamp()) - 600
        session[SESSION_LOGIN_AT] = stamp
        session[SESSION_ACTIVITY] = stamp
        session.save()
        self.data(self.prof_alice, client=self.client)
        self.assertEqual(self.client.session[SESSION_ACTIVITY], stamp)
        # Un clic (ignorer) compte, lui, comme une activité.
        self.act(self.prof_alice, "ignorer", client=self.client)
        self.assertEqual(self.client.session[SESSION_ACTIVITY], int(NOW.timestamp()))

    def test_rendez_vous_annule(self):
        Booking.objects.filter(pk=self.lesson.pk).update(status=Booking.Status.CANCELLED)
        self.assertEqual(self.data(self.prof_alice)["reminders"], [])


# ---------------------------------------------------------------------------
# Actions : ouvrir, rappeler dans, ignorer ; droits ; sans script
# ---------------------------------------------------------------------------


class ActionTests(ReminderTestCase):
    def test_ignorer_en_json(self):
        response = self.act(self.prof_alice, "ignorer")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["pending"], 0)
        self.assertEqual(data["reminders"][0]["state"], "done")
        self.assertIsNotNone(AgendaReminderState.objects.get(user=self.prof_alice).done_at)

    def test_rappeler_dans(self):
        for minutes, label in ((5, "13:50"), (15, "14:00"), (60, "14:45")):
            response = self.act(self.prof_alice, "reporter", minutes=str(minutes))
            self.assertEqual(response.status_code, 200)
            entry = response.json()["reminders"][0]
            self.assertEqual((entry["state"], entry["snoozed"], entry["alert_time"]), ("upcoming", True, label))
            state = AgendaReminderState.objects.get(user=self.prof_alice)
            self.assertEqual(state.snoozed_until, NOW + dt.timedelta(minutes=minutes))
            self.assertIsNone(state.done_at)
        # 15 minutes plus tard (report d'une heure en dernier) : pas encore revenu ; une heure plus tard, l'élément
        # est fini : il ne revient plus.
        self.assertEqual(self.data(self.prof_alice, now=NOW + dt.timedelta(minutes=15))["pending"], 0)

    def test_rappeler_dans_5_minutes_revient(self):
        self.act(self.prof_alice, "reporter", minutes="5")
        self.assertEqual(self.data(self.prof_alice, now=NOW + dt.timedelta(minutes=4))["pending"], 0)
        self.assertEqual(self.data(self.prof_alice, now=NOW + dt.timedelta(minutes=5))["pending"], 1)

    def test_delai_inconnu(self):
        response = self.act(self.prof_alice, "reporter", minutes="7")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(AgendaReminderState.objects.exists())
        response = self.act(self.prof_alice, "effacer")
        self.assertEqual(response.status_code, 400)

    def test_rappel_inconnu_ou_d_un_autre(self):
        response = self.act(self.prof_alice, "ignorer", key="booking-999-15-0")
        self.assertEqual(response.status_code, 404)
        self.assertIn("error", response.json())
        # Bruno ne voit pas l'agenda d'Alice : la clé du rappel d'Alice ne lui sert à rien.
        response = self.act(self.prof_bruno, "ignorer")
        self.assertEqual(response.status_code, 404)
        # Le gestionnaire voit l'agenda, mais ce rappel n'est pas le sien.
        response = self.act(self.manager, "ignorer")
        self.assertEqual(response.status_code, 404)
        self.assertFalse(AgendaReminderState.objects.exists())

    def test_sans_script(self):
        page_url = self.url("staff:my_reminders")
        response = self.act(self.prof_alice, "reporter", json=False, minutes="15", next=page_url)
        self.assertRedirects(response, page_url, fetch_redirect_response=False)
        self.assertEqual(self.messages_of(response), ["Rappel reporté à 14:00."])
        response = self.act(self.prof_alice, "ignorer", json=False)
        self.assertRedirects(response, page_url, fetch_redirect_response=False)
        self.assertEqual(self.messages_of(response)[-1], "Rappel ignoré.")
        response = self.act(self.prof_alice, "ignorer", json=False, key="booking-999-15-0")
        self.assertRedirects(response, page_url, fetch_redirect_response=False)
        self.assertEqual(self.messages_of(response)[-1], "Ce rappel n'est plus dans votre liste.")

    def test_retour_hors_du_site_refuse(self):
        response = self.act(self.prof_alice, "ignorer", json=False, next="https://exemple.invalid/")
        self.assertRedirects(response, self.url("staff:my_reminders"), fetch_redirect_response=False)

    def test_post_seulement_et_jeton_csrf(self):
        self.login(self.prof_alice)
        self.assertEqual(self.client.get(self.url("staff:reminder_action")).status_code, 405)
        client = Client(enforce_csrf_checks=True)
        self.login(self.prof_alice, client)
        with frozen():
            response = client.post(self.url("staff:reminder_action"), {"cle": self.key, "action": "ignorer"})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(AgendaReminderState.objects.exists())

    def test_agent_non_connecte(self):
        for name in ("staff:my_reminders", "staff:agenda_reminders"):
            response = Client().get(self.url(name))
            self.assertEqual(response.status_code, 302)
            self.assertIn("/gestion/connexion", response["Location"])
        response = Client().post(self.url("staff:reminder_action"), {"cle": self.key, "action": "ignorer"})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(AgendaReminderState.objects.exists())


# ---------------------------------------------------------------------------
# Cloche, fenêtre et page « Mes rappels »
# ---------------------------------------------------------------------------

STAFF_PAGES = (
    ("staff:agenda", {}),
    ("staff:bookings", {}),
    ("staff:agenda_display", {}),
    ("staff:my_reminders", {}),
    ("reports:home", {}),
    ("accounts:my_sessions", {}),
)


class BellTests(ReminderTestCase):
    def test_cloche_et_fenetre_sur_toutes_les_pages_des_agents(self):
        pages = [*STAFF_PAGES, ("administration:home", {})]
        for name, query in pages:
            page = self.page(self.admin if name.startswith("administration") else self.prof_alice, name, **query)
            self.assertIn('id="rappels-cloche"', page, name)
            self.assertIn('id="rappels-fenetre"', page, name)
            self.assertIn('id="rappels-annonce"', page, name)
            self.assertIn("resco/js/rappels.js", page, name)

    def test_pastille_du_nombre_a_traiter(self):
        page = self.page(self.prof_alice)
        self.assertIn('<span class="reminder-badge" aria-hidden="true">1</span>', page)
        self.assertIn(", 1 à traiter", page)
        self.assertIn(f'href="{self.url("staff:my_reminders")}"', page)
        # Avant l'heure du rappel : pas de pastille.
        page = self.page(self.prof_alice, now=far(1, 13))
        self.assertIn('class="reminder-badge" aria-hidden="true" hidden', page)

    def test_rien_pour_un_lecteur(self):
        page = self.page(self.reader)
        self.assertNotIn("rappels-cloche", page)
        self.assertNotIn("rappels.js", page)

    def test_rien_sur_les_pages_des_familles(self):
        self.login(self.prof_alice)
        with frozen():
            page = self.client.get("/").content.decode()
        self.assertNotIn("rappels-cloche", page)
        self.assertNotIn("rappels.js", page)

    def test_ni_script_ni_style_dans_la_page(self):
        page = self.page(self.prof_alice)
        self.assertEqual(re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", page), [])
        self.assertNotRegex(page, r"\sstyle=")

    def test_l_ancienne_alerte_de_l_agenda_a_disparu(self):
        page = self.page(self.prof_alice)
        self.assertNotIn("reminder-zone", page)
        self.assertNotIn("staff/rappels.js", page)


class MyRemindersPageTests(ReminderTestCase):
    def test_liste_et_boutons(self):
        page = self.page(self.prof_alice, "staff:my_reminders")
        self.assertIn("1 rappel à traiter", page)
        self.assertIn("Léa Martin – Violon", page)
        self.assertIn("À traiter, dans 15 minutes", page)
        for value in ('value="ouvrir"', 'value="ignorer"', 'name="minutes" value="5"', 'value="15"', 'value="60"'):
            self.assertIn(value, page)
        self.assertIn("Alt + Maj + R", page)

    def test_rappel_traite_reste_dans_la_liste_du_jour(self):
        self.act(self.prof_alice, "ignorer")
        page = self.page(self.prof_alice, "staff:my_reminders")
        self.assertIn("Aucun rappel à traiter", page)
        self.assertIn("Léa Martin – Violon", page)
        self.assertIn('<p class="reminder-page-state">Vu</p>', page)
        self.assertNotIn('value="ignorer"', page)

    def test_lecteur(self):
        page = self.page(self.reader, "staff:my_reminders")
        self.assertIn("Aucun rappel aujourd'hui. Les rappels se choisissent dans un agenda que vous gérez.", page)
        self.assertNotIn("Fenêtre de rappel", page)


class SoundSettingTests(ReminderTestCase):
    def form_data(self, **extra):
        data = {
            "booking_colors": "teacher", "start_hour": "8", "end_hour": "19", "weekdays": ["0", "1", "2", "3", "4"],
            "default_view": "semaine", "scale": "normal", "show_time": "on",
        }
        data.update(extra)
        return data

    def test_coupe_par_defaut_puis_choisi(self):
        page = self.page(self.prof_alice, "staff:agenda_display")
        self.assertIn('name="reminder_sound"', page)
        self.assertNotRegex(page, r'name="reminder_sound"[^>]*checked')
        self.assertIn('id="rappels-tester-son" hidden', page)
        with frozen():
            response = self.client.post(self.url("staff:agenda_display"), self.form_data(reminder_sound="on"))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(AgendaDisplay.objects.get(user=self.prof_alice).reminder_sound)
        self.assertTrue(self.data(self.prof_alice)["sound"])
        self.assertIn("Son à l'arrivée d'un rappel&nbsp;: activé", self.page(self.prof_alice, "staff:my_reminders"))

    def test_pas_propose_a_un_lecteur(self):
        page = self.page(self.reader, "staff:agenda_display")
        self.assertNotIn("reminder_sound", page)
