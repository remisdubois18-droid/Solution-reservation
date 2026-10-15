"""Qualité du HTML produit : politique de contenu stricte, accessibilité, fonctionnement sans JavaScript."""

import json
import re
from html.parser import HTMLParser

from core.models import SavedReport
from reports.tests.helpers import ReportsTestCase, Role, make_user, url

SLUGS = ("periode", "professeurs", "instruments", "classes", "presence", "annulations", "remplissage")
BUILDER = {"dim1": "month", "dim2": "teacher", "mesure": "count", "periode": "custom", "du": "2026-03-01",
           "au": "2026-04-30", "tri": "dimension", "sens": "asc"}


class Page(HTMLParser):
    """Relève les éléments utiles pour les contrôles d'accessibilité."""

    def __init__(self, html):
        super().__init__()
        self.tags = []
        self.stack = []
        self.labels_for = set()
        self.ids = []
        self.captions = 0
        self.tables = 0
        self.headings = []
        self.inline_scripts = 0
        self.style_tags = 0
        self.handlers = []
        self.style_attributes = []
        self.th_without_scope = 0
        self.controls = []
        self.current = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append(tag)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        for name, value in attrs.items():
            if name.startswith("on"):
                self.handlers.append((tag, name))
            if name == "style":
                self.style_attributes.append(value)
        if tag == "script" and "src" not in attrs:
            self.inline_scripts += 1
        if tag == "style":
            self.style_tags += 1
        if tag == "label" and "for" in attrs:
            self.labels_for.add(attrs["for"])
        if tag == "table":
            self.tables += 1
        if tag == "caption":
            self.captions += 1
        if tag == "th" and "scope" not in attrs:
            self.th_without_scope += 1
        if tag in ("input", "select", "textarea") and attrs.get("type") not in ("hidden", "submit", "button"):
            self.controls.append((tag, attrs))
        if re.fullmatch(r"h[1-6]", tag):
            self.current = tag
            self.headings.append([tag, ""])

    def handle_endtag(self, tag):
        if self.current == tag:
            self.current = None

    def handle_data(self, data):
        if self.current:
            self.headings[-1][1] += data


class HtmlTestCase(ReportsTestCase):
    def pages(self):
        """(nom, réponse) de toutes les pages du module, pour l'administrateur."""
        report = SavedReport.objects.create(
            name="Rapport de test", owner=self.admin, shared=True,
            config={"version": 1, "dimensions": ["teacher"], "measure": "count",
                    "period": {"preset": "custom", "from": "2026-03-01", "to": "2026-04-30"},
                    "filters": {}, "sort": "dimension", "direction": "asc"},
        )
        pages = [("home", self.client.get(url("home", du="2026-03-01", au="2026-04-30")))]
        for slug in SLUGS:
            pages.append((slug, self.report(slug)))
            pages.append((slug + "-vide", self.report(slug, du="2020-01-01", au="2020-01-31")))
            pages.append((slug + "-erreur", self.report(slug, du="2026-04-30", au="2026-03-01")))
        pages += [
            ("generateur", self.get("builder", **BUILDER)),
            ("generateur-defaut", self.get("builder")),
            ("generateur-erreur", self.get("builder", **{**BUILDER, "dim1": "day", "dim2": "month"})),
            ("liste", self.get("saved_list")),
            ("rapport-enregistre", self.get("saved_open", report.pk)),
            ("suppression", self.get("saved_delete", report.pk)),
            ("export", self.get("export_all")),
            ("interdit", self.second_client(make_user(Role.READER)).get(url("builder"))),
        ]
        return pages


