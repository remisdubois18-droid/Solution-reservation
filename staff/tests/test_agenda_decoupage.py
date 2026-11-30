"""Agenda : une ouverture déplacée, étirée ou dupliquée suit le découpage des rendez-vous du jour d'arrivée.

Même règle que la page « Modifier une ouverture » (administration/forms_availability.py, demande du propriétaire du
30 novembre 2026 : un professeur ne peut pas être à deux endroits à la fois) : si les heures déposées ne tombent pas
sur le découpage des horaires habituels ou d'une autre ouverture qu'elles chevauchent ou touchent, rien n'est écrit,
la fenêtre montre des heures alignées (jamais d'envoi direct), et des heures décalées envoyées sont refusées.
Alice : mardi et mercredi de 09:00 à 18:00, rendez-vous de 30 minutes ; rien le lundi. Heure figée.
"""

import re

from core.models import AvailabilityException
from staff.tests.helpers import far
from staff.tests.test_agenda_glisser import GlisserTestCase

TUESDAY = "2035-03-06"
MESSAGE = (
    "Les rendez-vous de ce jour-là sont découpés toutes les 30 minutes à partir de 09:00. "
    "Nous proposons 10:30 – 11:00 : vérifiez puis confirmez."
)


def plain(text):
    return " ".join(text.replace(" ", " ").split())


def value_of(html, name):
    tag = re.search(rf'<input[^>]*name="{name}"[^>]*>', html).group(0)
    return re.search(r'value="([^"]*)"', tag).group(1)


class AgendaOpeningGridTests(GlisserTestCase):
    def setUp(self):
        super().setUp()
        self.opening = self.exception(start=far(0, 10), end=far(0, 11))  # lundi : aucun horaire habituel
        self.login(self.manager)

    def moment(self, day, start, end):
        return {"prof": self.alice.pk, "jour": day, "debut": start, "jour_fin": day, "fin": end}

    def test_glisser_sur_des_heures_decalees_montre_des_heures_alignees(self):
        url = self.url("staff:agenda_move", "ouverture", self.opening.pk, jour=TUESDAY, debut="10:15", direct="1",
                       fragment="1")
        html = self.html(self.client.get(url))
        self.assertIn(MESSAGE, plain(html))
        self.assertNotIn("data-auto-submit", html)
        self.assertIn('id="error-summary"', html)
        self.assertEqual((value_of(html, "debut"), value_of(html, "fin")), ("10:30", "11:00"))
        self.assertEqual(self.refresh(self.opening).starts_at, far(0, 10))

    def test_glisser_un_jour_sans_horaire_reste_direct(self):
        url = self.url("staff:agenda_move", "ouverture", self.opening.pk, jour="2035-03-12", debut="10:15",
                       direct="1", fragment="1")
        html = self.html(self.client.get(url))
        self.assertIn("data-auto-submit", html)
        self.assertNotIn("découpés toutes les", html)

    def test_deplacer_des_heures_decalees_refuse_puis_heures_proposees_enregistrees(self):
        url = self.url("staff:agenda_move", "ouverture", self.opening.pk)
        response = self.client.post(url, self.moment(TUESDAY, "10:15", "11:15"))
        self.assertEqual(response.status_code, 200)
        self.assertIn(MESSAGE, plain(self.html(response)))
        self.assertEqual(self.refresh(self.opening).starts_at, far(0, 10))
        response = self.client.post(url, self.moment(TUESDAY, "10:30", "11:00"))
        self.assertEqual(response.status_code, 302)
        opening = self.refresh(self.opening)
        self.assertEqual((opening.starts_at, opening.ends_at), (far(1, 10, 30), far(1, 11)))

    def test_dupliquer_sur_des_heures_decalees(self):
        url = self.url("staff:agenda_copy", "ouverture", self.opening.pk, jour=TUESDAY, debut="10:15", direct="1",
                       fragment="1")
        html = self.html(self.client.get(url))
        self.assertIn(MESSAGE, plain(html))
        self.assertNotIn("data-auto-submit", html)
        url = self.url("staff:agenda_copy", "ouverture", self.opening.pk)
        response = self.client.post(url, self.moment(TUESDAY, "10:15", "11:15"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(AvailabilityException.objects.count(), 1)
        response = self.client.post(url, self.moment(TUESDAY, "10:30", "11:00"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(AvailabilityException.objects.count(), 2)

    def test_etirer_jusqu_a_une_heure_decalee(self):
        touching = self.exception(start=far(1, 18), end=far(1, 19))  # mardi, prolonge les horaires (fin à 18:00)
        url = self.url("staff:agenda_move", "ouverture", touching.pk, jour_fin=TUESDAY, fin="19:10", fragment="1")
        html = plain(self.html(self.client.get(url)))
        self.assertIn("Nous proposons 18:00 – 19:00 : vérifiez puis confirmez.", html)
        self.assertEqual(self.refresh(touching).ends_at, far(1, 19))
        # Ouverture isolée (lundi) : elle a son propre découpage, l'étirer reste possible tel quel.
        url = self.url("staff:agenda_move", "ouverture", self.opening.pk, jour_fin="2035-03-05", fin="11:10",
                       fragment="1")
        self.assertNotIn("découpés toutes les", self.html(self.client.get(url)))
