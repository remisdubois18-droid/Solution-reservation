"""Agenda et impression (audit ux-agents#5 et complement-parcours#6).

- ux-agents#5 : la grille de la semaine s'ouvrait toujours sur 08:00 dans un cadre à défilement ; les rendez-vous de
  l'après-midi restaient cachés. staff/agenda.js ouvre maintenant la grille sur le premier rendez-vous et signale
  ceux qui restent plus bas (vérifié dans Chromium ; ici, ce que la page doit fournir au script).
- complement-parcours#6 : aucune règle d'impression : bandeau, menus et filtres imprimés, colonne « Gérer » et
  adresses e-mail coupées, coordonnées des familles sur papier sans le signaler, aucune case pour la présence.
"""

import datetime as dt
import pathlib
import re

from django.conf import settings
from django.contrib.staticfiles import finders

from core import timeutils
from core.models import AvailabilityException, PersonalSlot
from core.tests.factories import next_weekday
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
        self.assertIn("' plus bas dans la grille ↓'", script)
        # Relecture 1 des créneaux personnels : un créneau personnel caché plus bas est signalé aussi, en texte
        # (« 1 rendez-vous et 1 créneau personnel plus bas »), au bouton et dans l'en-tête du jour.
        # Agenda modifiable : les heures fermées (.agenda-closure) ne sont pas signalées non plus.
        self.assertIn("var SIGNALED = '.agenda-event:not(.agenda-free-slot):not(.agenda-closure)';", script)
        self.assertIn("'1 créneau personnel'", script)
        self.assertIn("' créneaux personnels'", script)
        # Relecture 1 : le bouton était placé sous le cadre, hors de l'écran au chargement d'un portable. Il est
        # maintenant à côté du nombre de rendez-vous affichés (au-dessus de la grille), et chaque jour concerné le
        # dit dans son en-tête, qui reste visible pendant le défilement (vérifié dans Chromium en 1366 × 768).
        self.assertIn("document.querySelector('.agenda-caption > span')", script)
        self.assertIn("marker.className = 'agenda-day-more'", script)
        self.assertIn("heading.appendChild(marker)", script)
        self.assertNotIn("box.parentNode.insertBefore(more, box.nextSibling)", script)
        # Aucun style en ligne (CSP) : les positions passent par la propriété scrollTop, jamais par un attribut.
        self.assertNotIn("setAttribute('style'", script)


