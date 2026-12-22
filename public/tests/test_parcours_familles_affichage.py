"""Chantier 24, parcours des familles : affichage et accessibilité (audit DES-08, DES-09, DES-11, ACC-04, ACC-05).

Chaque test échoue sur la version 1.4.2 et passe après la correction.
"""

import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase
from django.urls import reverse

from core.tests.factories import make_teacher
from personal.tests.helpers import PersonalTestCase
from public.forms import instrument_of_discipline
from public.tests.helpers import PublicTestCase

ROOT = Path(settings.BASE_DIR)
APP_CSS = (ROOT / "core/static/resco/css/app.css").read_text(encoding="utf-8")
PUBLIC_CSS = (ROOT / "public/static/public/public.css").read_text(encoding="utf-8")


def rem(value):
    return float(value.removesuffix("rem"))


def declarations(css, selector):
    """Déclarations de toutes les règles dont la liste de sélecteurs contient exactement `selector`."""
    found = []
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        names = [name.strip() for name in re.sub(r"/\*.*?\*/", "", selectors, flags=re.S).split(",")]
        if selector in names:
            found.append(body)
    return found


def font_sizes(css, selector):
    return [rem(size) for body in declarations(css, selector) for size in re.findall(r"font-size:([\d.]+rem)", body)]


class FormulaireReservationTests(PublicTestCase):
    def form_page(self):
        response = self.client.get(self.booking_url(self.slot()))
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    # --- DES-08 : bulles du navigateur ---------------------------------------------------------------------------

    def test_formulaire_sans_bulles_du_navigateur(self):
        self.assertRegex(self.form_page(), r'<form class="form-content" method="post" action="[^"]+" novalidate>')

    def test_champ_vide_traite_par_le_resume_du_site(self):
        response = self.post_booking(student_first_name="", student_last_name="")
        self.assertShows(response, "Le formulaire contient 2 erreurs")

    # --- DES-09 : professeur et créneau répétés ------------------------------------------------------------------

    def test_professeur_cite_deux_fois_et_lien_changer_de_professeur(self):
        make_teacher("Bruno Petit")
        html = self.form_page()
        self.assertNotIn("Professeur choisi", html)
        self.assertNotIn('class="chosen-teacher"', html)
        self.assertEqual(html.count(self.teacher.display_name), 2)  # « Votre créneau » et le récapitulatif
        self.assertIn(f'<p class="change-teacher"><a class="text-button" href="{reverse("public:home")}">', html)
        self.assertLess(html.index("Votre créneau"), html.index('id="recap-title"'))
        self.assertLess(html.index('id="recap-title"'), html.index('type="submit"', html.index('id="recap-title"')))

    def test_sans_autre_professeur_pas_de_lien(self):
        self.assertNotIn("Changer de professeur", self.form_page())

    def test_instrument_de_la_discipline_preselectionne(self):
        self.use_lists(instruments=("Violon", "Flûte", "Piano"))
        html = self.form_page()
        self.assertRegex(html, r'<option value="Piano" selected>Piano</option>')
        self.assertEqual(instrument_of_discipline("  PIANO "), "Piano")
        self.assertEqual(instrument_of_discipline("Piano et clavecin"), "")
        self.assertEqual(instrument_of_discipline(""), "")

    def test_sans_liste_d_instruments_rien_n_est_prerempli(self):
        self.assertNotRegex(self.form_page(), r'name="instrument"[^>]*value="Piano"')

    # --- ACC-05 (1 et 2) : astérisque et récapitulatif -----------------------------------------------------------

    def test_phrase_de_l_asterisque_lue_correctement(self):
        html = self.form_page()
        self.assertNotIn('astérisque (<span aria-hidden="true">*</span>)', html)
        self.assertIn('Les champs marqués d\'un astérisque<span aria-hidden="true"> (*)</span> sont obligatoires', html)
        self.assertIn('class="form-instructions"', html)

    def test_recapitulatif_en_liste_de_definitions(self):
        html = self.form_page()
        recap = html[html.index('class="booking-recap"'):]
        recap = recap[: recap.index("</section>")]
        self.assertIn('<dl class="recap-list">', recap)
        self.assertIn("<dt>Professeur</dt><dd>Alice Martin</dd>", recap)
        self.assertIn("<dt>Créneau</dt>", recap)
        self.assertNotIn("<span>", recap)


