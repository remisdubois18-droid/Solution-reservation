"""Compte préparé sur le serveur : période « mot de passe seul » de 24 heures, fermée à la première connexion
complète, signalée au journal et sur /sante (constat d'audit AUT-10 : 7 jours pour createadmin, 3 jours pour
resetmfa --mot-de-passe-suffit auparavant, sans signalement)."""

import datetime as dt
import importlib
import json
from io import StringIO
from unittest import mock

from django.apps import apps
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from accounts.authentication import open_password_enrollment
from accounts.tests.helpers import AccountsTestCase, make_agent
from core.models import StaffUser

DAY = dt.timedelta(hours=24)
SLACK = dt.timedelta(minutes=1)


class PasswordOnlyPeriodTests(AccountsTestCase):
    def health(self):
        return json.loads(self.client.get(reverse("health")).content)

    def test_createadmin_24_heures(self):
        with mock.patch.dict("os.environ", {"RESCO_ADMIN_PASSWORD": "Orgue-Violon-Harpe-2026"}):
            out = StringIO()
            call_command("createadmin", "--email", "premier@example.fr", "--nom", "Camille Durand", stdout=out)
        admin = StaffUser.objects.get(email="premier@example.fr")
        self.assertLessEqual(admin.password_enrollment_until, timezone.now() + DAY + SLACK)
        self.assertGreater(admin.password_enrollment_until, timezone.now() + DAY - SLACK)
        self.assertIn("dans les 24 heures", out.getvalue())
        event = self.events("password_enrollment_opened").get(user=admin)
        self.assertEqual(event.detail["source"], "createadmin")
        self.assertEqual(event.detail["hours"], 24)

    def test_resetmfa_mot_de_passe_suffit_24_heures(self):
        user = make_agent()
        call_command("resetmfa", "--email", user.email, "--mot-de-passe-suffit", stdout=StringIO())
        user.refresh_from_db()
        self.assertLessEqual(user.password_enrollment_until, timezone.now() + DAY + SLACK)
        self.assertEqual(self.events("password_enrollment_opened").get(user=user).detail["source"], "resetmfa")

    def test_sante_compte_les_periodes_ouvertes(self):
        self.assertEqual(self.health()["checks"]["password_only_enrollment_open"], 0)
        user = make_agent(with_mfa=False)
        open_password_enrollment(user, 24)
        data = self.health()
        self.assertEqual(data["checks"]["password_only_enrollment_open"], 1)
        self.assertEqual(data["status"], "ok")  # information seulement
        StaffUser.objects.filter(pk=user.pk).update(password_enrollment_until=timezone.now() - SLACK)
        self.assertEqual(self.health()["checks"]["password_only_enrollment_open"], 0)

    def test_fermee_a_la_premiere_connexion_complete(self):
        open_password_enrollment(self.user, 24)  # compte qui a déjà un téléphone (défense en profondeur)
        self.full_login()
        self.user.refresh_from_db()
        self.assertIsNone(self.user.password_enrollment_until)

    def test_migration_ramene_les_periodes_ouvertes_a_24_heures(self):
        migration = importlib.import_module("core.migrations.0039_periode_mot_de_passe_seul_24_heures")
        long_one = make_agent(with_mfa=False)
        short_one = make_agent(with_mfa=False)
        soon = timezone.now() + dt.timedelta(hours=2)
        StaffUser.objects.filter(pk=long_one.pk).update(password_enrollment_until=timezone.now() + dt.timedelta(days=6))
        StaffUser.objects.filter(pk=short_one.pk).update(password_enrollment_until=soon)
        migration.shorten_open_periods(apps, None)
        long_one.refresh_from_db()
        short_one.refresh_from_db()
        self.assertLessEqual(long_one.password_enrollment_until, timezone.now() + DAY + SLACK)
        self.assertEqual(short_one.password_enrollment_until, soon)
