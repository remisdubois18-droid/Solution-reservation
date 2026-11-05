"""Feuilles de style : lisibilité et accessibilité vérifiées sur le texte des fichiers CSS.

Audit ui-accessibilite#2 (page qui défile de côté à 320 px dans l'espace agents), #3 (bordure des champs trop pâle),
#11 (texte en 8 à 11 px, taille de base figée en px), #13 (boutons radio bleus) et #14 (mode « contraste élevé » de
Windows). Le rendu réel (aucune page de l'espace agents ne défile de côté à 320 px ni à 640 px) est vérifié dans
Chromium par le scénario e2e/run.cjs, partie 5.
"""

import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

BASE = Path(settings.BASE_DIR)
APP_CSS = BASE / "core" / "static" / "resco" / "css" / "app.css"
# Fichier produit par staff.agenda.grid_stylesheet() : positions seulement, aucune taille de texte.
GENERATED = {"agenda-grille.css"}
# Tailles gardées sous 12 px : logotype (nom de la ville sous « Conservatoire ») et initiales décoratives d'un professeur
# dans un cercle de taille fixe (aria-hidden, le nom complet est écrit à côté).
DECORATIVE = (".brand-town", ".avatar")
MIN_REM = 0.75  # 12 px avec la taille par défaut des navigateurs (16 px)


def stylesheets():
    files = [APP_CSS] + sorted(BASE.glob("*/static/*/*.css"))
    return [path for path in files if path.name not in GENERATED]


def rules(text):
    """(sélecteur, déclarations) de chaque bloc le plus intérieur (les règles d'un @media comprises)."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return [(" ".join(m.group(1).split()), m.group(2)) for m in re.finditer(r"([^{}]*)\{([^{}]*)\}", text)]


def luminance(hex_color):
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a, b):
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class TaillesDeTexteTests(SimpleTestCase):
    def test_la_taille_de_base_suit_le_reglage_du_navigateur(self):
        """Une taille en px sur html ignore la « grande police » choisie dans le navigateur (seul le zoom marchait)."""
        for path in stylesheets():
            for selector, body in rules(path.read_text(encoding="utf-8")):
                if re.search(r"(^|[\s,}])html$", selector):
                    self.assertNotRegex(body, r"font-size:\s*[\d.]+px", f"{path.name} : {selector}")
        root = next(body for selector, body in rules(APP_CSS.read_text(encoding="utf-8")) if selector == "html")
        self.assertIn("font-size:100%", root.replace(" ", ""))

    def test_tailles_de_texte_relatives_et_jamais_sous_12_px(self):
        problems = []
        for path in stylesheets():
            for selector, body in rules(path.read_text(encoding="utf-8")):
                if "@media print" in selector:
                    continue
                for value in re.findall(r"font-size:\s*([^;]+)", body):
                    value = value.strip()
                    if value.endswith("pt"):  # page imprimée (codes de secours)
                        continue
                    if value.endswith("px"):
                        problems.append(f"{path.name} : {selector} → {value} (en px : ignore le réglage du navigateur)")
                        continue
                    sizes = [float(size) for size in re.findall(r"([\d.]+)rem", value)]
                    if sizes and min(sizes) < MIN_REM and not any(name in selector for name in DECORATIVE):
                        problems.append(f"{path.name} : {selector} → {value} (moins de 12 px)")
        self.assertEqual(problems, [])


class ChampsEtCouleursTests(SimpleTestCase):
    def setUp(self):
        self.css = APP_CSS.read_text(encoding="utf-8")
        self.variables = dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", self.css))

    def color(self, value):
        value = value.strip()
        match = re.fullmatch(r"var\(--([\w-]+)\)", value)
        return self.variables[match.group(1)] if match else value

    def test_bordure_des_champs_de_saisie_contrastee(self):
        """Un champ blanc sur un panneau blanc ne se repère qu'à sa bordure : 3:1 au moins (WCAG 1.4.11)."""
        body = dict(rules(self.css))["input,select,textarea"]
        border = re.search(r"border:\s*1px solid ([^;]+);", body).group(1)
        for background in ("#ffffff", self.variables["paper"]):
            self.assertGreaterEqual(contrast(self.color(border), background), 3, (border, background))

    def test_boutons_radio_aux_couleurs_du_site(self):
        body = dict(rules(self.css))["input[type=radio]"]
        self.assertIn("accent-color:var(--plum)", body.replace(" ", ""))

    def test_jour_choisi_visible_en_mode_contraste_eleve(self):
        block = self.css[self.css.index("@media (forced-colors:active)") :]
        self.assertRegex(block, r"\.day-button\.selected[^{]*\{[^}]*border:3px solid Highlight")
        self.assertRegex(block, r"\.slot-radio:checked \+ \.slot-button")


class MiseEnPageEtroiteTests(SimpleTestCase):
    def test_les_sections_d_une_page_peuvent_retrecir(self):
        """Une grille sans colonne rétrécissable prend la largeur de son tableau : la page défilait de côté."""
        body = dict(rules(APP_CSS.read_text(encoding="utf-8")))[".section-stack"]
        self.assertIn("grid-template-columns:minmax(0,1fr)", body.replace(" ", ""))

    def test_l_en_tete_passe_a_la_ligne_sur_petit_ecran(self):
        css = APP_CSS.read_text(encoding="utf-8")
        narrow = css[css.index("@media(max-width:520px)") :]
        narrow = narrow[: narrow.index("\n}\n")]
        self.assertRegex(narrow, r"\.header-inner \{[^}]*flex-wrap:wrap")
        self.assertRegex(narrow, r"\.site-header \{[^}]*height:auto")

    def test_l_en_tete_s_agrandit_pour_un_nom_long(self):
        """Un nom d'établissement long (« Conservatoire à rayonnement départemental de Montluçon ») passe sur trois
        lignes : avec une hauteur fixe, il sortait de l'en-tête sur ordinateur. Hauteur minimale partout, jamais fixe
        (le rendu d'un nom court ne change pas : vérifié au pixel près dans Chromium à 1280, 800 et 390 px)."""
        for selector, body in rules(APP_CSS.read_text(encoding="utf-8")):
            if selector in (".site-header", ".header-inner"):
                with self.subTest(selector=selector, body=body):
                    self.assertNotRegex(body, r"(?<![-\w])height:(?!auto)")
        first = next(body for selector, body in rules(APP_CSS.read_text(encoding="utf-8")) if selector == ".site-header")
        self.assertIn("min-height:90px", first.replace(" ", ""))
