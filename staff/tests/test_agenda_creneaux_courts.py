"""Agenda : une semaine de rendez-vous courts (créneaux de 15 minutes) se lit sur la tablette.

Exemple du propriétaire : Inès Lambert reçoit le mardi de 09:00 à 12:00 en créneaux de 15 minutes. À l'échelle
d'origine (2,4 px par minute), un rendez-vous de 15 minutes faisait 36 px : case compacte, nom de l'élève coupé en
800 × 1280, créneaux libres de 36 px au doigt (44 px demandés). Avec la hauteur « Normale » (l'origine), une semaine
qui compte un rendez-vous ou un créneau de moins de 25 minutes est dessinée en « Très grande » (4 px par minute :
60 px pour 15 minutes) SUR UN ÉCRAN TACTILE seulement (classe agenda-scale-doigt, règle @media (pointer:coarse)) ; à
la souris, elle garde l'échelle normale, et ses cases courtes sont compactes, leur détail dans la bulle au survol, au
clic et au focus clavier (audit du 21 décembre 2026, constat DES-01 : en « Très grande » partout, un ordinateur ne
montrait que 2 cases sur 9). « Grande » ou « Très grande », choisies par l'agent dans « Personnaliser mon agenda », sont
gardées telles quelles ; « Normale, sans agrandissement » garde l'échelle normale toutes les semaines
(staff/tests/test_agenda_hauteur_fixe.py). Le rendu dans Chromium (nom entier dans la case, créneaux libres de 44 px au moins en
800 × 1280) est vérifié par e2e/agenda-tablette.cjs (staff/tests/test_agenda_tablette_js.py).
"""

import datetime as dt
import re
from html import unescape
from types import SimpleNamespace

from django.test import SimpleTestCase
from django.urls import reverse

from core.models import AgendaDisplay
from staff import agenda
from staff.affichage import AgendaLook
from staff.tests.helpers import FAR_MONDAY, StaffTestCase, far


def case(start, minutes, **extra):
    return SimpleNamespace(starts_at=start, ends_at=start + dt.timedelta(minutes=minutes), **extra)


class ShortCasesTests(SimpleTestCase):
    def test_seuil_de_25_minutes(self):
        self.assertEqual(agenda.SHORT_MINUTES, 25)
        self.assertTrue(agenda.has_short_cases([case(far(1, 9), 30), case(far(1, 10), 15)]))
        self.assertTrue(agenda.has_short_cases([case(far(1, 9), 20)]))
        self.assertFalse(agenda.has_short_cases([case(far(1, 9), 25), case(far(1, 10), 60)]))
        self.assertFalse(agenda.has_short_cases([]))

    def test_les_heures_fermees_ne_comptent_pas(self):
        self.assertFalse(agenda.has_short_cases([case(far(1, 9), 15, is_closure=True)]))

    def test_echelle_de_la_semaine(self):
        short, usual = [case(far(1, 9), 15)], [case(far(1, 9), 30)]
        normal = AgendaLook(AgendaDisplay())
        self.assertEqual(normal.week_scale(short), "normal")
        self.assertEqual(normal.grid_scale_class(short), agenda.TOUCH_SCALE_CLASS)
        self.assertEqual(normal.week_scale(usual), "normal")
        self.assertEqual(normal.grid_scale_class(usual), "")
        # Choix de l'agent : toujours gardé.
        self.assertEqual(AgendaLook(AgendaDisplay(scale="large"), saved=True).week_scale(short), "large")
        self.assertEqual(AgendaLook(AgendaDisplay(scale="xlarge"), saved=True).week_scale(usual), "xlarge")
        self.assertEqual(AgendaLook(AgendaDisplay(scale="large"), saved=True).grid_scale_class(short), "agenda-scale-large")

    def test_agrandissement_au_doigt_seulement_dans_la_feuille(self):
        sheet = agenda.grid_stylesheet()
        rule = next(line for line in sheet.splitlines() if agenda.TOUCH_SCALE_CLASS in line)
        self.assertTrue(rule.startswith("@media (pointer:coarse){"), rule)
        self.assertIn(f".{agenda.TOUCH_SCALE_CLASS}{{--ag-ppm:.25rem}}", rule)

    def test_un_rendez_vous_de_15_minutes_n_est_plus_compact(self):
        rows = [case(far(1, 9), 15, teacher_color="#2a6f97")]
        compact = agenda.build_week(rows, FAR_MONDAY, FAR_MONDAY, pixels_per_minute=agenda.SCALES["normal"])
        self.assertTrue(compact.days[1].events[0].compact)  # 36 px
        larger = agenda.build_week(rows, FAR_MONDAY, FAR_MONDAY, pixels_per_minute=agenda.SCALES["xlarge"])
        self.assertFalse(larger.days[1].events[0].compact)  # 60 px


class AgendaPageTests(StaffTestCase):
    def page(self):
        self.login(self.manager)
        response = self.client.get(reverse("staff:agenda"), {"semaine": FAR_MONDAY.isoformat(), "prof": self.alice.pk})
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def scroll_classes(self, html):
        return re.search(r'<div class="agenda-scroll ([^"]*)"', html).group(1).split()

    def test_semaine_de_rendez_vous_courts_dessinee_plus_haute_au_doigt(self):
        self.booking(self.alice, far(1, 9), minutes=15, student_first_name="Lila", student_last_name="Morel")
        html = self.page()
        self.assertIn("agenda-scale-doigt", self.scroll_classes(html))
        self.assertNotIn("agenda-scale-xlarge", html)
        # Échelle écrite par le serveur : celle de la souris ; le script lit l'échelle dessinée (--ag-ppm).
        self.assertIn('data-pixels-per-minute="2.4"', html)
        # Case compacte à la souris (36 px) ; au doigt, staff.css lui rend la présentation d'une case ordinaire.
        event = re.search(r'<a class="agenda-event[^"]*"[^>]*title="09:00 – 09:15[^"]*"', html).group(0)
        self.assertIn("compact-event", event)

    def test_semaine_ordinaire_inchangee(self):
        self.booking(self.alice, far(1, 9), minutes=30)
        html = self.page()
        self.assertFalse([name for name in self.scroll_classes(html) if name.startswith("agenda-scale-")])
        self.assertIn('data-pixels-per-minute="2.4"', html)

    def test_le_choix_de_l_agent_reste_prioritaire(self):
        AgendaDisplay.objects.create(user=self.manager, scale=AgendaDisplay.Scale.LARGE)
        self.booking(self.alice, far(1, 9), minutes=15)
        html = self.page()
        self.assertIn("agenda-scale-large", self.scroll_classes(html))
        self.assertNotIn("agenda-scale-xlarge", html)
        self.assertIn('data-pixels-per-minute="3.2"', html)

    def test_l_aide_de_personnaliser_mon_agenda_le_dit(self):
        self.login(self.manager)
        html = unescape(self.client.get(reverse("staff:agenda_display")).content.decode())
        expected = (
            "« Normale, agrandie au doigt les semaines de créneaux courts » passe d'elle-même à « Très grande », "
            "sur un écran tactile seulement, les semaines qui ont des rendez-vous ou des créneaux de moins de 25 minutes ; "
            "à la souris, ces rendez-vous courts sont dessinés en petit, leur détail dans la bulle au survol et au clic."
        )
        self.assertTrue(expected in html, expected)
