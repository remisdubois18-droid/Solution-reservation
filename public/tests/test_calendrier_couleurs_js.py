"""Bande des jours : couleurs réellement rendues dans Chromium pour chaque état d'un jour (e2e/calendrier.cjs).

Audit du 27 novembre 2026 : le pointeur posé sur le jour choisi rendait son numéro et son nombre de créneaux blancs sur
un fond presque blanc (1,05:1). Ce test rend les vraies pages (réservation en ligne, version intégrable, « Déplacer
mon rendez-vous » du lien personnel) avec un jour mixte choisi, un jour seulement « Déjà réservé » et des jours sans
créneau, puis les fait mesurer par e2e/calendrier.cjs (Chromium piloté par Playwright, sans serveur) : états normal,
survolé, choisi, choisi et survolé, focus clavier, après un appui au doigt, sans créneau ; ordinateur, téléphone et
tablette. Il est ignoré si Node, Playwright ou Chromium manquent (les tests Django n'en dépendent pas).
"""

import datetime as dt
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import Client
from django.urls import reverse

from core import timeutils
from core.models import AvailabilityException
from core.services import tokens
from core.services.booking import StudentInput, create_booking
from core.tests.factories import make_booking
from public.tests.helpers import PublicTestCase

SCRIPT = Path(settings.BASE_DIR) / "e2e" / "calendrier.cjs"


class CalendarColoursInBrowserTests(PublicTestCase):
    def setUp(self):
        super().setUp()
        monday = timeutils.to_local(self.tuesday).date() - dt.timedelta(days=1)
        patcher = mock.patch.object(timeutils, "now", return_value=timeutils.aware(monday, dt.time(9, 0)))
        patcher.start()
        self.addCleanup(patcher.stop)
        # Mardi 14 h-17 h (horaires du professeur) ; mercredi 10 h-11 h prioritaire, 10 h réservé « Non » (jour
        # mixte) ; jeudi 10 h-10 h 30 prioritaire, réservé « Non » (aucun créneau libre).
        self.wednesday = self.tuesday + dt.timedelta(days=1)
        self.thursday = self.tuesday + dt.timedelta(days=2)
        for start, minutes in ((self.wednesday.replace(hour=10), 60), (self.thursday.replace(hour=10), 30)):
            AvailabilityException.objects.create(
                teacher=self.teacher,
                kind="open",
                starts_at=start,
                ends_at=start + dt.timedelta(minutes=minutes),
                priority=True,
                replace_hours=48,
            )
            create_booking(
                teacher_id=self.teacher.pk,
                starts_at=start,
                student=StudentInput("Martin", "Léa", f"non{minutes}@example.invalid", "Violon"),
                priority_answer="no",
            )

    def pages(self):
        query = {"semaine": self.tuesday.date().isoformat(), "jour": self.wednesday.date().isoformat()}
        public = self.client.get(f"/professeur/{self.teacher.pk}/", query)
        embed = Client().get(f"/integre/professeur/{self.teacher.pk}/", query)
        booking = make_booking(self.teacher, self.tuesday.replace(hour=16), email="famille@example.invalid")
        family = Client()
        family.get(reverse("personal:open", kwargs={"token": tokens.issue_link(booking)}))
        move = family.get(
            reverse("personal:move"), {"jour": self.wednesday.date().isoformat(), "ref": booking.reference}
        )
        for response in (public, embed, move):
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"day-button selected", response.content)
            self.assertIn(b"day-reserved", response.content)
        return {"1-reservation": public, "2-integree": embed, "3-deplacement": move}

    def test_couleurs_rendues_de_chaque_etat_du_jour(self):
        node = shutil.which("node")
        if node is None or not SCRIPT.exists():
            self.skipTest("Node ou le scénario e2e/calendrier.cjs est absent")
        probe = subprocess.run(  # noqa: S603 (Node du poste, arguments fixes)
            [node, "-e", "require.resolve('playwright')"], cwd=SCRIPT.parent, capture_output=True, timeout=60
        )
        if probe.returncode != 0:
            self.skipTest("Playwright n'est pas installé")
        with tempfile.TemporaryDirectory() as folder:
            for name, response in self.pages().items():
                (Path(folder) / f"{name}.html").write_bytes(response.content)
            result = subprocess.run(  # noqa: S603 (idem)
                [node, str(SCRIPT), folder], cwd=SCRIPT.parent, capture_output=True, text=True, timeout=600
            )
        output = result.stdout + result.stderr
        if result.returncode == 2 and "Executable doesn't exist" in output:
            self.skipTest("Chromium n'est pas installé pour Playwright")
        self.assertEqual(result.returncode, 0, output)
