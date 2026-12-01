"""Créneaux prioritaires, côté administration : corrections après la première relecture.

- « Ajouter une ouverture prioritaire » depuis l'agenda en vue « Tous les professeurs » : choix du professeur
  (seulement ceux dont l'agent gère le planning), puis le formulaire habituel, retour à l'agenda conservé.
- Journal de sécurité : une ouverture modifiée s'écrit en français et en heure de Paris (« Avant » et « Après »
  comparables), y compris les entrées écrites avant cette correction ; un autre créneau choisi après un remplacement
  a son propre libellé ; la réponse « examen » n'apparaît jamais.
"""

import datetime as dt
import html
import re
from urllib.parse import parse_qs, urlparse

from django.test import Client, TestCase
from django.urls import reverse

from administration.tests.admin_helpers import AdminTestCase, login, url
from administration.views_journal import detail_lines
from core import security, timeutils
from core.models import AvailabilityException, SecurityEvent, StaffUser
from core.tests.factories import make_teacher, make_user, next_weekday

Role = StaffUser.Role
NBSP = chr(0xA0)
CHOOSE = "administration:availability_open_add_choose"


class ChooseTeacherTests(TestCase):
    def setUp(self):
        self.alice = make_teacher("Alice Martin", windows=())
        self.bruno = make_teacher("Bruno Petit", windows=())
        self.carla = make_teacher("Carla Durand", windows=())
        self.manager = make_user(Role.MANAGER)
        self.manager_two = make_user(Role.MANAGER, all_teachers=False)
        self.manager_two.perimeter.add(self.alice, self.bruno)
        self.prof = make_user(Role.PROFESSOR, teacher=self.alice)
        self.reader = make_user(Role.READER)
        self.day = next_weekday(3, weeks_ahead=2).date()
        self.agenda = f"{reverse('staff:agenda')}?semaine={self.day.isoformat()}&prof="
        self.query = {"prioritaire": "1", "jour": self.day.isoformat(), "next": self.agenda}

    def text(self, response):
        return html.unescape(response.content.decode())

    def get(self, user, **extra):
        login(self.client, user)
        return self.client.get(reverse(CHOOSE), {**self.query, **extra})

    def test_page_de_choix(self):
        response = self.get(self.manager_two)
        self.assertEqual(response.status_code, 200)
        page = self.text(response)
        self.assertIn("Ajouter des créneaux prioritaires", page)
        self.assertIn("Pour quel professeur", page)
        self.assertIn("Alice Martin", page)
        self.assertIn("Bruno Petit", page)
        self.assertNotIn("Carla Durand", page)  # hors de son périmètre
        # Formulaire GET : le jour, la case « prioritaire » et le retour à l'agenda sont gardés.
        self.assertRegex(page, r'<form method="get"')
        self.assertIn('name="prioritaire" value="1"', page)
        self.assertIn(f'name="jour" value="{self.day.isoformat()}"', page)
        self.assertIn("Retour à l'agenda", page)
        self.assertIn(f'href="{self.agenda}"', page)

    def test_professeur_choisi_mene_au_formulaire(self):
        response = self.get(self.manager_two, prof=str(self.bruno.pk))
        self.assertEqual(response.status_code, 302)
        target = urlparse(response["Location"])
        self.assertEqual(target.path, reverse("administration:availability_open_add", args=[self.bruno.pk]))
        query = parse_qs(target.query)
        self.assertEqual(query["prioritaire"], ["1"])
        self.assertEqual(query["jour"], [self.day.isoformat()])
        self.assertEqual(query["next"], [self.agenda])
        # Le formulaire suit : case cochée, retour à l'agenda.
        page = self.text(self.client.get(response["Location"]))
        self.assertRegex(page, r'name="priority"[^>]*checked')

    def test_professeur_hors_du_perimetre_refuse(self):
        response = self.get(self.manager_two, prof=str(self.carla.pk))
        self.assertEqual(response.status_code, 200)
        self.assertIn("Choisissez un professeur de la liste.", self.text(response))

    def test_aucun_professeur_choisi(self):
        response = self.get(self.manager_two, prof="")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Choisissez un professeur.", self.text(response))

    def test_un_seul_professeur_gere_va_directement_au_formulaire(self):
        response = self.get(self.prof)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            response["Location"].startswith(reverse("administration:availability_open_add", args=[self.alice.pk]))
        )

    def test_lecteur_refuse(self):
        response = self.get(self.reader)
        self.assertEqual(response.status_code, 403)
        self.assertTrue(SecurityEvent.objects.filter(kind="availability_refused", user=self.reader).exists())

    def test_personne_non_connectee(self):
        response = Client().get(reverse(CHOOSE))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/connexion", response["Location"])

    def test_formulaire_seulement_en_get(self):
        login(self.client, self.manager)
        response = self.client.post(reverse(CHOOSE), {"prof": self.alice.pk})
        self.assertEqual(response.status_code, 405)
        self.assertFalse(AvailabilityException.objects.exists())

    def test_retour_hors_de_l_agenda_ignore(self):
        response = self.get(self.manager, prof=str(self.alice.pk), next="https://exemple.invalid/piege")
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("exemple.invalid", response["Location"])
        page = self.text(self.get(self.manager, next="//exemple.invalid/"))
        self.assertNotIn("exemple.invalid", page)
        self.assertIn("Retour aux disponibilités", page)

    def test_ouverture_ordinaire(self):
        response = self.get(self.manager_two, prioritaire="")
        self.assertIn("Ajouter des créneaux ponctuels", self.text(response))


class OpeningJournalTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.day = next_weekday(2, weeks_ahead=2).date()

    def security_page(self):
        response = self.client.get(url("security"))
        self.assertEqual(response.status_code, 200)
        return re.sub(r' value="[^"]*"', "", html.unescape(response.content.decode()))

    def opening(self, hours=48):
        start = timeutils.aware(self.day, dt.time(10, 0))
        return AvailabilityException.objects.create(
            teacher=self.teacher, kind="open", starts_at=start, ends_at=start + dt.timedelta(hours=2),
            priority=True, replace_hours=hours,
        )

    def test_ouverture_modifiee_lisible_et_comparable(self):
        opening = self.opening()
        response = self.client.post(
            reverse("administration:availability_open_edit", args=[opening.pk]),
            {"date": self.day.isoformat(), "start_time": "10:00", "end_time": "12:00", "reason": "",
             "priority": "on", "priority_reason": "élèves qui préparent un examen", "replacement": "delai",
             "replace_hours": "24"},
        )
        self.assertEqual(response.status_code, 302)
        event = SecurityEvent.objects.get(kind="availability_open_updated")
        # Enregistré en heure de Paris, « Avant » comme « Après ».
        self.assertEqual(event.detail["before"]["starts_at"], event.detail["after"]["starts_at"])
        page = self.security_page()
        day = f"{self.day:%d/%m/%Y}"
        self.assertIn("Créneaux ponctuels ou prioritaires modifiés", page)
        self.assertIn(f"Début{NBSP}: {day} 10:00", page)
        self.assertIn(f"Fin{NBSP}: {day} 12:00", page)
        self.assertEqual(page.count(f"Début{NBSP}: {day} 10:00"), 2)
        self.assertIn(f"Créneaux prioritaires{NBSP}: oui", page)
        self.assertIn(f"Proposés en priorité aux{NBSP}: élèves qui préparent un examen", page)
        self.assertIn("par un élève prioritaire" + f"{NBSP}: jusqu'à 48 heures avant le rendez-vous", page)
        self.assertIn(f"{NBSP}: jusqu'à 24 heures avant le rendez-vous", page)
        for code in ("starts_at", "ends_at", "replace_hours", "priority_reason", "+00:00", "+01:00", "T10:00"):
            with self.subTest(code=code):
                self.assertNotIn(code, page)

    def test_avant_puis_apres_debut_puis_fin(self):
        # En base (jsonb), les clés ne gardent pas l'ordre d'écriture : la page remet « Avant » puis « Après », et
        # dans chacun le début avant la fin.
        opening = self.opening()
        self.client.post(
            reverse("administration:availability_open_edit", args=[opening.pk]),
            {"date": self.day.isoformat(), "start_time": "10:00", "end_time": "12:00", "reason": "",
             "priority": "on", "priority_reason": "élèves qui préparent un examen", "replacement": "delai",
             "replace_hours": "24"},
        )
        page = self.security_page()
        row = page[page.rindex("Créneaux ponctuels ou prioritaires modifiés"):]  # la ligne du tableau, après le menu du filtre
        self.assertLess(row.index(f"Avant{NBSP}:"), row.index(f"Après{NBSP}:"))
        before = row[row.index(f"Avant{NBSP}:"):row.index(f"Après{NBSP}:")]
        self.assertLess(before.index("Début"), before.index("Fin"))
        self.assertLess(before.index("Fin"), before.index("Créneaux prioritaires"))
        self.assertLess(before.index("Créneaux prioritaires"), before.index("Remplacement"))

    def test_champs_modifies_en_francais(self):
        security.log_event(
            "staff_booking_updated", None, user=self.admin, booking=4, fields=["instrument", "priority_answer"]
        )
        page = self.security_page()
        self.assertIn(
            f"Champs modifiés{NBSP}: instrument, réponse à la question du créneau prioritaire", page
        )
        self.assertNotIn("priority_answer", page)

    def test_pas_de_remplacement_lisible(self):
        self.client.post(
            reverse("administration:availability_open_add", args=[self.teacher.pk]),
            {"date": self.day.isoformat(), "start_time": "10:00", "end_time": "11:00", "reason": "",
             "priority": "on", "priority_reason": "élèves qui préparent un examen", "replacement": "aucun",
             "replace_hours": ""},
        )
        self.assertIsNone(AvailabilityException.objects.get().replace_hours)
        page = self.security_page()
        self.assertIn("Créneaux ponctuels ou prioritaires ajoutés", page)
        self.assertIn(f"{NBSP}: pas de remplacement", page)

    def test_ouverture_ordinaire_sans_details_prioritaires(self):
        self.client.post(
            reverse("administration:availability_open_add", args=[self.teacher.pk]),
            {"date": self.day.isoformat(), "start_time": "10:00", "end_time": "11:00", "reason": ""},
        )
        event = SecurityEvent.objects.get(kind="availability_open_added")
        # « duration » vide : la durée habituelle du professeur (durées différentes selon les heures, 0.7.0-rc2).
        self.assertEqual(set(event.detail), {"teacher", "opening", "starts_at", "ends_at", "priority", "duration"})
        self.assertIsNone(event.detail["duration"])
        self.assertIn(f"Créneaux prioritaires{NBSP}: non", self.security_page())

    def test_anciennes_entrees_en_utc_affichees_en_heure_de_paris(self):
        # Entrée écrite avant cette correction : « Avant » relu en base (UTC), « Après » venu du formulaire.
        security.log_event(
            "availability_open_updated", None, user=self.admin, teacher=self.teacher.pk, opening=7,
            before={"starts_at": "2026-11-11T09:00:00+00:00", "ends_at": "2026-11-11T11:00:00+00:00",
                    "priority": True, "replace_hours": 48},
            after={"starts_at": "2026-11-11T10:00:00+01:00", "ends_at": "2026-11-11T12:00:00+01:00",
                   "priority": True, "replace_hours": None},
        )
        page = self.security_page()
        self.assertEqual(page.count(f"Début{NBSP}: 11/11/2026 10:00"), 2)
        self.assertEqual(page.count(f"Fin{NBSP}: 11/11/2026 12:00"), 2)
        self.assertNotIn("+00:00", page)

    def test_fermeture_en_heure_de_paris(self):
        # Les fermetures gardent l'ISO en UTC : la page l'écrit en heure de Paris (heure d'été ici).
        security.log_event(
            "availability_closure_deleted", None, user=self.admin, teacher=self.teacher.pk, closure=3,
            starts_at="2027-06-01T07:30:00+00:00", ends_at="2027-06-01T16:00:00+00:00",
        )
        page = self.security_page()
        self.assertIn(f"Début{NBSP}: 01/06/2027 09:30", page)
        self.assertIn(f"Fin{NBSP}: 01/06/2027 18:00", page)

    def test_valeur_illisible_affichee_telle_quelle(self):
        lines = detail_lines({"starts_at": "pas une date"}, {})
        self.assertEqual(lines, [f"Début{NBSP}: pas une date"])

    def test_horaire_hebdomadaire_lisible(self):
        security.log_event(
            "availability_weekly_updated", None, user=self.admin, teacher=self.teacher.pk, rule=4,
            before={"weekday": 1, "start": "14:00", "end": "17:00", "valid_from": None, "valid_until": None},
            after={"weekday": 2, "start": "14:00", "end": "18:00", "valid_from": "2026-12-01",
                   "valid_until": None},
        )
        page = self.security_page()
        self.assertIn(f"Horaire n°{NBSP}: 4", page)
        self.assertIn(f"Jour{NBSP}: mardi", page)
        self.assertIn(f"Jour{NBSP}: mercredi", page)
        self.assertIn(f"Valable à partir du{NBSP}: 01/12/2026", page)
        for code in ("weekday", "valid_from", "valid_until"):
            self.assertNotIn(code, page)


class FamilyJournalTests(AdminTestCase):
    def test_autre_creneau_apres_un_remplacement(self):
        security.log_event("personal_rebook_elsewhere", None, booking=15, previous=13)
        response = self.client.get(url("security"))
        page = html.unescape(response.content.decode())
        self.assertIn("Autre créneau choisi par la famille après un remplacement par un élève prioritaire", page)
        self.assertNotIn("après le délai de confirmation", re.sub(r"<select.*?</select>", "", page, flags=re.S))

    def test_reponse_jamais_dans_le_journal(self):
        security.log_event("public_booking_created", None, booking=13, teacher=self.teacher.pk, replaced=12)
        page = html.unescape(self.client.get(url("security")).content.decode())
        self.assertNotIn("Réponse à la question du créneau prioritaire", page)
        self.assertIn(f"Rendez-vous remplacé (identifiant){NBSP}: 12", page)
