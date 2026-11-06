"""La classe n'est plus affichée dans l'espace agents : agenda (cases, vue Liste, fenêtre de détail), liste des
réservations, recherche. Un ancien rendez-vous garde sa classe en base ; seul son historique la montre encore."""

from core.models import Booking
from staff.display import make_row
from staff.tests.helpers import FAR_MONDAY, StaffTestCase, far


class ClasseRetireeTests(StaffTestCase):
    def setUp(self):
        super().setUp()
        self.b = self.booking(
            starts_at=far(1, 14), instrument="Violon", class_name="Cycle 1", student_first_name="Léa",
            student_last_name="Martin",
        )

    def pages(self, user):
        self.login(user)
        yield "agenda", self.client.get(self.url("staff:agenda", semaine=FAR_MONDAY.isoformat(), prof=""))
        yield "agenda liste", self.client.get(
            self.url("staff:agenda", semaine=FAR_MONDAY.isoformat(), prof="", vue="liste")
        )
        yield "réservations", self.client.get(self.url("staff:bookings", du="2035-03-01", au="2035-03-31"))
        yield "recherche", self.client.get(self.url("staff:bookings", q="Martin", du="2035-03-01", au="2035-03-31"))
        yield "détail", self.client.get(self.url("staff:booking_detail", self.b.pk))
        yield "fenêtre", self.client.get(self.url("staff:booking_detail", self.b.pk, fragment="1"))

    def test_aucune_page_ne_montre_la_classe(self):
        for user in (self.admin, self.manager, self.reader, self.prof_alice, self.prof_bruno):
            for name, response in self.pages(user):
                with self.subTest(role=user.role, page=name):
                    self.assertEqual(response.status_code, 200)
                    html = response.content.decode()
                    self.assertNotIn("Cycle 1", html)
                    self.assertNotIn("Classe", html)
                    self.assertNotIn("classe</th>", html)

    def test_les_cases_de_l_agenda_gardent_l_instrument(self):
        self.login(self.admin)
        response = self.client.get(self.url("staff:agenda", semaine=FAR_MONDAY.isoformat(), prof=""))
        self.assertContains(response, "Léa Martin · Violon · Alice Martin")  # nom lu et info-bulle de la case
        self.assertContains(response, "<span>Violon</span>", html=True)

    def test_la_ligne_d_affichage_ne_transporte_plus_la_classe(self):
        from core.permissions import PermissionSnapshot

        booking = Booking.objects.select_related("teacher").get(pk=self.b.pk)
        row = make_row(booking, PermissionSnapshot(self.admin), now=None)
        self.assertFalse(hasattr(row, "class_name"))
        self.assertNotIn("Cycle 1", row.summary)