class PrintTests(StaffTestCase):
    def test_regles_d_impression(self):
        rules = print_rules()
        for selector in (".site-header", ".side-nav", ".skip-link", ".env-banner", ".filter-bar", ".agenda-toolbar"):
            with self.subTest(selector=selector):
                self.assertIn(selector, rules)
        self.assertIn(".table-actions", rules)  # colonne « Gérer » qui était coupée
        self.assertIn(".print-without-contacts .contact-cell", rules)  # coordonnées des familles des réservations
        self.assertIn("overflow:visible", rules)  # tableau entier, sans zone de défilement
        self.assertIn("word-break:normal", rules)  # adresses et mots plus coupés au milieu
        self.assertIn('content:"☐ Présent"', rules)  # case de présence de la feuille d'émargement

    def test_adresses_entieres_a_l_impression(self):
        """Relecture 2 : à l'écran, la colonne de coordonnées est étroite et l'adresse passe à la ligne n'importe où
        (overflow-wrap:anywhere) ; à l'impression, le tableau réduisait la colonne à 64 px et coupait chaque adresse au
        milieu (« lucas.rob / ert@fami / lle.invali / d »). Sur la feuille : largeur libre, coupure seulement à un
        endroit naturel, et une règle plus précise que celle de l'écran (td.contact-cell l'emporte sur .contact-cell).
        Les dates et les en-têtes peuvent passer à la ligne entre deux mots pour laisser la place (vérifié en PDF dans
        Chromium : file des e-mails et annulation en masse tiennent dans la largeur d'une feuille A4)."""
        rules = print_rules()
        block = re.search(r"td\.contact-cell,\s*td\.contact-cell \.break-anywhere \{([^}]*)\}", rules)
        self.assertIsNotNone(block, "règle d'impression des colonnes de coordonnées absente")
        body = block.group(1).replace(" ", "")
        for declaration in ("max-width:none", "overflow-wrap:break-word", "word-break:normal"):
            with self.subTest(declaration=declaration):
                self.assertIn(declaration, body)
        self.assertNotIn("anywhere", body)
        self.assertRegex(rules, r"th,\s*\.cell-nowrap \{[^}]*white-space:normal")
        # À l'écran, rien ne change : colonne étroite, adresse qui passe à la ligne.
        screen = static_text("resco/css/app.css")
        screen = screen[: screen.index("/* --- Impression ---")]
        self.assertRegex(screen, r"\n\.contact-cell \{\s*max-width:220px;\s*overflow-wrap:anywhere;")

    def test_liste_des_reservations_signale_les_coordonnees_non_imprimees(self):
        self.booking(self.alice, far(1, 10), email=FAMILY_EMAIL)
        self.login(self.admin)
        page = self.html(self.client.get(self.url("staff:bookings", du="2035-03-01", au="2035-03-31")))
        self.assertIn(FAMILY_EMAIL, page)  # toujours à l'écran pour l'agent habilité
        self.assertIn('<th scope="col" class="contact-col">Coordonnées</th>', page)
        self.assertIn("Coordonnées des familles non imprimées", page)
        self.assertIn('class="print-only"', page)

    def test_seuls_les_tableaux_marques_perdent_leurs_coordonnees_a_l_impression(self):
        # Relecture 1 : la règle masquait toutes les cellules .contact-cell, mais seule la liste des réservations
        # masquait aussi l'en-tête : sur la file des e-mails, l'annulation en masse et l'aperçu des données
        # personnelles, les colonnes imprimées étaient décalées (« Destinataire » au-dessus de l'état).
        rules = print_rules()
        self.assertIsNone(re.search(r"(^|,)\s*\.contact-(cell|col)\b", rules, re.M), "règle non limitée")

    def test_chaque_colonne_de_coordonnees_a_son_en_tete_marque(self):
        # Une cellule .contact-cell va avec un en-tête .contact-col (même colonne) ; un tableau dont les coordonnées
        # ne s'impriment pas dit pourquoi sur la feuille (ligne .print-only).
        root = pathlib.Path(settings.BASE_DIR)
        checked = 0
        for path in sorted(root.glob("*/templates/**/*.html")):
            text = path.read_text(encoding="utf-8")
            if 'class="contact-cell"' not in text:
                continue
            checked += 1
            with self.subTest(gabarit=str(path.relative_to(root))):
                self.assertRegex(text, r'<th scope="col" class="contact-col">')
                if "print-without-contacts" in text:
                    self.assertIn("Coordonnées des familles non imprimées", text)
        # Liste des réservations, annulation en masse, aperçu des données personnelles (la page « E-mails » est une
        # liste depuis la version 0.7.0-rc2, sans tableau ni colonne de coordonnées).
        self.assertGreaterEqual(checked, 3)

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

    def test_la_feuille_ne_compte_pas_les_creneaux_qu_elle_n_imprime_pas(self):
        """Relecture 2 des créneaux personnels : les créneaux personnels et les créneaux prioritaires libres ne
        s'impriment pas, mais la ligne au-dessus de la grille annonçait encore « · 2 créneaux personnels » sur la
        feuille. Ces nombres sont maintenant à l'écran seulement (.screen-only, masqué à l'impression), et un jour qui
        n'a que de tels créneaux est retiré de la feuille comme un jour vide (vérifié en PDF dans Chromium)."""
        # Semaine proche : les créneaux prioritaires libres ne sont montrés que dans l'horizon de réservation.
        tuesday = next_weekday(1, hour=15, weeks_ahead=2)
        PersonalSlot.objects.create(
            teacher=self.alice, starts_at=tuesday, ends_at=tuesday + dt.timedelta(hours=1), title="Réunion",
            blocks_bookings=True, created_by=self.admin,
        )
        opening = tuesday + dt.timedelta(days=1, hours=-5)  # mercredi, 10:00
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=opening, ends_at=opening + dt.timedelta(hours=1), priority=True,
            replace_hours=48,
        )
        self.booking(self.alice, tuesday - dt.timedelta(hours=5))
        monday = timeutils.monday_of(timeutils.to_local(tuesday).date())
        self.login(self.admin)
        page = self.html(self.client.get(self.url("staff:agenda", semaine=monday.isoformat(), prof=self.alice.pk)))
        caption = re.search(r'<div class="agenda-caption">\s*<span>(.*?)</span>\s*<span class="agenda-cancelled-state">', page, re.S)
        self.assertIsNotNone(caption)
        text = caption.group(1)
        self.assertTrue(text.startswith("1 rendez-vous affiché<span"), text)
        self.assertIn('<span class="screen-only"> · 1 créneau personnel</span>', text)
        self.assertRegex(text, r'<span class="screen-only"> · \d+ créneaux? prioritaires? libres?</span>')
        # Le texte imprimé (sans les éléments .screen-only) ne cite plus ces créneaux.
        printed = re.sub(r'<span class="screen-only">.*?</span>', "", text)
        self.assertEqual(printed, "1 rendez-vous affiché")
        self.assertIn(".screen-only,", print_rules())
        staff_css = static_text("staff/staff.css")
        staff_print = staff_css[staff_css.index("@media print {\n  .agenda-personal") :]
        self.assertIn(
            ".agenda-list-day:not(:has(.agenda-list-event:not(.agenda-personal):not(.agenda-free-slot)"
            ":not(.agenda-closure))) {\n"
            "    display:none;",
            staff_print,
        )
