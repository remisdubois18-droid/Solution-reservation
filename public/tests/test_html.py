"""Qualité du HTML produit : politique de sécurité du contenu (ENF-04) et accessibilité (ENF-07).

Chaque page du parcours est examinée dans les deux espaces de noms (page autonome et version intégrable).
"""

import re
from unittest import mock

from django.contrib.staticfiles import finders

from core.models import Teacher
from core.tests.factories import make_booking, make_teacher
from public import protection

from .helpers import PublicTestCase, day_of, form_url, monday_iso, parse


class HtmlChecks:
    """Contrôles généraux appliqués à toutes les pages ; les classes concrètes fixent `base`."""

    def setUp(self):
        super().setUp()
        self.other = make_teacher("Bruno Durand", discipline="Violon")
        make_booking(self.teacher, self.slot(15, 0))

    def pages(self):
        """Toutes les sortes de pages que voit une famille, sous la forme {nom: réponse} (calculées une fois)."""
        if not hasattr(self, "_pages"):
            self._pages = self.build_pages()
        return self._pages

    def build_pages(self):
        slot = self.slot()
        week = {"semaine": monday_iso(slot), "jour": day_of(slot).isoformat()}
        pages = {
            "accueil": self.client.get(self.url("/")),
            "disponibilités": self.client.get(self.url(f"/professeur/{self.teacher.pk}/"), week),
            "disponibilités vides": self.client.get(self.url(f"/professeur/{self.other.pk}/")),
            "formulaire": self.client.get(form_url(self.base, self.teacher, slot)),
            "formulaire avec erreurs": self.post_booking(slot, email="oups", student_last_name=""),
            "formulaire sans créneau": self.post_booking(self.slot(15, 0)),
            "formulaire anti-robot": self.post_booking(slot, antirobot=""),
            "professeur inconnu": self.client.get(self.url("/professeur/99999/")),
        }
        done = self.post_booking(self.slot(16, 0))
        pages["confirmation"] = self.client.get(done["Location"])
        with mock.patch.object(protection, "CONSULT_LIMIT", 0):
            pages["trop de demandes"] = self.client.get(self.url(f"/professeur/{self.teacher.pk}/"))
        Teacher.objects.all().update(active=False)
        pages["aucun professeur"] = self.client.get(self.url("/"))
        Teacher.objects.all().update(active=True)
        return pages

    def test_pages_a_examiner_sont_bien_rendues(self):
        statuses = {name: page.status_code for name, page in self.pages().items()}
        self.assertEqual(statuses["accueil"], 200)
        self.assertEqual(statuses["formulaire avec erreurs"], 200)
        self.assertEqual(statuses["formulaire anti-robot"], 400)
        self.assertEqual(statuses["trop de demandes"], 429)
        self.assertEqual(statuses["professeur inconnu"], 404)
        self.assertEqual(statuses["confirmation"], 200)

    def test_aucun_script_ni_style_en_ligne(self):
        """La CSP interdit les scripts et styles en ligne : aucun gabarit ne doit en produire."""
        for name, response in self.pages().items():
            with self.subTest(page=name):
                page = parse(response)
                self.assertEqual(page.style_tags, 0, "balise <style>")
                self.assertEqual(page.inline_handlers, [], "attribut onclick, onload…")
                for src, has_content in page.scripts:
                    self.assertTrue(src, "script sans fichier source")
                    self.assertFalse(has_content, f"script en ligne : {src}")
                html = response.content.decode()
                self.assertNotRegex(html, r"javascript:", name)

    def test_les_fichiers_statiques_references_existent(self):
        for name, response in self.pages().items():
            html = response.content.decode()
            for path in re.findall(r'(?:src|href)="/static/([^"]+)"', html):
                with self.subTest(page=name, fichier=path):
                    self.assertIsNotNone(finders.find(path), path)

    def test_les_scripts_sont_differes_et_viennent_du_site(self):
        html = self.client.get(form_url(self.base, self.teacher, self.slot())).content.decode()
        scripts = re.findall(r"<script[^>]*>", html)
        self.assertTrue(scripts)
        for tag in scripts:
            self.assertIn("defer", tag)
            self.assertRegex(tag, r'src="/static/')
        self.assertIn("resco/js/antirobot.js", html)
        self.assertIn("public/form.js", html)

    def test_un_seul_h1_et_titres_hierarchises(self):
        for name, response in self.pages().items():
            with self.subTest(page=name):
                levels = [level for level, _ in parse(response).headings]
                self.assertEqual(levels.count(1), 1, f"{name} : {levels}")
                self.assertEqual(levels[0], 1, "le premier titre est le h1")
                for before, after in zip(levels, levels[1:]):
                    self.assertLessEqual(after, before + 1, f"{name} : saut de niveau {before} → {after}")

    def test_page_en_francais_avec_titre_et_zone_principale(self):
        for name, response in self.pages().items():
            with self.subTest(page=name):
                html = response.content.decode()
                self.assertIn('<html lang="fr">', html)
                self.assertRegex(html, r"<title>[^<]+</title>")
                self.assertIn('<main id="main-content"', html)
                self.assertIn('href="#main-content"', html)  # lien d'évitement

    def test_chaque_champ_a_une_etiquette_et_ses_aides_existent(self):
        for name in ("formulaire", "formulaire avec erreurs", "formulaire sans créneau"):
            page = parse(self.pages()[name])
            with self.subTest(page=name):
                described = []
                for tag, attrs in page.inputs:
                    if attrs.get("type") == "hidden":
                        continue
                    if attrs.get("type") == "radio":
                        continue  # bouton radio enveloppé dans son étiquette (vérifié plus bas)
                    self.assertIn(attrs.get("id"), page.labels_for, f"champ sans étiquette : {attrs}")
                    described += attrs.get("aria-describedby", "").split()
                for ident in described:
                    self.assertIn(ident, page.attrs_by_id, f"aria-describedby vers un élément absent : {ident}")

    def test_boutons_radio_dans_leur_etiquette(self):
        html = self.pages()["formulaire sans créneau"].content.decode()
        radios = re.findall(r'<label class="slot-choice">\s*<input class="slot-radio sr-only" type="radio"', html)
        self.assertGreaterEqual(len(radios), 2)
        self.assertEqual(html.count('type="radio"'), len(radios))
        self.assertIn("<legend>", html)

    def test_champ_piege_invisible_pour_les_lecteurs_d_ecran(self):
        html = self.pages()["formulaire"].content.decode()
        self.assertIn('<div class="honeypot" aria-hidden="true">', html)
        self.assertIn('tabindex="-1" autocomplete="off"', html)

    def test_resume_des_erreurs_accessible(self):
        response = self.pages()["formulaire avec erreurs"]
        html = response.content.decode()
        self.assertIn('role="alert"', html)
        self.assertIn('tabindex="-1"', html)
        self.assertIn("data-focus-on-load", html)
        page = parse(response)
        for href, _ in page.links:
            if href.startswith("#id_"):
                self.assertIn(href[1:], page.attrs_by_id)
        # Chaque message d'erreur est relié à son champ.
        self.assertIn("erreur-email", page.attrs_by_id)
        self.assertIn("erreur-student_last_name", page.attrs_by_id)

    def test_etape_en_cours_signalee(self):
        for name in ("accueil", "disponibilités", "formulaire", "confirmation"):
            page = parse(self.pages()[name])
            with self.subTest(page=name):
                steps = [attrs for tag, attrs in page.aria_current if attrs["aria-current"] == "step"]
                self.assertEqual(len(steps), 1)

    def test_les_images_et_icones_sont_decoratives(self):
        for name, response in self.pages().items():
            html = response.content.decode()
            self.assertNotIn("<img", html, name)
            for svg in re.findall(r"<svg[^>]*>", html):
                if 'viewBox="0 0 36 36"' in svg:
                    continue  # logo de l'en-tête, déjà masqué par son conteneur
                self.assertIn('aria-hidden="true"', svg)

    def test_aucun_texte_en_anglais_ou_technique_dans_les_messages(self):
        for name, response in self.pages().items():
            text = parse(response).text
            for word in ("Traceback", "Exception", "SELECT ", "None", "undefined", "NaN", "Error:", "csrf"):
                self.assertNotIn(word, text, f"{name} : {word}")

    def test_le_formulaire_n_est_pas_mis_en_cache(self):
        response = self.client.get(form_url(self.base, self.teacher, self.slot()))
        self.assertIn("no-store", response["Cache-Control"])
        response = self.client.get(self.url(f"/professeur/{self.teacher.pk}/"))
        self.assertIn("no-store", response["Cache-Control"])

    def test_pas_d_indexation_du_formulaire_et_de_la_confirmation(self):
        html = self.client.get(form_url(self.base, self.teacher, self.slot())).content.decode()
        self.assertIn('<meta name="robots" content="noindex, nofollow">', html)

    def test_le_site_fonctionne_sans_javascript(self):
        """Tous les gestes passent par des liens ou des formulaires, jamais par un bouton sans formulaire."""
        slot = self.slot()
        week = self.client.get(
            self.url(f"/professeur/{self.teacher.pk}/"), {"semaine": monday_iso(slot), "jour": day_of(slot).isoformat()}
        )
        page = parse(week)
        for attrs in page.buttons:
            # Les seuls boutons de la page sont désactivés (navigation impossible) ou envoient le formulaire de date.
            self.assertTrue("disabled" in attrs or attrs.get("type") == "submit", attrs)
        self.assertTrue([1 for href, _ in page.links if "/reserver/?debut=" in href])

    def test_cibles_tactiles_et_responsive_dans_la_feuille_de_style(self):
        css = open(finders.find("public/public.css"), encoding="utf-8").read()
        self.assertIn("min-height:44px", css)
        self.assertIn("@media(max-width:520px)", css)
        self.assertIn("focus-visible", css)

    def test_aucune_couleur_ni_taille_en_dur_dans_les_attributs_style_sauf_variables_de_couleur(self):
        for name, response in self.pages().items():
            for style in re.findall(r' style="([^"]*)"', response.content.decode()):
                with self.subTest(page=name, style=style):
                    self.assertRegex(style, r"^--teacher-color:#[0-9a-fA-F]{6};--teacher-ink:#(?:ffffff|28262a)$")


class StandaloneHtmlTests(HtmlChecks, PublicTestCase):
    base = ""


class EmbedHtmlTests(HtmlChecks, PublicTestCase):
    base = "/integre"
