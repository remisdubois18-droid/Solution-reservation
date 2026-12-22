"""Rapports sur une période anonymisée : les rendez-vous y sont ramenés au 1er du mois, la page le signale."""

from core import timeutils
from core.models import Booking
from reports.queries import ANONYMIZED_NOTE
from reports.tests.helpers import ReportsTestCase, at


class PeriodesAnonymiseesTests(ReportsTestCase):
    def setUp(self):
        super().setUp()
        # Mars anonymisé pour Alice (1er du mois à 0 h) ; avril ne l'est pas.
        Booking.objects.filter(teacher=self.alice, starts_at__lt=at("2026-04-01", "00:00")).update(
            starts_at=at("2026-03-01", "00:00"), ends_at=at("2026-03-01", "00:30"), anonymized_at=timeutils.now()
        )

    def notes(self, **query):
        return self.report("periode", **query).context["result"].notes

    def test_regroupement(self):
        self.assertIn(ANONYMIZED_NOTE, self.notes(par="day"))
        self.assertIn(ANONYMIZED_NOTE, self.notes(par="week"))
        self.assertNotIn(ANONYMIZED_NOTE, self.notes(par="month"))
        self.assertNotIn(ANONYMIZED_NOTE, self.notes(par="day", du="2026-04-01"))

    def test_mois_coupe(self):
        self.assertIn(ANONYMIZED_NOTE, self.notes(par="month", du="2026-03-10"))
        self.assertIn(ANONYMIZED_NOTE, self.notes(par="month", au="2026-03-20"))
        self.assertNotIn(ANONYMIZED_NOTE, self.notes(par="month", au="2026-04-20"))
        self.assertContains(self.get("home", du="2026-03-10", au="2026-04-30"), "rendez-vous anonymisés")
        self.assertNotContains(self.get("home", du="2026-03-01", au="2026-04-30"), "rendez-vous anonymisés")

    def test_professeur_non_concerne(self):
        self.assertNotIn(ANONYMIZED_NOTE, self.notes(par="day", prof=self.bruno.pk))

    def test_reservation_jamais_confirmee(self):
        """Elle n'entre dans aucun chiffre : anonymisée, elle ne fausse rien et la phrase n'est pas affichée."""
        Booking.objects.filter(anonymized_at__isnull=False).update(
            status=Booking.Status.CANCELLED, confirm_by=timeutils.now(), confirmed_at=None
        )
        self.assertNotIn(ANONYMIZED_NOTE, self.notes(par="day"))
        self.assertNotContains(self.get("home", du="2026-03-10", au="2026-04-30"), "rendez-vous anonymisés")

    def test_annules(self):
        """Annulés : comptés par l'accueil et le rapport des annulations seulement."""
        Booking.objects.filter(anonymized_at__isnull=False).update(status=Booking.Status.CANCELLED, confirm_by=None)
        self.assertNotIn(ANONYMIZED_NOTE, self.notes(par="day"))
        self.assertContains(self.get("home", du="2026-03-10", au="2026-04-30"), "rendez-vous anonymisés")
        result = self.report("annulations", du="2026-03-10").context["result"]
        self.assertIn(ANONYMIZED_NOTE, result.notes)

    def test_generateur(self):
        from reports import builder

        config = {**builder.DEFAULT_CONFIG, "period": {"preset": "custom", "from": "2026-03-01", "to": "2026-04-30"}}
        for dimensions, expected in ((["week"], True), (["month"], False), (["teacher"], False)):
            with self.subTest(dimensions=dimensions):
                output = builder.run_config(builder.validate_config({**config, "dimensions": dimensions}), self.admin)
                self.assertEqual(ANONYMIZED_NOTE in output.notes, expected)