class PolitiqueDeContenuTests(HtmlTestCase):
    def test_aucun_script_ni_style_en_ligne(self):
        for name, response in self.pages():
            page = Page(response.content.decode())
            self.assertEqual(page.inline_scripts, 0, name)
            self.assertEqual(page.style_tags, 0, name)
            self.assertEqual(page.handlers, [], name)

    def test_seuls_les_attributs_style_de_largeur_de_barre_sont_utilises(self):
        for name, response in self.pages():
            for value in Page(response.content.decode()).style_attributes:
                self.assertRegex(value, r"^width:\d{1,3}\.\d%$", name)

    def test_en_tete_de_politique_de_contenu(self):
        response = self.report("presence")
        policy = response["Content-Security-Policy"]
        self.assertIn("script-src 'self'", policy)
        self.assertNotIn("unsafe-inline", policy.split("style-src-attr")[0])

    def test_scripts_et_feuilles_de_style_sont_des_fichiers_statiques(self):
        html = self.report("presence").content.decode()
        self.assertIn("/static/reports/reports.css", html)
        self.assertIn('<script src="/static/reports/reports.js" defer>', html)


class AccessibiliteTests(HtmlTestCase):
    def test_un_seul_h1_et_titres_hierarchises(self):
        for name, response in self.pages():
            page = Page(response.content.decode())
            levels = [int(tag[1]) for tag, _ in page.headings]
            self.assertEqual(levels.count(1), 1, name)
            previous = 1
            for level in levels:
                self.assertLessEqual(level, previous + 1, f"{name} : saut de niveau {previous} -> {level}")
                previous = level

    def test_tableaux_avec_legende_et_en_tetes_associes(self):
        for name, response in self.pages():
            page = Page(response.content.decode())
            self.assertEqual(page.captions, page.tables, name)
            self.assertEqual(page.th_without_scope, 0, name)

    def test_chaque_champ_a_un_libelle(self):
        for name, response in self.pages():
            page = Page(response.content.decode())
            for tag, attrs in page.controls:
                if attrs.get("aria-label"):
                    continue
                self.assertIn(attrs.get("id"), page.labels_for, f"{name} : champ sans libellé {attrs}")

    def test_identifiants_uniques(self):
        for name, response in self.pages():
            ids = Page(response.content.decode()).ids
            duplicates = {i for i in ids if ids.count(i) > 1}
            self.assertEqual(duplicates, set(), name)

    def test_menu_avec_page_courante(self):
        html = self.report("presence").content.decode()
        self.assertRegex(html, r'<a href="[^"]*presence/[^"]*" aria-current="page">Présence</a>')
        self.assertEqual(html.count('aria-current="page"'), 2)  # le menu général et le menu des rapports

    def test_resume_d_erreurs_en_tete_avec_focus_et_liens_vers_les_champs(self):
        response = self.report("presence", du="2026-04-30", au="2026-03-01")
        html = response.content.decode()
        self.assertIn('id="error-summary"', html)
        self.assertIn('tabindex="-1" data-focus-on-load', html)
        self.assertIn('href="#id_au"', html)
        self.assertIn('id="id_au"', html)
        self.assertIn('aria-invalid="true"', html)
        self.assertRegex(html, r'aria-describedby="[^"]*erreur-au')
        self.assertIn('id="erreur-au"', html)
        self.assertIn("<title>Erreur&nbsp;: ".replace("&nbsp;", "\u00a0"), html.replace("&nbsp;", "\u00a0"))

    def test_le_resume_est_avant_le_formulaire(self):
        html = self.report("presence", du="2026-04-30", au="2026-03-01").content.decode()
        self.assertLess(html.index('id="error-summary"'), html.index('class="panel panel-padded period-form"'))

    def test_groupes_de_cases_dans_un_fieldset_avec_legende(self):
        html = self.get("builder").content.decode()
        for legend in ("Professeurs", "Statuts"):
            self.assertRegex(html, r"<fieldset[^>]*>\s*<legend>" + legend + "</legend>")

    def test_barres_decoratives_et_valeur_en_texte(self):
        html = self.report("professeurs").content.decode()
        self.assertIn('class="bar" aria-hidden="true"', html)
        self.assertIn(">\n                  8\n", html)  # la valeur est écrite, pas seulement dessinée

    def test_valeur_non_calculable_expliquee(self):
        html = self.report("presence", prof=self.bruno.id, du="2026-03-05", au="2026-03-10").content.decode()
        self.assertNotIn("non calculable", self.report("presence").content.decode().split("<tfoot>")[0] or "")
        html = self.report("professeurs", du="2026-03-31", au="2026-03-31").content.decode()
        self.assertIn('<span class="sr-only">non calculable</span>', html)

    def test_region_de_defilement_au_clavier(self):
        html = self.report("professeurs").content.decode()
        self.assertRegex(html, r'<div class="table-scroll" tabindex="0" role="region" aria-labelledby="legende-1">')
        self.assertIn('<caption id="legende-1">', html)

    def test_champs_de_date_natifs_et_taille_de_saisie(self):
        html = self.report("presence").content.decode()
        self.assertIn('type="date"', html)

    def test_aucune_information_par_la_seule_couleur(self):
        """Statuts et partage sont écrits en toutes lettres."""
        SavedReport.objects.create(name="A", owner=self.admin, shared=True, config={})
        SavedReport.objects.create(name="B", owner=self.admin, shared=False, config={})
        html = self.get("saved_list").content.decode()
        self.assertIn("Partagé", html)
        self.assertIn("Privé", html)


