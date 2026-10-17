"""Secret client de la connexion Microsoft : avertissements exacts (relecture C×D).

- resco.W104 : l'indication « la connexion reste fermée » n'accompagne que les problèmes qui ferment VRAIMENT la
  fonction (oidc.config_problems) ; un secret bientôt expiré ou une valeur inconnue de RESCO_OIDC_TRUST_MFA sont de
  simples avertissements (la connexion fonctionne : l'exploitant ne doit pas croire à une panne).
- Jours restants : oidc_check et le contrôle Django (accounts.oidc.secret_days_left) et /sante
  (core.views._oidc_secret_days_left) comptaient différemment (un jour d'écart presque toute la journée, « a expiré »
  annoncé à tort le jour de l'échéance). Les deux comptent désormais des jours calendaires au fuseau du site.
"""

import datetime as dt
from unittest import mock
from zoneinfo import ZoneInfo

from django.core import checks
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from accounts import oidc
from accounts.apps import check_oidc_configuration
from accounts.tests.test_oidc_protocol import valid
from core.views import _oidc_secret_days_left

PARIS = ZoneInfo("Europe/Paris")
CLOSED = "reste fermée"


def frozen_at(moment):
    """Fige l'heure vue par accounts.oidc (_now) et par Django (timezone.now, donc localdate) à `moment`."""
    stack = mock.patch.object(oidc, "_now", return_value=moment.timestamp())
    django_now = mock.patch("django.utils.timezone.now", return_value=moment.astimezone(dt.UTC))
    return stack, django_now


class W104HintTests(SimpleTestCase):
    def only_warning(self, **overrides):
        with valid(**overrides):
            found = check_oidc_configuration()
        self.assertEqual(len(found), 1)
        self.assertIsInstance(found[0], checks.Warning)
        self.assertEqual(found[0].id, "resco.W104")
        return found[0]

    def test_secret_bientot_expire_ne_dit_pas_que_la_connexion_est_fermee(self):
        soon = (dt.date.today() + dt.timedelta(days=10)).isoformat()
        with valid(RESCO_OIDC_SECRET_EXPIRES=soon):
            self.assertEqual(oidc.config_problems(), [])  # la fonction est ouverte
        warning = self.only_warning(RESCO_OIDC_SECRET_EXPIRES=soon)
        self.assertIn("expire dans", warning.msg)
        self.assertNotIn(CLOSED, warning.hint)
        self.assertIn("Avertissement seulement", warning.hint)

    def test_valeur_inconnue_de_la_dispense_ne_dit_pas_que_la_connexion_est_fermee(self):
        warning = self.only_warning(RESCO_OIDC_TRUST_MFA="oui")
        self.assertIn("RESCO_OIDC_TRUST_MFA", warning.msg)
        self.assertNotIn(CLOSED, warning.hint)

    def test_secret_expire_avertissement_sans_dire_ouverte_ni_fermee(self):
        past = (dt.date.today() - dt.timedelta(days=3)).isoformat()
        warning = self.only_warning(RESCO_OIDC_SECRET_EXPIRES=past)
        self.assertIn("a expiré", warning.msg)
        self.assertNotIn(CLOSED, warning.hint)
        self.assertNotIn("ouverte", warning.hint)

    def test_configuration_fautive_dit_que_la_connexion_est_fermee(self):
        warning = self.only_warning(RESCO_OIDC_CLIENT_SECRET="")
        self.assertIn(CLOSED, warning.hint)


class SecretDaysTests(TestCase):
    def days_at(self, moment, expires):
        oidc_now, django_now = frozen_at(moment)
        with oidc_now, django_now, valid(RESCO_OIDC_SECRET_EXPIRES=expires):
            return oidc.secret_days_left(), _oidc_secret_days_left(expires), oidc.secret_warning()

    def test_le_soir_meme_nombre_partout(self):
        evening = dt.datetime(2026, 10, 16, 22, 47, tzinfo=PARIS)
        cases = {"2026-10-15": -1, "2026-10-16": 0, "2026-10-17": 1, "2026-11-15": 30, "2026-11-16": 31}
        for expires, expected in cases.items():
            with self.subTest(expires=expires):
                days, health, _warning = self.days_at(evening, expires)
                self.assertEqual((days, health), (expected, expected))

    def test_au_milieu_de_la_nuit_et_le_matin(self):
        for moment in (
            dt.datetime(2026, 10, 16, 0, 30, tzinfo=PARIS),
            dt.datetime(2026, 10, 16, 9, 0, tzinfo=PARIS),
        ):
            with self.subTest(moment=moment):
                self.assertEqual(self.days_at(moment, "2026-10-17")[:2], (1, 1))
                self.assertEqual(self.days_at(moment, "2026-10-16")[:2], (0, 0))

    def test_autour_du_changement_d_heure(self):
        # Passage à l'heure d'hiver la nuit du 24 au 25 octobre 2026 (journée de 25 heures).
        for moment in (
            dt.datetime(2026, 10, 24, 23, 30, tzinfo=PARIS),
            dt.datetime(2026, 10, 25, 0, 30, tzinfo=PARIS),
            dt.datetime(2026, 10, 25, 23, 30, tzinfo=PARIS),
        ):
            with self.subTest(moment=moment):
                expected = (dt.date(2026, 10, 27) - moment.date()).days
                self.assertEqual(self.days_at(moment, "2026-10-27")[:2], (expected, expected))

    def test_le_jour_de_l_echeance_le_secret_n_a_pas_encore_expire(self):
        days, _health, warning = self.days_at(dt.datetime(2026, 10, 16, 9, 0, tzinfo=PARIS), "2026-10-16")
        self.assertEqual(days, 0)
        self.assertIn("expire aujourd'hui", warning)
        self.assertNotIn("a expiré", warning)

    def test_seuil_de_l_avertissement(self):
        evening = dt.datetime(2026, 10, 16, 22, 47, tzinfo=PARIS)
        self.assertIn("expire dans 30 jour(s)", self.days_at(evening, "2026-11-15")[2])
        self.assertEqual(self.days_at(evening, "2026-11-16")[2], "")
        self.assertIn("a expiré", self.days_at(evening, "2026-10-15")[2])

    def test_sante_donne_le_meme_nombre_que_oidc_check(self):
        evening = dt.datetime(2026, 10, 16, 22, 47, tzinfo=PARIS)
        oidc_now, django_now = frozen_at(evening)
        with oidc_now, django_now, valid(RESCO_OIDC_SECRET_EXPIRES="2026-10-17"):
            data = self.client.get(reverse("health")).json()
            self.assertEqual(data["checks"]["oidc_secret_days_left"], oidc.secret_days_left())
        self.assertEqual(data["checks"]["oidc_secret_days_left"], 1)

    def test_memes_formats_acceptes(self):
        for text in ("2026-1-5", "20261016", "16/10/2026", "2026-02-30"):
            with self.subTest(text=text), valid(RESCO_OIDC_SECRET_EXPIRES=text):
                self.assertEqual(oidc.secret_days_left() is None, _oidc_secret_days_left(text) is None)
