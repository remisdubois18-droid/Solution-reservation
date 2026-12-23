"""Ce qu'un retour à une version précédente fait perdre est dit avant la confirmation (deploy/rollback.sh)."""

import datetime as dt
import io
import pathlib

from django.conf import settings
from django.core.management import call_command
from django.test import TestCase

from core import timeutils
from core.management.commands import pertes_retour_arriere as pertes
from core.models import FamilyRequest, Profile, SiteSettings
from core.services import school_closure
from core.services.booking import Actor
from core.tests.factories import make_booking, make_teacher, next_weekday

MIGRATIONS = sorted(path.stem for path in (pathlib.Path(settings.BASE_DIR) / "core/migrations").glob("0*.py"))


class PertesRetourArriereTests(TestCase):
    def losses(self, first="0039"):
        out = io.StringIO()
        call_command("pertes_retour_arriere", *(f"core.{name}" for name in MIGRATIONS if name >= first), stdout=out)
        return out.getvalue().splitlines()

    def test_chaque_migration_est_classee(self):
        known = set(pertes.LOSSES) | pertes.NOTHING_LOST
        self.assertEqual({name[:4] for name in MIGRATIONS if name >= "0039"}, known)
        self.assertFalse(set(pertes.LOSSES) & pertes.NOTHING_LOST)

    def test_rien_d_utilise_rien_a_dire(self):
        self.assertEqual(self.losses(), [])

    def test_reglages_utilises(self):
        teacher = make_teacher("Alice")
        site = SiteSettings.load()
        site.booking_min_notice_hours = 48
        site.personal_link_days = 30
        site.accessibility_auditor = "DSI"
        site.save()
        Profile.objects.create(name="Accueil", code="accueil", bookings="read", can_book=False)
        start = timeutils.day_bounds(timeutils.local_today() + dt.timedelta(days=10))[0]
        school_closure.close_school(
            [school_closure.Period(start, start + dt.timedelta(days=1))], actor=Actor.system("x"), cancel_bookings=False
        )
        booking = make_booking(teacher, next_weekday(1), email="nouvelle@example.invalid")
        FamilyRequest.objects.create(booking=booking, kind="access", email="ancienne@example.invalid")
        text = "\n".join(self.losses())
        for expected in (
            "Déclaration d'accessibilité",
            "Accueil",
            "30 jour(s)",
            "(1 en cours ou à venir)",
            "48 heure(s)",
            "1 en attente",
        ):
            self.assertIn(expected, text)
        self.assertNotIn("example.invalid", text)
        self.assertEqual(len([line for line in self.losses() if "en attente" in line]), 1)
        self.assertEqual(len(self.losses(first="0051")), 1)
        # Demande dont l'adresse n'a pas changé : seule une version d'avant la 0039 peut l'effacer.
        FamilyRequest.objects.update(email="nouvelle@example.invalid")
        self.assertEqual(self.losses(first="0051"), [])
        self.assertIn("1 en attente", "\n".join(self.losses()))

    def test_plus_loin_que_la_1_4_2(self):
        self.assertEqual(self.losses(first="0038"), [pertes.OLDER])
