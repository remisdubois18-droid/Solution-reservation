"""Politique de sécurité du contenu sans « style-src-attr 'unsafe-inline' » (chantier F, limite n° 13 de mesures.md).

Aucun gabarit n'écrit d'attribut « style » ; les valeurs calculées passent par des classes :
- couleurs des professeurs : feuille /couleurs-professeurs.css (core/teacher_colors.py) ;
- position des rendez-vous de l'agenda : staff/static/staff/agenda-grille.css (staff.agenda.grid_stylesheet) ;
- largeur des barres des rapports : classes « bar-wN » de reports/static/reports/reports.css.
"""

import datetime as dt
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from core import teacher_colors
from core.middleware import SecurityHeadersMiddleware
from core.models import Teacher
from core.tests.factories import make_teacher
from reports.tables import Cell
from staff import agenda
from staff.tests.helpers import FAR_MONDAY, StaffTestCase, far
from staff.tests.test_week import stub

ROOT = Path(settings.BASE_DIR)
# Dossiers du code de l'application (la maquette de docs/ et les modules de e2e/ ne sont pas servis).
APP_DIRS = ("accounts", "administration", "core", "notifications", "personal", "public", "reports", "staff")
STYLE_ATTRIBUTE = re.compile(r"\sstyle\s*=", re.I)


def app_files(pattern):
    for name in APP_DIRS:
        yield from (ROOT / name).rglob(pattern)


class GabaritsSansAttributStyleTests(SimpleTestCase):
    def test_aucun_gabarit_ne_contient_d_attribut_style(self):
        templates = list(app_files("*.html")) + list(app_files("*.txt"))
        self.assertGreater(len(templates), 50)
        for path in templates:
            with self.subTest(gabarit=str(path.relative_to(ROOT))):
                self.assertNotRegex(path.read_text(encoding="utf-8"), STYLE_ATTRIBUTE)

    def test_aucun_script_n_ecrit_d_attribut_style(self):
        # element.style.x = … (CSSOM) reste permis par la CSP ; setAttribute("style"), cssText et innerHTML avec un
        # attribut style seraient refusés par le navigateur.
        forbidden = re.compile(r"""setAttribute\(\s*['"]style|cssText|style\s*=\s*['"]""", re.I)
        scripts = [path for path in app_files("*.js") if path.name != "embed-host.js"]  # embed-host : site hôte
        self.assertGreater(len(scripts), 3)
        for path in scripts:
            with self.subTest(script=str(path.relative_to(ROOT))):
                self.assertNotRegex(path.read_text(encoding="utf-8"), forbidden)


class EnTeteCspTests(TestCase):
    def assert_strict(self, policy):
        self.assertNotIn("unsafe-inline", policy)
        self.assertNotIn("style-src-attr", policy)
        self.assertIn("style-src 'self';", policy)

    def test_politique_de_base(self):
        self.assert_strict(SecurityHeadersMiddleware.BASE_POLICY + ";")

    def test_pages_publiques_integrees_et_agents(self):
        teacher = make_teacher("Alice Martin")
        make_teacher("Bruno Durand")  # deux professeurs : l'accueil ne redirige pas vers le seul professeur
        for address in ("/", f"/professeur/{teacher.pk}/", "/integre/", reverse("accounts:login"), "/a-propos"):
            with self.subTest(adresse=address):
                response = self.client.get(address)
                self.assertEqual(response.status_code, 200)
                self.assert_strict(response["Content-Security-Policy"])
                self.assertNotRegex(response.content.decode(), STYLE_ATTRIBUTE)


class FeuilleDesCouleursTests(TestCase):
    def test_une_regle_par_professeur_et_couleur_revérifiee(self):
        good = make_teacher("Alice", color="#2c6e49")
        bad = make_teacher("Bruno")
        Teacher.objects.filter(pk=bad.pk).update(color="r;}a{b:")
        response = self.client.get(reverse("teacher_colors"))
        self.assertEqual(response["Content-Type"], "text/css; charset=utf-8")
        css = response.content.decode()
        self.assertIn(f".teacher-color-{good.pk}{{--teacher-color:#2c6e49;--teacher-ink:#ffffff}}", css)
        self.assertIn(f".teacher-color-{bad.pk}{{--teacher-color:#76546e;", css)
        self.assertNotIn("r;}a{b:", css)

    def test_cache_selon_la_version(self):
        make_teacher("Alice", color="#2c6e49")
        version = teacher_colors.version()
        cached = self.client.get(reverse("teacher_colors"), {"v": version})
        self.assertIn("immutable", cached["Cache-Control"])
        for query in ({}, {"v": "ancienne"}):
            self.assertEqual(self.client.get(reverse("teacher_colors"), query)["Cache-Control"], "no-cache")

    def test_head_et_revalidation_par_etag(self):
        make_teacher("Alice", color="#2c6e49")
        self.assertEqual(self.client.head(reverse("teacher_colors")).status_code, 200)
        etag = self.client.get(reverse("teacher_colors"))["ETag"]
        self.assertEqual(etag, f'"{teacher_colors.version()}"')
        self.assertEqual(self.client.get(reverse("teacher_colors"), headers={"If-None-Match": etag}).status_code, 304)

    def test_la_version_change_avec_une_couleur(self):
        teacher = make_teacher("Alice", color="#2c6e49")
        before = teacher_colors.version()
        Teacher.objects.filter(pk=teacher.pk).update(color="#123456")
        self.assertNotEqual(before, teacher_colors.version())

    def test_lien_dans_les_pages_qui_montrent_les_couleurs(self):
        make_teacher("Alice", color="#2c6e49")
        make_teacher("Bruno")
        link = f'<link rel="stylesheet" href="/couleurs-professeurs.css?v={teacher_colors.version()}">'
        for address in ("/", "/integre/"):
            self.assertContains(self.client.get(address), link)

    def test_classe(self):
        self.assertEqual(teacher_colors.class_name(12), "teacher-color-12")
        self.assertEqual(teacher_colors.class_name(None), "")
        self.assertEqual(teacher_colors.class_name("12 x"), "")


