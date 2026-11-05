"""Agenda et impression (audit ux-agents#5 et complement-parcours#6).

- ux-agents#5 : la grille de la semaine s'ouvrait toujours sur 08:00 dans un cadre à défilement ; les rendez-vous de
  l'après-midi restaient cachés. staff/agenda.js ouvre maintenant la grille sur le premier rendez-vous et signale
  ceux qui restent plus bas (vérifié dans Chromium ; ici, ce que la page doit fournir au script).
- complement-parcours#6 : aucune règle d'impression : bandeau, menus et filtres imprimés, colonne « Gérer » et
  adresses e-mail coupées, coordonnées des familles sur papier sans le signaler, aucune case pour la présence.
"""

import pathlib

from django.contrib.staticfiles import finders

from staff.tests.helpers import FAMILY_EMAIL, StaffTestCase, far


def static_text(path):
    return pathlib.Path(finders.find(path)).read_text(encoding="utf-8")


def print_rules():
    css = static_text("resco/css/app.css")
    return css[css.index("@media print {", css.index("/* --- Impression ---")) :]


class AgendaScrollTests(StaffTestCase):
    def test_la_page_charge_le_script_et_fournit_la_grille(self):
        self.booking(self.alice, far(1, 16))
        self.login(self.admin)
        page = self.html(self.client.get(self.url("staff:agenda", semaine="2035-03-05")))
        self.assertIn("staff/agenda.js", page)
        self.assertIn('class="agenda-scroll', page)
        self.assertIn('class="agenda-event', page)

    def test_le_script_ouvre_sur_le_premier_rendez_vous_et_signale_les_suivants(self):
        script = static_text("staff/agenda.js")
        self.assertIn("box.scrollTop = Math.max(0, first", script)
        self.assertIn("rendez-vous plus bas dans la grille", script)
        # Aucun style en ligne (CSP) : les positions passent par la propriété scrollTop, jamais par un attribut.
        self.assertNotIn("setAttribute('style'", script)


class PrintTests(StaffTestCase):
    def test_regles_d_impression(self):
        rules = print_rules()
        for selector in (".site-header", ".side-nav", ".skip-link", ".env-banner", ".filter-bar", ".agenda-toolbar"):
            with self.subTest(selector=selector):
                self.assertIn(selector, rules)
        self.assertIn(".table-actions", rules)  # colonne « Gérer » qui était coupée
        self.assertIn(".contact-cell", rules)  # coordonnées des familles : jamais sur papier
        self.assertIn("overflow:visible", rules)  # tableau entier, sans zone de défilement
        self.assertIn("word-break:normal", rules)  # adresses et mots plus coupés au milieu
        self.assertIn('content:"☐ Présent"', rules)  # case de présence de la feuille d'émargement

    def test_liste_des_reservations_signale_les_coordonnees_non_imprimees(self):
        self.booking(self.alice, far(1, 10), email=FAMILY_EMAIL)
        self.login(self.admin)
        page = self.html(self.client.get(self.url("staff:bookings", du="2035-03-01", au="2035-03-31")))
        self.assertIn(FAMILY_EMAIL, page)  # toujours à l'écran pour l'agent habilité
        self.assertIn('<th scope="col" class="contact-col">Coordonnées</th>', page)
        self.assertIn("Coordonnées des familles non imprimées", page)
        self.assertIn('class="print-only"', page)

    def test_bouton_imprimer_la_liste_de_l_agenda(self):
        self.login(self.prof_alice)
        page = self.html(self.client.get(self.url("staff:agenda")))
        self.assertIn('data-action="print-agenda" hidden', page)  # affiché par le script seulement
        self.assertIn("Imprimer la liste", page)

    def test_la_feuille_rappelle_la_semaine_et_le_professeur(self):
        # Les filtres ne s'impriment pas : sans ce rappel, la feuille ne dirait ni la semaine ni le professeur.
        self.login(self.admin)
        page = self.html(self.client.get(self.url("staff:agenda", semaine="2035-03-05", prof=self.alice.pk)))
        self.assertRegex(page, r'<p class="print-only agenda-print-title"><strong>[^<]*2035</strong> · Alice Martin</p>')
