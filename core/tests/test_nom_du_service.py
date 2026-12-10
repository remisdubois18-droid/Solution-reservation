"""Le mot « accompagnement » disparaît (version 0.7.0-rc3, demande du conservatoire).

- Nom du service par défaut : « Réservation de créneaux » ; migration 0030, aller et retour, qui ne touche pas un nom
  choisi par l'administrateur.
- Page d'accueil : titre « Réserver un créneau », sans le nom du service au-dessus.
- Pages des familles et e-mails : « votre rendez-vous », sans « accompagnement ».
"""

import io
import re

from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.template.loader import render_to_string
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from core.models import SiteSettings
from core.services import mail
from core.tests.factories import make_booking, make_teacher, next_weekday

BEFORE_0030 = [("core", "0029_instruments_violoncelle_et_autre")]
FAMILY_EMAILS = (
    "family_cancelled",
    "family_confirmation",
    "family_reminder",
    "family_erasure",
    "family_confirm_request",
    "family_replaced",
    "family_moved",
    "family_email_changed",
)


class ServiceNameMigrationTests(TransactionTestCase):
    def setUp(self):
        self.executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate, None)
        self.migrate(BEFORE_0030)

    def migrate(self, targets):
        self.executor.loader.build_graph()
        self.executor.migrate(targets or self.executor.loader.graph.leaf_nodes())
        self.executor.loader.build_graph()

    def service_name(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT service_name FROM core_sitesettings WHERE id = 1")
            return cursor.fetchone()[0]

    def save_name(self, name):
        # Modèle des Paramètres tel qu'il était avant la 0030 : le modèle actuel a des colonnes ajoutées depuis.
        settings_then = self.executor.loader.project_state(BEFORE_0030).apps.get_model("core", "SiteSettings")
        settings_then.objects.get_or_create(pk=1)
        settings_then.objects.filter(pk=1).update(service_name=name)

    def test_l_ancien_nom_par_defaut_est_remplace_puis_remis(self):
        self.save_name("Accompagnement musical")
        self.migrate(None)
        self.assertEqual(self.service_name(), "Réservation de créneaux")
        self.migrate(BEFORE_0030)
        self.assertEqual(self.service_name(), "Accompagnement musical")

    def test_un_nom_choisi_par_l_administrateur_reste(self):
        for name in ("Rendez-vous des familles", "accompagnement musical", "Accompagnement musical "):
            with self.subTest(name=name):
                self.migrate(BEFORE_0030)
                self.save_name(name)
                self.migrate(None)
                self.assertEqual(self.service_name(), name)
                self.migrate(BEFORE_0030)
                self.assertEqual(self.service_name(), name)


class WithoutAccompagnementTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher("Alice Martin", windows=((1, "14:00", "17:00"),))
        # Deux professeurs : avec un seul, l'accueil mène directement à ses disponibilités.
        make_teacher("Bruno Durand", discipline="Piano")
        self.booking = make_booking(self.teacher, next_weekday(1))

    def assertNoAccompagnement(self, text, where):
        self.assertIsNone(re.search(r"(?i)accompagnement", text), where)

    def test_nom_du_service_par_defaut(self):
        SiteSettings.objects.all().delete()
        self.assertEqual(SiteSettings.load().service_name, "Réservation de créneaux")
        self.assertEqual(SiteSettings._meta.get_field("service_name").default, "Réservation de créneaux")

    def test_page_d_accueil(self):
        html = self.client.get(reverse("public:home")).content.decode()
        self.assertIn("<h1>Réserver un créneau</h1>", html)
        heading = html.split('<div class="page-heading">', 1)[1].split("</div>\n  </div>", 1)[0]
        self.assertNotIn("eyebrow", heading)
        self.assertNotIn(SiteSettings.load().service_name, heading)
        self.assertNoAccompagnement(html, "accueil")

    def test_professeur_sans_discipline(self):
        """Sans discipline renseignée, rien n'est écrit sous le nom (plus de texte par défaut)."""
        self.teacher.discipline = ""
        self.teacher.save(update_fields=["discipline"])
        html = self.client.get(reverse("public:home")).content.decode()
        alice = html.split("<strong>Alice Martin</strong>", 1)[1].split("</a>", 1)[0]
        self.assertNotIn('class="teacher-discipline"', alice)
        self.assertEqual(html.count('class="teacher-discipline"'), 1)  # celle de Bruno
        self.teacher.discipline = "Violon"
        self.teacher.save(update_fields=["discipline"])
        self.assertIn(
            '<span class="teacher-discipline">Violon</span>', self.client.get(reverse("public:home")).content.decode()
        )

    def test_pages_publiques(self):
        for name, kwargs in (
            ("public:home", {}),
            ("public:availability", {"teacher_id": self.teacher.pk}),
            ("privacy", {}),
            ("accessibility", {}),
            ("about", {}),
        ):
            with self.subTest(page=name):
                self.assertNoAccompagnement(self.client.get(reverse(name, kwargs=kwargs)).content.decode(), name)

    def test_e_mails_aux_familles(self):
        for kind in FAMILY_EMAILS:
            with self.subTest(kind=kind):
                context = mail.booking_context(self.booking)
                context.update(priority_someone="un élève prioritaire", masked_email="f***@ex***.invalid", bookings=[])
                body = render_to_string(f"emails/{kind}.txt", context)
                self.assertNoAccompagnement(body, kind)

    def test_donnees_de_demonstration(self):
        call_command("seed_demo", stdout=io.StringIO())
        from core.models import Teacher

        for discipline in Teacher.objects.values_list("discipline", flat=True):
            self.assertNoAccompagnement(discipline, discipline)
