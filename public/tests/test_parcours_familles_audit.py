"""Parcours des familles, audit du 21/12/2026 : DES-08, DES-09, DES-11, ACC-04, ACC-05 (partie publique).

Ces tests échouaient sur la version 1.4.2 auditée. Les cadres de tableau de l'administration (ACC-05, points 3 et 4)
sont vérifiés dans administration/tests (test_admin_droits_roles.py, test_availability_closure.py).
"""

import re

from django.conf import settings
from django.urls import reverse

from core.models import Instrument
from core.tests.factories import make_teacher
from personal.tests.helpers import PersonalTestCase

from .helpers import PublicTestCase, form_url

APP_CSS = (settings.BASE_DIR / "core" / "static" / "resco" / "css" / "app.css").read_text(encoding="utf-8")
PUBLIC_CSS = (settings.BASE_DIR / "public" / "static" / "public" / "public.css").read_text(encoding="utf-8")


def css_rule(css, selector):
    """Corps de la DERNIÈRE règle hors média dont le sélecteur est exactement `selector` (texte entre accolades)."""
    matches = re.findall(r"(?:^|\n)" + re.escape(selector) + r" \{([^}]*)\}", css)
    return matches[-1] if matches else ""


def rem(value):
    return float(value.removesuffix("rem"))


class BookingFormTests(PublicTestCase):
    def setUp(self):
        super().setUp()
        Instrument.objects.get_or_create(name="Violon", defaults={"position": 1})
        Instrument.objects.get_or_create(name="Piano", defaults={"position": 2})

    def form_page(self, teacher=None):
        return self.client.get(form_url("", teacher or self.teacher, self.slot()))

    def test_des08_formulaire_sans_bulles_du_navigateur(self):
        content = self.form_page().content.decode()
        form = re.search(r'<form class="form-content"[^>]*>', content).group(0)
        self.assertIn("novalidate", form)

    def test_des08_champ_vide_traite_par_le_resume_du_site(self):
        response = self.post_booking(student_first_name="", student_last_name="")
        self.assertShows(response, "Le formulaire contient 2 erreurs")

    def test_uti05_lien_vers_le_renvoi_des_liens(self):
        """La page d'accueil mène à « Recevoir de nouveau mes liens » ; dans la version intégrée, dans un nouvel onglet
        (les pages du lien personnel ne s'affichent pas dans le cadre d'un autre site)."""
        make_teacher("Bruno Durand")  # avec un seul professeur, l'accueil renvoie droit à ses disponibilités
        address = reverse("personal:resend_links")
        self.assertContains(self.client.get(reverse("public:home")), f'<a href="{address}">Recevoir de nouveau')
        self.assertContains(
            self.client.get(reverse("embed:home")), f'<a href="{address}" target="_blank" rel="noopener">Recevoir de nouveau'
        )

    def test_des09_plus_d_encart_professeur_choisi_mais_un_lien_pour_changer(self):
        make_teacher("Bruno Durand")
        content = self.form_page().content.decode()
        self.assertNotIn("Professeur choisi", content)
        self.assertNotIn('class="chosen-teacher"', content)
        summary = content.split('class="selected-summary"', 1)[1].split("</div>\n      {% endif %}", 1)[0]
        self.assertIn("Votre créneau", summary)
        self.assertIn('href="/">Changer de professeur</a>', summary)
        # Le récapitulatif court reste juste avant le bouton.
        self.assertLess(content.index('class="booking-recap"'), content.index('<button class="button" type="submit"'))

    def test_des09_un_seul_professeur_pas_de_lien_pour_en_changer(self):
        self.assertNotContains(self.form_page(), "Changer de professeur")

    def test_des09_instrument_de_la_discipline_preselectionne(self):
        content = self.form_page().content.decode()  # discipline « Piano »
        self.assertRegex(content, r'<option value="Piano" selected>Piano</option>')
        other = make_teacher("Claire Petit", discipline="Cordes")
        self.assertIn('<option value="" selected>Choisir un instrument</option>', self.form_page(other).content.decode())

    def test_acc05_recapitulatif_en_liste_de_definitions(self):
        content = self.form_page().content.decode()
        recap = content.split('class="booking-recap"', 1)[1].split("</section>", 1)[0]
        self.assertIn("<dl>", recap)
        self.assertIn("<dt>Avec</dt><dd>Alice Martin</dd>", recap)
        self.assertNotIn("<span>", recap)

    def test_acc05_phrase_de_l_asterisque_lisible(self):
        content = self.form_page().content.decode()
        self.assertIn("Les champs marqués d'un astérisque<span aria-hidden=\"true\"> (*)</span> sont obligatoires", content)
        self.assertNotIn('astérisque (<span aria-hidden="true">*</span>)', content)


class CancelFormTests(PersonalTestCase):
    def test_des08_annulation_sans_bulles_du_navigateur(self):
        client = self.login_as_family()
        content = client.get(reverse("personal:cancel")).content.decode()
        form = re.search(r'<form method="post" action="/rendez-vous/annuler/"[^>]*>', content).group(0)
        self.assertIn("novalidate", form)


class StyleTests(PublicTestCase):
    def test_des08_lien_du_resume_d_erreurs_en_bloc(self):
        self.assertIn("display:block", css_rule(APP_CSS, ".error-summary li a"))

    def test_des11_logo_et_cibles(self):
        sizes = re.findall(r"\.brand-town \{\s*font-size:([0-9.]+rem)", APP_CSS)
        self.assertTrue(sizes)
        for size in sizes:  # toutes les largeurs d'écran
            self.assertGreaterEqual(rem(size), 0.6875)
        for selector in (".footer-links a", ".third-party-section td a,\n.third-party-back a"):
            self.assertIn("min-height:44px", css_rule(APP_CSS, selector), selector)
        self.assertIn("min-height:24px", css_rule(APP_CSS, ".checkbox-row label"))

    def test_acc04_tailles_minimales_du_parcours(self):
        family = PUBLIC_CSS.split("Tailles de lecture du parcours des familles", 1)[1]
        informative = family.split("{", 1)[0] + "{" + family.split("{", 1)[1].split("}", 1)[0]
        for selector in (".step", ".help-list li", ".footer-links", ".slot-button .slot-end", ".day-button .day-count",
                         ".form-note", ".subtle.small"):
            self.assertIn(f":is(.public-page,.personal-page) {selector}", informative, selector)
        self.assertIn("font-size:.875rem", informative)
        helps = family.split("}", 1)[1].split("}", 1)[0]
        for selector in (".field-help", ".field label .optional", ".form-intro"):
            self.assertIn(f":is(.public-page,.personal-page) {selector}", helps, selector)
        self.assertIn("font-size:1rem", helps)
