"""Agenda sur une tablette de 10 pouces, vérifié dans Chromium (e2e/agenda-tablette.cjs).

Audit du 27 novembre 2026, point 5 : en 1280 × 800, la grille commençait sous le bas de l'écran ; samedi et dimanche
étaient coupés sans le dire ; en 800 × 1280, plus de grille ni de choix Semaine / Liste ; la fenêtre de rappels
cachait « Nouveau rendez-vous », les filtres et Semaine / Liste, et la liste de la cloche s'ouvrait par-dessus.

Version 0.7.0-rc2 : le scénario vérifie aussi le menu « Ajouter ou modifier » (présent pour qui gère l'agenda, ses deux
groupes, clavier, doigt, dans l'écran) et « Plus d'actions » réduit à ses quatre entrées. Relecture de la version
candidate : une quatrième page, l'agenda d'un professeur qui reçoit le jeudi en créneaux de 15 minutes (exemple du
propriétaire), où le nom de l'élève d'un rendez-vous de 15 minutes doit se lire en entier dans sa case et les
créneaux libres faire 44 px au moins ; et deux largeurs de plus (tablette de 10,9 pouces en portrait, 820 × 1180 au
doigt ; fenêtre de 900 × 800 à la souris), où la barre doit tenir sur deux lignes de commandes. Choix du
propriétaire du 1er décembre 2026 : une cinquième page, le même agenda pour un agent qui a choisi la hauteur
« Normale, sans agrandissement », dessiné à l'échelle normale, sans case qui se chevauche ni qui déborde.

Ce test rend les vraies pages de l'agenda (heure figée, données fictives) pour un gestionnaire (tous les professeurs,
semaine chargée, ouvertures et fermetures, quatre rappels à traiter), un professeur limité à son agenda et un lecteur,
avec la liste des rappels que le script relit, puis les fait vérifier par e2e/agenda-tablette.cjs (Chromium piloté par
Playwright, sans serveur) en tablette paysage et portrait au doigt, à l'ordinateur (souris et clavier) et au téléphone.
Il est ignoré si Node, Playwright ou Chromium manquent (les tests Django n'en dépendent pas).
"""

import datetime as dt
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.urls import reverse

from core import timeutils
from core.models import (
    AgendaDisplay,
    AgendaReminder,
    AvailabilityException,
    PersonalSlot,
    StaffUser,
    WeeklyAvailability,
)
from core.tests.factories import make_teacher, make_user
from staff.tests.helpers import FAR_MONDAY, StaffTestCase, far

SCRIPT = Path(settings.BASE_DIR) / "e2e" / "agenda-tablette.cjs"
NOW = far(1, 13, 45)  # mardi de la semaine affichée, 13:45


