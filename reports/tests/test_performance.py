"""Performance : agrégations en base (nombre de requêtes constant) sur quelques centaines de rendez-vous."""

import datetime as dt
import time

from django.db import connection
from django.test.utils import CaptureQueriesContext

from core import timeutils
from core.models import Booking
from reports.tests.helpers import ReportsTestCase, url

SLUGS = ("periode", "professeurs", "instruments", "presence", "annulations", "remplissage")
INSTRUMENTS = ["Violon", "Piano", "Flûte", "Guitare", "Chant"]
STATUSES = ["attended", "attended", "absent", "cancelled", "confirmed"]


def make_many(teachers, days=60, per_day=3):
    """days × per_day × len(teachers) rendez-vous sans chevauchement, du 01/01/2026 (en une seule requête)."""
    start = dt.date(2026, 1, 1)
    bookings = []
    for t_index, teacher in enumerate(teachers):
        for d in range(days):
            day = start + dt.timedelta(days=d)
            for s in range(per_day):
                begin = timeutils.aware(day, dt.time(18 + s, 0))  # soir : jamais en conflit avec le jeu de référence
                n = d * per_day + s + t_index
                bookings.append(
                    Booking(
                        teacher=teacher,
                        starts_at=begin,
                        ends_at=begin + dt.timedelta(minutes=30),
                        status=STATUSES[n % len(STATUSES)],
                        instrument=INSTRUMENTS[n % len(INSTRUMENTS)],
                        class_name=["Cycle 1", "Cycle 2", ""][n % 3],
                        student_last_name="Nom",
                        student_first_name="Prénom",
                        email="eleve@contact.example",
                    )
                )
    Booking.objects.bulk_create(bookings)
    return len(bookings)


class PerformanceTests(ReportsTestCase):
    def count_queries(self, address):
        with CaptureQueriesContext(connection) as context:
            started = time.monotonic()
            response = self.client.get(address)
            elapsed = time.monotonic() - started
        self.assertEqual(response.status_code, 200, address)
        return len(context), elapsed

    def addresses(self):
        period = "du=2026-01-01&au=2026-03-31"
        addresses = [url("home") + "?" + period]
        addresses += [f"{url('report', slug)}?{period}" for slug in SLUGS]
        addresses += [f"{url('report_csv', slug)}?{period}" for slug in SLUGS]
        builder = "mesure=count&periode=custom&du=2026-01-01&au=2026-03-31&tri=dimension&sens=asc"
        addresses += [f"{url('builder')}?dim1={dim}&dim2=teacher&{builder}" for dim in ("day", "instrument", "status")]
        addresses.append(f"{url('builder_csv')}?dim1=week&dim2=instrument&{builder}")
        return addresses

    def test_le_nombre_de_requetes_ne_depend_pas_du_nombre_de_rendez_vous(self):
        for address in self.addresses():
            self.count_queries(address)  # premier passage : crée la ligne des paramètres, remplit les caches
        before = {address: self.count_queries(address)[0] for address in self.addresses()}
        total = make_many([self.alice, self.bruno])
        self.assertGreater(total, 300)
        for address in self.addresses():
            queries, elapsed = self.count_queries(address)
            self.assertEqual(queries, before[address], address)
            self.assertLess(elapsed, 5, address)  # borne très large : seule une boucle sur les lignes la dépasserait

    def test_peu_de_requetes_par_page(self):
        make_many([self.alice, self.bruno, self.admin_teacher()])
        for address in self.addresses():
            self.count_queries(address)
        for address in self.addresses():
            queries, _ = self.count_queries(address)
            # Le rapport « Remplissage » interroge trois fois la base par professeur (service de créneaux). Version
            # 1.2.0 : une requête de plus, le profil de droits de l'agent.
            limit = 21 if "remplissage" in address else 15
            self.assertLessEqual(queries, limit, address)

    def admin_teacher(self):
        from core.tests.factories import make_teacher

        return make_teacher("Camille Dupuis", windows=((3, "09:00", "12:00"),))

    def test_chiffres_exacts_sur_un_grand_jeu(self):
        make_many([self.alice])
        # 60 jours × 3 créneaux = 180 rendez-vous d'Alice en plus des siens ; on recompte à la main.
        expected = Booking.objects.filter(teacher=self.alice).exclude(status="cancelled").filter(
            starts_at__gte=timeutils.aware(dt.date(2026, 1, 1), dt.time(0, 0)),
            starts_at__lt=timeutils.aware(dt.date(2026, 4, 1), dt.time(0, 0)),
        ).count()
        response = self.client.get(url("report", "professeurs") + "?du=2026-01-01&au=2026-03-31")
        table = response.context["result"].tables[0]
        self.assertEqual({row["label"]: row["total"] for row in table.rows}["Alice Martin"], expected)
        self.assertEqual(table.total["total"], expected + 2)  # + les deux rendez-vous de Bruno (mars 2026)

    def test_remplissage_sur_un_an_et_plusieurs_professeurs(self):
        teachers = [self.alice, self.bruno, self.admin_teacher()]
        make_many(teachers, days=90)
        started = time.monotonic()
        response = self.client.get(url("report", "remplissage") + "?du=2026-01-01&au=2026-12-31")
        elapsed = time.monotonic() - started
        self.assertEqual(response.status_code, 200)
        self.assertLess(elapsed, 10)
        detail = response.context["result"].tables[1]
        self.assertGreater(len(detail.rows), 50)
        for row in detail.rows:
            self.assertLessEqual(row["booked"], row["offered"])  # le taux ne dépasse jamais 100 %

    def test_remplissage_sur_un_an_compare_chaque_creneau_a_sa_journee_seulement(self):
        """Constat qualite-code-performance#1 : chaque créneau était comparé à tous les rendez-vous de l'année
        (16 à 18 s de calcul pour 30 professeurs, un processus du serveur bloqué pendant ce temps)."""
        from unittest import mock

        from core.services import availability

        teachers = [self.alice, self.bruno, self.admin_teacher()]
        make_many(teachers, days=365)
        address = url("report", "remplissage") + "?du=2026-01-01&au=2026-12-31"
        self.client.get(url("home"))  # premier passage : crée la ligne des paramètres, remplit les caches
        with (
            mock.patch.object(availability, "_overlaps", wraps=availability._overlaps) as overlaps,
            CaptureQueriesContext(connection) as context,
        ):
            response = self.client.get(address)
        self.assertEqual(response.status_code, 200)
        # Environ 830 créneaux proposés par professeur et par an, et trois rendez-vous par jour : avant, près d'un
        # million de comparaisons (chaque créneau × chaque rendez-vous de l'année) ; désormais quelques milliers.
        self.assertLess(overlaps.call_count, 20_000)
        self.assertLessEqual(len(context), 21)  # 21 : une de plus pour le profil de droits (version 1.2.0)
