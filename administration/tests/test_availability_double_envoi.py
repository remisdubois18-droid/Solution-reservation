"""« Ajouter des créneaux ponctuels » envoyé deux fois (double appui sur une tablette lente, envoi sans script, retour
arrière puis renvoi) : les mêmes créneaux ne sont pas enregistrés une seconde fois.

Vérifié sous le verrou du professeur (core.services.openings.create_openings, skip_existing) : mêmes heures, même sorte
(ponctuels ou prioritaires) et même durée d'un rendez-vous. L'agent lit un message clair, pas une erreur. Les cas
légitimes passent : autres heures, autre sorte, autre durée, dates d'une série pas encore enregistrées. Heure figée,
données fictives.
"""

import datetime as dt
from unittest import mock

from administration.tests.test_availability_helpers import (
    AvailabilityTestCase,
    Kind,
    messages_with_level,
    paris,
    url,
)
from core import timeutils
from core.models import AvailabilityException
from core.services import openings

TUESDAY = dt.date(2026, 12, 8)  # self.teacher : le mardi de 14:00 à 17:00, rendez-vous de 30 minutes
NOW = timeutils.aware(dt.date(2026, 12, 1), dt.time(9, 0))


def opening_data(start="17:00", end="18:00", **extra):
    return {
        "date": TUESDAY.isoformat(), "start_time": start, "end_time": end, "reason": "", "duration_choice": "habituelle",
        "duration": "", **extra,
    }


class DoubleSubmitTests(AvailabilityTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(timeutils, "now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)

    def openings(self):
        return AvailabilityException.objects.filter(teacher=self.teacher, kind=Kind.OPEN).order_by("starts_at", "pk")

    def post(self, data, follow=False):
        """Envoie le formulaire. `follow` : suit la redirection (les messages de cet envoi sont alors lus et ne se
        mêlent pas à ceux de l'envoi suivant)."""
        return self.client.post(url("open_add", self.teacher.pk), data, follow=follow)

    def test_second_envoi_identique_rien_de_plus(self):
        self.assertEqual(self.post(opening_data(), follow=True).redirect_chain[0][1], 302)
        response = self.post(opening_data())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.openings().count(), 1)
        self.assertEqual(self.events("availability_open_added").count(), 1)
        self.assertEqual(
            messages_with_level(response, "info"),
            [
                "Ces créneaux ponctuels sont déjà enregistrés (mardi 8 décembre 2026, de 17:00 à 18:00) : rien n'a été "
                "ajouté une seconde fois."
            ],
        )
        self.assertEqual(messages_with_level(response, "success"), [])

    def test_creneaux_prioritaires(self):
        data = opening_data(priority="on", priority_reason="élèves qui préparent un examen", replacement="aucun")
        self.post(data, follow=True)
        response = self.post(data)
        self.assertEqual(self.openings().count(), 1)
        self.assertIn("Ces créneaux prioritaires sont déjà enregistrés", " ".join(messages_with_level(response, "info")))

    def test_duree_habituelle_ou_meme_duree_ecrite(self):
        self.post(opening_data())
        self.post(opening_data(duration_choice="autre", duration="30"))
        self.assertEqual(self.openings().count(), 1)

    def test_cas_legitimes_enregistres(self):
        # Deux durées différentes sur les mêmes heures restent refusées par le formulaire (autre règle) : une autre
        # durée n'est donc pas un cas à tester ici.
        self.post(opening_data())
        self.post(opening_data(end="18:30"))  # autres heures
        self.post(opening_data(priority="on", priority_reason="élèves qui préparent un examen", replacement="aucun"))
        self.post(opening_data(date="2026-12-15"))  # autre jour
        self.assertEqual(self.openings().count(), 4)

    def test_serie_dont_une_date_est_deja_enregistree(self):
        self.post(opening_data(), follow=True)
        response = self.post(opening_data(repeat="on", until="2026-12-22"))
        self.assertEqual(response.status_code, 302)
        items = list(self.openings())
        self.assertEqual(
            [timeutils.to_local(item.starts_at).date() for item in items],
            [TUESDAY, dt.date(2026, 12, 15), dt.date(2026, 12, 22)],
        )
        # Les deux nouvelles dates forment une série ; la date déjà enregistrée reste à part.
        self.assertIsNone(items[0].series)
        self.assertIsNotNone(items[1].series)
        self.assertEqual(items[1].series, items[2].series)
        self.assertIn(
            "Déjà enregistrés avec les mêmes heures et la même durée, ces créneaux ponctuels n'ont pas été ajoutés "
            "une seconde fois le mardi 8 décembre 2026.",
            messages_with_level(response, "info"),
        )
        self.assertEqual(self.events("availability_open_added").order_by("pk").last().detail["series_count"], 2)
        self.client.get(url("open_add", self.teacher.pk))  # messages de cet envoi lus
        # Toute la série envoyée une seconde fois : rien de plus.
        response = self.post(opening_data(repeat="on", until="2026-12-22"))
        self.assertEqual(self.openings().count(), 3)
        self.assertIn(
            "(mardi 8 décembre 2026, de 17:00 à 18:00, et 2 autres dates)", " ".join(messages_with_level(response, "info"))
        )

    def test_une_seule_date_nouvelle_pas_de_serie(self):
        self.post(opening_data())
        self.post(opening_data(repeat="on", until="2026-12-15"))
        items = list(self.openings())
        self.assertEqual(len(items), 2)
        self.assertIsNone(items[1].series)


class ServiceTests(AvailabilityTestCase):
    """Sans skip_existing (copie depuis l'agenda), rien ne change : la copie est toujours enregistrée."""

    def test_copie_inchangee(self):
        ranges = [(paris(TUESDAY, 17), paris(TUESDAY, 18))]
        openings.create_openings(self.teacher.pk, ranges, now=NOW)
        outcome = openings.create_openings(self.teacher.pk, ranges, now=NOW)
        self.assertEqual((len(outcome.items), outcome.already), (1, []))
        outcome = openings.create_openings(self.teacher.pk, ranges, now=NOW, skip_existing=True)
        self.assertEqual((outcome.items, outcome.already), ([], ranges))
        self.assertEqual(AvailabilityException.objects.filter(teacher=self.teacher).count(), 2)