class AgendaOnTabletInBrowserTests(StaffTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(timeutils, "now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)
        # Semaine chargée en vue « Tous les professeurs » : trois rendez-vous à la même heure le mardi, deux le
        # mercredi (la grille dépasse la largeur d'une tablette en paysage : samedi et dimanche à droite).
        lea = self.booking(self.alice, far(1, 14), student_first_name="Léa", student_last_name="Durand", instrument="Piano")
        tom = self.booking(self.bruno, far(1, 14), student_first_name="Tom", student_last_name="Girard", instrument="Guitare")
        self.booking(self.carla, far(1, 14), student_first_name="Inès", student_last_name="Fabre", instrument="Chant")
        self.booking(self.alice, far(0, 10), student_first_name="Lila", student_last_name="Morel")
        self.booking(self.alice, far(2, 10), student_first_name="Noah", student_last_name="Petit")
        self.booking(self.bruno, far(2, 10), student_first_name="Emma", student_last_name="Laurent")
        self.booking(self.carla, far(3, 16), student_first_name="Jules", student_last_name="Garcia")
        self.booking(self.alice, far(4, 9), student_first_name="Maël", student_last_name="Roussel")
        meeting = PersonalSlot.objects.create(
            teacher=self.alice, starts_at=far(1, 14, 30), ends_at=far(1, 15, 30), title="Réunion pédagogique"
        )
        rehearsal = PersonalSlot.objects.create(
            teacher=self.carla, starts_at=far(1, 14, 40), ends_at=far(1, 15, 40), title="Répétition de l'orchestre"
        )
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=far(2, 15), ends_at=far(2, 16), priority=True, replace_hours=48
        )
        AvailabilityException.objects.create(teacher=self.alice, kind="closed", starts_at=far(1, 9), ends_at=far(1, 12))
        # Quatre rappels à traiter pour le gestionnaire ; l'ordre des alertes (13:00, 13:30, 13:40, 13:45) n'est pas
        # celui des éléments (14:00, 14:00, 14:30, 14:40).
        AgendaReminder.objects.create(user=self.manager, booking=lea, minutes=15)
        AgendaReminder.objects.create(user=self.manager, booking=tom, minutes=60)
        AgendaReminder.objects.create(user=self.manager, personal_slot=meeting, minutes=60)
        AgendaReminder.objects.create(user=self.manager, personal_slot=rehearsal, minutes=60)
        self.limited = make_user(StaffUser.Role.PROFESSOR, teacher=self.bruno, all_teachers=False)
        # Exemple du propriétaire : rendez-vous de 30 minutes en général, mais le jeudi de 09:00 à 12:00 des créneaux
        # de 15 minutes ; un rendez-vous de 15 minutes à 09:00 (le jeudi est à venir à l'heure figée).
        ines = make_teacher("Inès Lambert", color="#7b3f61", windows=())
        WeeklyAvailability.objects.create(
            teacher=ines, weekday=3, start_time=dt.time(9), end_time=dt.time(12), duration=15
        )
        self.booking(ines, far(3, 9), minutes=15, student_first_name="Lila", student_last_name="Morel", instrument="Chant")
        self.short = make_user(StaffUser.Role.PROFESSOR, teacher=ines, all_teachers=False)
        # Le même agenda, pour un agent qui a choisi « Normale, sans agrandissement » : échelle normale.
        self.fixed = make_user(StaffUser.Role.PROFESSOR, teacher=ines, all_teachers=False)
        AgendaDisplay.objects.create(user=self.fixed, scale=AgendaDisplay.Scale.FIXED)

    def render(self, folder):
        week = {"semaine": FAR_MONDAY.isoformat()}
        pages = {
            "1-gestionnaire": (self.manager, {**week, "prof": ""}),
            "2-professeur": (self.limited, week),
            "3-lecteur": (self.reader, {**week, "prof": ""}),
            "4-creneaux-de-15-minutes": (self.short, week),
            "5-creneaux-de-15-minutes-sans-agrandissement": (self.fixed, week),
        }
        csp = ""
        for name, (user, query) in pages.items():
            self.login(user)
            response = self.client.get(reverse("staff:agenda"), query)
            self.assertEqual(response.status_code, 200)
            csp = response["Content-Security-Policy"]
            (folder / f"{name}.html").write_bytes(response.content)
            reminders = self.client.get(reverse("staff:agenda_reminders"), HTTP_X_RESCO_AUTOMATIQUE="1")
            if reminders.json()["reminders"]:
                (folder / f"{name}.rappels.json").write_bytes(reminders.content)
        (folder / "csp.txt").write_text(csp, encoding="utf-8")
        expected = {
            # « edits » : le menu « Ajouter ou modifier » (gestionnaire en vue « Tous les professeurs », professeur sur
            # son agenda ; jamais un lecteur). « creates » : « Nouveau rendez-vous », ouvert au lecteur depuis la
            # version 0.7.0-rc3 (créneau libre d'un agenda qu'il consulte).
            "1-gestionnaire": {
                "creates": True,
                "chooses": True,
                "edits": True,
                "order": ["Tom Girard – Guitare", "Léa Durand – Piano", "Réunion pédagogique", "Répétition de l'orchestre"],
            },
            "2-professeur": {"creates": True, "chooses": False, "edits": True},
            "3-lecteur": {"creates": True, "chooses": True, "edits": False},
            # « short » : le rendez-vous de 15 minutes et les créneaux libres qui le suivent.
            "4-creneaux-de-15-minutes": {
                "creates": True,
                "chooses": False,
                "edits": True,
                "short": {"booking": "09:00 – 09:15", "name": "Lila Morel", "free": ["09:15", "09:30", "09:45"]},
            },
            # « fixed » : les mêmes cases, à l'échelle normale (hauteur « Normale, sans agrandissement »).
            "5-creneaux-de-15-minutes-sans-agrandissement": {
                "creates": True,
                "chooses": False,
                "edits": True,
                "fixed": {"booking": "09:00 – 09:15", "free": ["09:15", "09:30", "09:45"]},
            },
        }
        (folder / "attendu.json").write_text(json.dumps(expected, ensure_ascii=False), encoding="utf-8")

    def test_agenda_utilisable_sur_tablette_au_doigt_et_au_clavier(self):
        node = shutil.which("node")
        if node is None or not SCRIPT.exists():
            self.skipTest("Node ou le scénario e2e/agenda-tablette.cjs est absent")
        probe = subprocess.run(  # noqa: S603 (Node du poste, arguments fixes)
            [node, "-e", "require.resolve('playwright'); require.resolve('axe-core')"],
            cwd=SCRIPT.parent, capture_output=True, timeout=60,
        )
        if probe.returncode != 0:
            self.skipTest("Playwright ou axe-core n'est pas installé")
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self.render(folder)
            result = subprocess.run(  # noqa: S603 (idem)
                [node, str(SCRIPT), str(folder)], cwd=SCRIPT.parent, capture_output=True, text=True, timeout=900
            )
        output = result.stdout + result.stderr
        if result.returncode == 2 and "Executable doesn't exist" in output:
            self.skipTest("Chromium n'est pas installé pour Playwright")
        self.assertEqual(result.returncode, 0, output)