class SansJavaScriptTests(HtmlTestCase):
    def test_le_formulaire_de_periode_est_un_formulaire_get_classique(self):
        html = self.report("presence").content.decode()
        self.assertRegex(html, r'<form method="get" action="/gestion/rapports/presence/"')
        self.assertIn('<button class="button" type="submit">Afficher les chiffres</button>', html)

    def test_les_periodes_predefinies_sont_des_liens(self):
        html = self.report("presence").content.decode()
        self.assertRegex(
            html,
            r'<a class="button quiet small-button" href="/gestion/rapports/presence/\?du=[^"]+">30 derniers jours</a>',
        )

    def test_les_dates_precises_restent_visibles_sans_script(self):
        html = self.get("builder").content.decode()
        self.assertIn('id="id_du"', html)
        self.assertNotIn('class="field hidden"', html)  # le masquage est fait par le script, jamais par le serveur

    def test_enregistrement_par_formulaire_post_avec_csrf(self):
        html = self.get("builder", **BUILDER).content.decode()
        self.assertRegex(
            html,
            r'<form method="post" action="/gestion/rapports/enregistres/nouveau">\s*'
            r'<input type="hidden" name="csrfmiddlewaretoken"',
        )
        config = re.search(r'name="config_json" value="([^"]+)"', html).group(1)
        self.assertEqual(json.loads(config.replace("&quot;", '"'))["measure"], "count")

    def test_telechargement_par_lien_ou_formulaire(self):
        html = self.report("presence").content.decode()
        self.assertRegex(html, r'<a class="button secondary" href="/gestion/rapports/presence/csv\?[^"]+">')
        html = self.get("export_all").content.decode()
        self.assertRegex(html, r'<form method="post" action="/gestion/rapports/export-complet/"')

    def test_pas_de_contenu_cache_par_le_serveur_dans_la_page_d_un_lecteur(self):
        reader = self.second_client(make_user(Role.READER, all_teachers=False))
        reader.get(url("home"))
        html = reader.get(url("report", "presence")).content.decode()
        self.assertNotIn("Alice", html)
        self.assertNotIn(url("export_all"), html)
        self.assertNotIn(url("builder"), html)


class TypographieTests(HtmlTestCase):
    def test_espaces_insecables_avant_la_ponctuation_double_et_dans_les_guillemets(self):
        problems = {}
        for name, response in self.pages():
            html = response.content.decode()
            visible = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", html, flags=re.S)
            visible = re.sub(r"<[^>]+>", " ", visible)
            # Une espace ordinaire avant « : ; ? ! » ou à l'intérieur de « » est une faute de typographie
            # (l'espace insécable évite que le signe passe seul à la ligne suivante).
            for match in re.finditer(r"[A-Za-zÀ-ÿ0-9)»] [:;?!](?=\s|$)|« | »", visible):
                context = visible[max(0, match.start() - 25): match.end() + 25]
                problems.setdefault(" ".join(context.split()), name)
        self.maxDiff = None
        self.assertEqual(sorted(f"{name}\u00a0: {context}" for context, name in problems.items()), [])
