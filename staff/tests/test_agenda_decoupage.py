"""Agenda : une ouverture déplacée, étirée ou dupliquée suit le découpage des rendez-vous du jour d'arrivée.

Même règle que la page « Modifier une ouverture » (administration/forms_availability.py, demande du propriétaire du
30 novembre 2026 : un professeur ne peut pas être à deux endroits à la fois) : si les heures déposées ne tombent pas
sur le découpage des horaires habituels ou d'une autre ouverture qu'elles chevauchent ou touchent, rien n'est écrit,
la fenêtre montre des heures alignées (jamais d'envoi direct), et des heures décalées envoyées sont refusées.
Alice : mardi et mercredi de 09:00 à 18:00, rendez-vous de 30 minutes ; rien le lundi. Heure figée.
"""

import re

from core.models import AvailabilityException, SecurityEvent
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


class AgendaOpeningDurationTests(GlisserTestCase):
    """Deux durées différentes ne vont jamais sur les mêmes heures quand on déplace, duplique ou étire des créneaux
    ponctuels dans l'agenda (staff/agenda_moves.opening_grid_error, même règle que la page « Modifier ») : rien n'est
    écrit, rien n'est inscrit au journal, la fenêtre dit quoi faire. Les créneaux ponctuels de ces tests durent
    1 heure ; Alice est ouverte le mardi de 09:00 à 18:00 en 30 minutes (horaires habituels)."""

    MESSAGE = (
        "Ce jour-là, les rendez-vous de 09:00 à 18:00 durent 30 minutes. Ces créneaux durent 1 heure : choisissez "
        "d'autres heures, ou changez d'abord leur durée avec « Modifier »."
    )

    def setUp(self):
        super().setUp()
        self.opening = self.exception(start=far(0, 10), end=far(0, 12), duration=60)  # lundi : aucun horaire
        self.login(self.manager)
        self.events_before = SecurityEvent.objects.count()

    def moment(self, day, start, end):
        return {"prof": self.alice.pk, "jour": day, "debut": start, "jour_fin": day, "fin": end}

    def assertNothingWritten(self, item, starts_at, ends_at):
        item = self.refresh(item)
        self.assertEqual((item.starts_at, item.ends_at, item.duration), (starts_at, ends_at, 60))
        self.assertEqual(SecurityEvent.objects.count(), self.events_before)

    def test_deplacer_sur_des_heures_d_une_autre_duree_refuse(self):
        url = self.url("staff:agenda_move", "ouverture", self.opening.pk)
        response = self.client.post(url, self.moment(TUESDAY, "10:00", "12:00"))
        self.assertEqual(response.status_code, 200)
        self.assertIn(self.MESSAGE, plain(self.html(response)))
        self.assertNothingWritten(self.opening, far(0, 10), far(0, 12))

    def test_dupliquer_sur_des_heures_d_une_autre_duree_refuse(self):
        url = self.url("staff:agenda_copy", "ouverture", self.opening.pk)
        response = self.client.post(url, self.moment(TUESDAY, "10:00", "12:00"))
        self.assertEqual(response.status_code, 200)
        self.assertIn(self.MESSAGE, plain(self.html(response)))
        self.assertEqual(AvailabilityException.objects.count(), 1)
        self.assertNothingWritten(self.opening, far(0, 10), far(0, 12))

    def test_etirer_sur_des_heures_d_une_autre_duree_refuse(self):
        evening = self.exception(start=far(1, 19), end=far(1, 20), duration=60)  # mardi, touche seulement : permis
        url = self.url("staff:agenda_move", "ouverture", evening.pk)
        response = self.client.post(url, self.moment(TUESDAY, "17:00", "20:00"))
        self.assertEqual(response.status_code, 200)
        self.assertIn(self.MESSAGE, plain(self.html(response)))
        self.assertNothingWritten(evening, far(1, 19), far(1, 20))

    def test_glisser_deposer_jamais_envoye_directement(self):
        url = self.url("staff:agenda_move", "ouverture", self.opening.pk, jour=TUESDAY, debut="10:00", direct="1",
                       fragment="1")
        html = self.html(self.client.get(url))
        self.assertIn(self.MESSAGE, plain(html))
        self.assertNotIn("data-auto-submit", html)
        self.assertIn('id="error-summary"', html)
        self.assertNothingWritten(self.opening, far(0, 10), far(0, 12))

    def test_plusieurs_durees_deja_en_place(self):
        # Mardi : 09:00-18:00 en 30 minutes, puis 18:00-20:00 en 1 heure (qui touche seulement). Des créneaux de
        # 30 minutes posés de 17:00 à 19:00 couvrent les deux durées : changer leur durée ne suffirait pas.
        self.exception(start=far(1, 18), end=far(1, 20), duration=60)
        short = self.exception(start=far(0, 14), end=far(0, 15))  # lundi, durée habituelle (30 minutes)
        url = self.url("staff:agenda_move", "ouverture", short.pk)
        response = self.client.post(url, self.moment(TUESDAY, "17:00", "19:00"))
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "Ce jour-là, les rendez-vous de 09:00 à 18:00 durent 30 minutes et ceux de 18:00 à 20:00 durent 1 heure. "
            "Ces créneaux durent 30 minutes : choisissez d'autres heures, qui ne couvrent qu'une seule de ces durées.",
            plain(self.html(response)),
        )
        self.assertEqual(self.refresh(short).starts_at, far(0, 14))

    def test_meme_duree_qui_touche_acceptee(self):
        # Créneaux de 30 minutes (durée habituelle) posés à la suite des horaires du mardi : même durée, sur le
        # découpage, enregistrés.
        same = self.exception(start=far(0, 14), end=far(0, 15))
        url = self.url("staff:agenda_move", "ouverture", same.pk)
        response = self.client.post(url, self.moment(TUESDAY, "18:00", "19:00"))
        self.assertEqual(response.status_code, 302)
        same = self.refresh(same)
        self.assertEqual((same.starts_at, same.ends_at), (far(1, 18), far(1, 19)))
