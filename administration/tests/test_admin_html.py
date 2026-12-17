"""Qualité du HTML des pages d'administration : accessibilité (RGAA) et politique de sécurité du contenu (CSP)."""

from django.contrib.staticfiles import finders

from administration.tests.admin_helpers import (
    AdminTestCase,
    inspect,
    login,
    make_mail,
    url,
)
from core.models import OutboundEmail, SecurityEvent
from core.tests.factories import with_profile


class PageQualityTests(AdminTestCase):
    def all_pages(self):
        pages, confirms, _ = self.routes()
        return pages + confirms

    def test_un_seul_titre_de_niveau_1_et_des_identifiants_uniques(self):
        for name, kwargs in self.all_pages():
            with self.subTest(page=name):
                page = inspect(self.client.get(url(name, **kwargs)))
                self.assertEqual(page.h1, 1)
                duplicates = {i for i in page.ids if page.ids.count(i) > 1}
                self.assertFalse(duplicates, duplicates)

    def test_chaque_champ_a_un_libelle(self):
        for name, kwargs in self.all_pages():
            with self.subTest(page=name):
                page = inspect(self.client.get(url(name, **kwargs)))
                for field_id, field_type, aria_label in page.fields:
                    self.assertTrue(
                        (field_id and field_id in page.label_for) or aria_label,
                        f"champ sans libellé : id={field_id} type={field_type}",
                    )

    def test_aucun_script_ni_style_en_ligne(self):
        for name, kwargs in self.all_pages():
            with self.subTest(page=name):
                page = inspect(self.client.get(url(name, **kwargs)))
                self.assertEqual(page.inline_scripts, 0)
                self.assertEqual(page.style_tags, 0)
                self.assertEqual(page.event_attributes, [])
                for source in page.script_sources:
                    self.assertTrue(source.startswith("/static/"), source)

    def test_la_politique_de_securite_du_contenu_est_envoyee(self):
        policy = self.client.get(url("settings"))["Content-Security-Policy"]
        self.assertIn("script-src 'self'", policy)
        self.assertNotIn("unsafe-inline", policy.split("style-src-attr")[0])
        self.assertIn("frame-ancestors 'none'", policy)

    def test_tous_les_formulaires_post_ont_un_jeton_csrf(self):
        make_mail(OutboundEmail.Status.FAILED)
        for name, kwargs in self.all_pages():
            with self.subTest(page=name):
                page = inspect(self.client.get(url(name, **kwargs)))
                for form in page.forms:
                    if form["method"] == "post":
                        self.assertTrue(form["csrf"], f"formulaire POST sans jeton CSRF dans {name}")

    def test_aucun_formulaire_get_ne_modifie_de_donnees(self):
        # Les seuls formulaires GET sont des filtres de recherche.
        for name, kwargs in self.all_pages():
            page = inspect(self.client.get(url(name, **kwargs)))
            for form in page.forms:
                if form["method"] == "get":
                    self.assertIn(name, {"users", "mail", "security", "blocklist"})

    def test_les_tableaux_ont_une_legende(self):
        make_mail()
        SecurityEvent.objects.create(kind="login_success")
        for name, kwargs in self.all_pages():
            with self.subTest(page=name):
                page = inspect(self.client.get(url(name, **kwargs)))
                self.assertEqual(page.tables, page.captions)

    def test_le_menu_d_administration_indique_la_page_courante(self):
        # Onglets (À traiter, Professeurs…) ou entrée de la sous-navigation de l'espace (Intégration, Formulaire de
        # réservation, Journal de sécurité) : même forme de lien, aria-current="page".
        for name, section in (
            ("users", "Comptes"),
            ("teachers", "Professeurs"),
            ("settings", "Réglages"),
            ("embed", "Intégration"),
            ("mail", "E-mails"),
            ("security", "Journal de sécurité"),
            ("lists", "Formulaire de réservation"),
            ("tasks", "Que voulez-vous faire&nbsp;?"),
            ("data_security", "Données et sécurité"),
        ):
            with self.subTest(page=name):
                html = self.client.get(url(name)).content.decode()
                self.assertIn(f'href="{url(name)}" aria-current="page">{section}</a>', html)

    def test_langue_et_titre(self):
        titles = set()
        for name, kwargs in self.all_pages():
            html = self.client.get(url(name, **kwargs)).content.decode()
            self.assertIn('<html lang="fr">', html)
            start = html.index("<title>") + 7
            titles.add(html[start : html.index("</title>")])
        self.assertGreaterEqual(len(titles), 10)

    def test_titre_de_l_accueil_sans_mot_repete(self):
        """Audit ui-accessibilite#13 : l'onglet de l'accueil disait « Administration · Administration · … ». Depuis la
        version 0.7.0-rc2, l'accueil s'appelle « À traiter »."""
        html = self.client.get(url("home")).content.decode()
        title = html[html.index("<title>") + 7 : html.index("</title>")]
        self.assertTrue(title.startswith("À traiter · Administration · "), title)
        self.assertNotIn("Administration · Administration", title)
        # Les autres pages gardent « Rubrique · Administration · … ».
        html = self.client.get(url("users")).content.decode()
        self.assertIn("<title>Comptes · Administration · ", html)

    def test_la_rubrique_administration_est_surlignee_dans_le_menu_principal(self):
        html = self.client.get(url("users")).content.decode()
        self.assertIn('class="active" aria-current="page"><svg', html)

    def test_titre_precede_de_erreur_quand_le_formulaire_est_invalide(self):
        response = self.client.post(url("teacher_create"), {"display_name": ""})
        html = response.content.decode()
        title = html[html.index("<title>") + 7 : html.index("</title>")]
        self.assertTrue(title.startswith("Erreur"))

    def test_le_resume_d_erreurs_recoit_le_focus_et_ses_liens_menent_aux_champs(self):
        response = self.client.post(
            url("user_create"),
            with_profile({"email": "x", "full_name": "", "role": "professor", "contacts_scope": "none"}),
        )
        html = response.content.decode()
        self.assertIn('id="error-summary"', html)
        self.assertIn("data-focus-on-load", html)
        self.assertIn('tabindex="-1"', html)
        page = inspect(response)
        import re

        targets = re.findall(r'<li><a href="#([^"]+)">', html)
        self.assertGreaterEqual(len(targets), 3)
        for target in targets:
            self.assertIn(target, page.ids, f"le lien du résumé vise un identifiant absent : {target}")

    def test_les_champs_en_erreur_sont_marques(self):
        html = self.client.post(
            url("teacher_create"), {"display_name": "", "default_duration": "1", "color": "#76546e"}
        ).content.decode()
        self.assertIn('aria-invalid="true"', html)
        self.assertIn("Erreur&nbsp;:", html)  # l'erreur est écrite, pas seulement colorée

    def test_page_interdite_correcte(self):
        client = login(self.client_class(), self.make_agent())
        page = inspect(client.get(url("users")))
        self.assertEqual(page.h1, 1)


class StaticAssetTests(AdminTestCase):
    def read(self, path):
        with open(finders.find(path), encoding="utf-8") as handle:
            return handle.read()

    def test_le_javascript_n_ecrit_jamais_de_html(self):
        source = self.read("administration/admin.js")
        for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            self.assertNotIn(forbidden, source)

    def test_le_javascript_n_appelle_aucun_service_externe(self):
        source = self.read("administration/admin.js")
        for forbidden in ("http://", "https://", "fetch(", "XMLHttpRequest", "import("):
            self.assertNotIn(forbidden, source)

    def test_la_feuille_de_style_n_importe_rien_d_externe(self):
        source = self.read("administration/admin.css")
        self.assertNotIn("@import", source)
        self.assertNotIn("url(", source)
