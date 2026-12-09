"""Cibles, focus et liens de l'administration (relecture de la version candidate 0.7.0-rc2).

Ces règles de style protègent des défauts vus dans le navigateur ; e2e/run.cjs vérifie le résultat dans Chromium
(focus jamais caché sous la barre « Enregistrer », liens des tâches d'au moins 44 px, liens soulignés dans les fiches).
Ici, on vérifie seulement que les règles sont bien dans la feuille servie.
"""

import re

from django.contrib.staticfiles import finders
from django.test import SimpleTestCase


def read(path):
    with open(finders.find(path), encoding="utf-8") as handle:
        return handle.read()


def declarations(css, selector):
    """Déclarations de la règle de premier niveau dont la liste de sélecteurs contient exactement `selector`."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        selectors = [item.strip() for item in match.group(1).split(",")]
        if selector in selectors:
            return {
                name.strip(): value.strip()
                for name, _, value in (line.partition(":") for line in match.group(2).split(";"))
                if name.strip()
            }
    return None


class AdminStylesheetTests(SimpleTestCase):
    def setUp(self):
        self.css = read("administration/admin.css")

    def test_le_champ_qui_a_le_focus_n_est_pas_cache_par_la_barre_enregistrer(self):
        # La barre « Enregistrer / Annuler » des Réglages est collée en bas de l'écran (69 px de haut) : sans marge de
        # défilement, Chromium laisse sous elle le champ qui reçoit le focus au clavier (critère 2.4.11 du WCAG 2.2).
        bar = declarations(self.css, ".settings-form .form-actions")
        self.assertEqual((bar["position"], bar["bottom"]), ("sticky", "0"))
        rule = declarations(self.css, "html:has(.settings-form)")
        self.assertIsNotNone(rule)
        self.assertGreaterEqual(int(rule["scroll-padding-bottom"].removesuffix("px")), 80)

    def test_les_liens_des_taches_ont_44_px_de_haut(self):
        rule = declarations(self.css, ".admin-page main .task-list a")
        self.assertEqual(rule["min-height"], "44px")
        self.assertIn("flex", rule["display"])  # le texte reste centré dans la cible

    def test_les_liens_dans_une_liste_de_details_sont_soulignes(self):
        # « 30 minutes · Changer » (fiche d'un professeur), « ouvrir le rendez-vous » (e-mail) : un lien non souligné
        # ne se distingue que par sa couleur, trop proche de celle du texte (1,31:1).
        rule = declarations(self.css, ".admin-page main dd a:not(.button)")
        self.assertEqual(rule["text-decoration"], "underline")


class AvailabilityStylesheetTests(SimpleTestCase):
    def test_groupe_de_boutons_radio_sans_le_cadre_du_navigateur(self):
        # Les pages Disponibilités ne chargent pas admin.css : sans ces règles, « Durée d'un rendez-vous » (et « Un
        # élève prioritaire peut-il… ») s'affichaient avec le cadre gris en relief par défaut et des choix espacés.
        css = read("administration/availability.css")
        group = declarations(css, ".availability-page main .choice-group")
        self.assertEqual((group["border"], group["padding"]), ("0", "0"))
        self.assertEqual(declarations(css, ".availability-page main .choice-group .choice-list")["gap"], "2px")
        self.assertEqual(declarations(css, ".availability-page main .duration-other")["display"], "flex")


class MoreActionsScriptTests(SimpleTestCase):
    def test_les_menus_autres_actions_se_referment_comme_mon_compte(self):
        # Professeurs, Comptes, Formulaire de réservation, E-mails : Échap et un clic à côté ne refermaient pas le menu
        # « Autres actions », et plusieurs restaient ouverts. Le comportement est vérifié dans Chromium par e2e/run.cjs ;
        # ici, le script traite bien ces menus (amélioration progressive : sans script, rien ne change).
        script = read("administration/admin.js")
        start = script.index("details.more-actions")
        block = script[start : script.index("// ---", start)]
        for needed in ("'toggle'", "other.open = false", "'click'", "!menu.contains(event.target)", "'Escape'",
                       "querySelector('summary').focus()"):
            self.assertIn(needed, block)