class FormulairesPersonnelsTests(PersonalTestCase):
    def test_annulation_sans_bulles_du_navigateur(self):
        self.login_as_family()
        html = self.client.get(reverse("personal:cancel")).content.decode()
        self.assertRegex(html, r'<form method="post" action="/rendez-vous/annuler/" novalidate>')


class FeuillesDeStyleTests(SimpleTestCase):
    # --- DES-08 : puce du résumé d'erreurs -------------------------------------------------------------------------

    def test_lien_du_resume_aligne_en_haut(self):
        body = "".join(declarations(APP_CSS, ".error-summary li a"))
        self.assertTrue("display:block" in body or "vertical-align:top" in body, body)

    # --- DES-11 : petits textes et petites cibles -----------------------------------------------------------------

    def test_logo_a_11_px_au_moins_a_toutes_les_largeurs(self):
        sizes = font_sizes(APP_CSS, ".brand-town")
        self.assertGreaterEqual(len(sizes), 3)
        self.assertGreaterEqual(min(sizes), 0.6875)

    def test_cibles_de_44_px(self):
        for selector in (".footer-links a", ".third-party-section td a"):
            with self.subTest(selector=selector):
                self.assertIn("min-height:44px", "".join(declarations(APP_CSS, selector)))

    def test_etiquette_de_case_de_24_px(self):
        self.assertIn("min-height:24px", "".join(declarations(APP_CSS, ".checkbox-row > input + label")))

    # --- ACC-04 : tailles de texte du parcours public --------------------------------------------------------------

    def test_textes_informatifs_a_0_875_rem(self):
        for selector in (
            ".public-page .step", ".public-page .help-list li", ".public-page .footer-links .text-button",
            ".public-page .slot-button .slot-end", ".public-page .day-button .day-count", ".public-page .form-note",
            ".public-page .site-footer>div",
        ):
            with self.subTest(selector=selector):
                sizes = font_sizes(PUBLIC_CSS, selector)
                self.assertTrue(sizes, selector)
                self.assertGreaterEqual(sizes[-1], 0.875)

    def test_consignes_et_aides_a_1_rem(self):
        for selector in (".public-page .field-help", ".public-page .form-instructions"):
            with self.subTest(selector=selector):
                self.assertEqual(font_sizes(PUBLIC_CSS, selector)[-1], 1.0)

    def test_bloc_place_en_dernier(self):
        """Le bloc des tailles minimales suit toutes les règles qui le contredisaient (petits écrans compris)."""
        start = PUBLIC_CSS.index("Tailles minimales du parcours public")
        self.assertGreater(start, PUBLIC_CSS.rindex("@media"))


class StructureAdministrationTests(SimpleTestCase):
    """ACC-05 (3 et 4) : noms des cadres qui défilent."""

    def test_page_profils_cadre_au_nom_distinct(self):
        html = (ROOT / "administration/templates/administration/admin_roles.html").read_text(encoding="utf-8")
        frame = re.search(r'<div class="table-scroll"[^>]*>', html).group(0)
        self.assertNotIn('aria-labelledby="profiles-title"', frame)
        self.assertIn('aria-label="', frame)

    def test_apercu_d_une_fermeture_cadre_atteignable(self):
        html = (ROOT / "administration/templates/administration/availability_closure_preview.html").read_text(
            encoding="utf-8"
        )
        frame = re.search(r'<div class="table-scroll"[^>]*>', html).group(0)
        for attribute in ('tabindex="0"', 'role="region"', 'aria-label="'):
            self.assertIn(attribute, frame)