class GrilleAgendaTests(SimpleTestCase):
    path = ROOT / "staff" / "static" / agenda.GRID_STYLESHEET

    def classes_in_file(self):
        return set(re.findall(r"^\.(ag-[a-z0-9-]+)\{", self.path.read_text(encoding="utf-8"), re.M))

    def test_le_fichier_livre_est_a_jour(self):
        self.assertEqual(
            self.path.read_text(encoding="utf-8"),
            agenda.grid_stylesheet(),
            "Régénérez staff/static/staff/agenda-grille.css (commande en tête du fichier).",
        )

    def test_toutes_les_classes_produites_existent(self):
        known = self.classes_in_file()
        tuesday = FAR_MONDAY + dt.timedelta(days=1)
        rows = [stub(tuesday, 0, 1, minutes=24 * 60 - 1)] + [stub(tuesday, 14, 7, minutes=53) for _ in range(5)]
        grid = agenda.build_week(rows, FAR_MONDAY, FAR_MONDAY)
        used = set(grid.scroll_classes.split()) | set(grid.body_classes.split())
        used |= {name for _label, classes in grid.hour_marks for name in classes.split()}
        used |= {name for event in grid.events for name in event.css_class.split()}
        self.assertTrue(used)
        self.assertEqual(used - known, set())

    def test_memes_positions_que_les_declarations_de_reference(self):
        tuesday = FAR_MONDAY + dt.timedelta(days=1)
        grid = agenda.build_week([stub(tuesday, 14, 0), stub(tuesday, 14, 15, minutes=45)], FAR_MONDAY, FAR_MONDAY)
        first, second = grid.days[1].events
        # Grille de 8 h à 19 h : 14 h = 6 heures après le haut ; 30 et 45 minutes ; deux couloirs.
        self.assertEqual(first.css_class, "ag-h6 ag-m0 ag-dh0 ag-dm30 ag-lane0 ag-lanes2")
        self.assertEqual(second.css_class, "ag-h6 ag-m15 ag-dh0 ag-dm45 ag-lane1 ag-lanes2")
        self.assertIn("top:864px", first.style)
        self.assertEqual(grid.body_classes, "ag-dh11")
        self.assertEqual(grid.scroll_classes.split()[1], "ag-d2-w2")
        self.assertEqual(grid.hour_marks[0], ("08:00", "ag-h0"))

    def test_au_dela_du_nombre_maximal_de_couloirs(self):
        self.assertEqual(
            agenda.event_classes(600, 630, agenda.LANES_MAX + 3, agenda.LANES_MAX + 5, 480),
            f"ag-h2 ag-m0 ag-dh0 ag-dm30 ag-lane{agenda.LANES_MAX - 1} ag-lanes{agenda.LANES_MAX}",
        )


class AgendaPageTests(StaffTestCase):
    def test_page_sans_attribut_style_avec_ses_feuilles(self):
        self.booking(self.alice, far(1, 14))
        self.login(self.admin)
        response = self.client.get(self.url("staff:agenda", semaine=FAR_MONDAY.isoformat()))
        html = response.content.decode()
        self.assertNotRegex(html, STYLE_ATTRIBUTE)
        self.assertIn('href="/static/staff/agenda-grille.css"', html)
        self.assertIn("/couleurs-professeurs.css?v=", html)
        self.assertIn(f"teacher-color-{self.alice.pk}", html)
        self.assertRegex(html, r'class="agenda-event ag-h6 ag-m0 ag-dh0 ag-dm30 ag-lane0 ag-lanes1 ')


class BarresDesRapportsTests(SimpleTestCase):
    def test_classe_de_largeur_arrondie_et_bornee(self):
        self.assertEqual(Cell("x", bar_width="42.4").bar_class, "bar-w42")
        self.assertEqual(Cell("x", bar_width="99.6").bar_class, "bar-w100")
        self.assertEqual(Cell("x", bar_width="0.0").bar_class, "bar-w0")
        self.assertEqual(Cell("x").bar_class, "")

    def test_toutes_les_classes_existent(self):
        css = (ROOT / "reports" / "static" / "reports" / "reports.css").read_text(encoding="utf-8")
        for n in range(101):
            self.assertIn(f".bar-w{n} {{ width:{n}%; }}", css)
