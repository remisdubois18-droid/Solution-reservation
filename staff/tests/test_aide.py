"""Aide intégrée (audit du 21/12/2026, chantier 20, constat UTI-01).

Avant : « Aide » renvoyait le fichier Markdown en texte brut, et seulement aux agents qui entrent dans
l'administration (un professeur recevait « 403 »). Ces tests garantissent :
- une page HTML lisible (sommaire, fiche « L'essentiel en une page ») pour CHAQUE profil, ouverte depuis « Mon compte » ;
- le guide de l'administrateur réservé à qui entre dans l'administration ;
- un HTML sûr : rien de ce qui est écrit en HTML dans un guide ne passe, ni script, ni image, ni lien dangereux ;
- les parties propres à un mode de connexion absent de l'installation (annuaire, Microsoft) retirées ;
- les liens internes des guides (« [§2.6](#26-…) », « guide-professeur.md#… ») menant tous à un titre existant.
"""

import re
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from django.conf import settings
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from administration.tests.admin_helpers import login
from core import guides
from core.models import Profile, StaffUser
from core.tests.factories import make_teacher, make_user

Role = StaffUser.Role
ALL_URLS = {name: f"/gestion/aide/{name}/" for name in guides.GUIDES}
GUIDES_DIR = Path(settings.BASE_DIR) / "docs" / "utilisateur"


def make_dpo():
    account = make_user(Role.READER, contacts="all")
    account.apply_profile(Profile.objects.get(code="dpo"))
    account.save()
    return account


def accounts():
    """Un compte par profil de départ, avec le guide qui est le sien."""
    return {
        "administrateur": (make_user(role=Role.ADMIN, contacts="all"), "administrateur"),
        "gestionnaire": (make_user(role=Role.MANAGER), "gestionnaire"),
        "professeur": (make_user(role=Role.PROFESSOR, teacher=make_teacher("Aide")), "professeur"),
        "lecteur": (make_user(role=Role.READER), "professeur"),
        "dpo": (make_dpo(), "administrateur"),
    }


class AidePourChaqueProfilTests(TestCase):
    def setUp(self):
        guides._render_cached.cache_clear()

    def test_chaque_profil_ouvre_son_guide_depuis_mon_compte(self):
        for profile, (account, own) in accounts().items():
            with self.subTest(profil=profile):
                client = login(Client(), account)
                # « Mon compte » → « Aide », dans l'en-tête de toutes les pages de l'espace agents.
                page = client.get(reverse("staff:my_reminders")).content.decode()
                self.assertIn(f'href="{reverse("staff:help")}"', page)
                response = client.get(reverse("staff:help"))
                self.assertRedirects(response, reverse("staff:guide", kwargs={"name": own}))
                response = client.get(reverse("staff:guide", kwargs={"name": own}))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["Content-Type"], "text/html; charset=utf-8")
                content = response.content.decode()
                self.assertIn('class="guide-essential"', content)
                self.assertIn("L&#x27;essentiel en une page", content)
                self.assertIn('class="guide-toc"', content)
                self.assertIn("(votre guide)", content)
                self.assertNotIn("<!-- connexion:", content)

    def test_le_guide_de_l_administrateur_suit_l_onglet_administration(self):
        professor = login(Client(), make_user(role=Role.PROFESSOR, teacher=make_teacher("Prof")))
        for name in ("professeur", "gestionnaire", "famille"):
            with self.subTest(guide=name):
                self.assertEqual(professor.get(reverse("staff:guide", kwargs={"name": name})).status_code, 200)
        self.assertEqual(professor.get(reverse("staff:guide", kwargs={"name": "administrateur"})).status_code, 404)
        page = professor.get(reverse("staff:guide", kwargs={"name": "professeur"})).content.decode()
        self.assertNotIn(reverse("staff:guide", kwargs={"name": "administrateur"}), page)
        # Les liens d'un guide vers un guide interdit deviennent du texte.
        manager_guide = professor.get(reverse("staff:guide", kwargs={"name": "gestionnaire"})).content.decode()
        self.assertIn(f'href="{reverse("staff:guide", kwargs={"name": "professeur"})}"', manager_guide)

    def test_guide_inconnu(self):
        client = login(Client(), make_user(role=Role.ADMIN))
        self.assertEqual(client.get("/gestion/aide/inconnu/").status_code, 404)
        self.assertEqual(client.get("/gestion/aide/..%2Fsettings/").status_code, 404)
        # Nom bien formé mais hors de la liste fermée : refusé par la vue elle-même.
        self.assertEqual(client.get(reverse("staff:guide", kwargs={"name": "settings"})).status_code, 404)

    def test_aide_reservee_aux_agents_connectes(self):
        response = Client().get(reverse("staff:guide", kwargs={"name": "famille"}))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/gestion/connexion", response["Location"])

    def test_page_conforme_a_la_csp(self):
        client = login(Client(), make_user(role=Role.ADMIN))
        for name in guides.GUIDES:
            with self.subTest(guide=name):
                response = client.get(reverse("staff:guide", kwargs={"name": name}))
                content = response.content.decode()
                self.assertIn("script-src 'self'", response["Content-Security-Policy"])
                self.assertNotRegex(content, r"<script(?![^>]*\bsrc=)")
                self.assertNotIn(" style=", content)
                self.assertNotRegex(content, r" on[a-z]+=")


class RenduSurTests(TestCase):
    """Le HTML écrit dans un guide n'est jamais repris ; seuls les liens sûrs gardent leur adresse."""

    PIEGE = "\n".join(
        [
            "# Titre",
            "",
            "## L'essentiel en une page",
            "",
            "- point <b>gras</b>",
            "",
            "## Partie",
            "",
            "<script>alert(1)</script>",
            "",
            'Texte <img src=x onerror=alert(1)> et <a href="javascript:alert(2)">lien</a>.',
            "",
            "[js](javascript:alert(3)) [vb](vbscript:msgbox) [donnees](data:text/html;base64,PGI+eDwvYj4=)",
            "",
            "![image](https://exemple.invalid/x.png)",
            "",
            "[doc](../exploitation/incident.md) [ext](https://exemple.invalid/page) [ici](#partie) [absent](#nulle-part)",
            "",
            "[autre guide](guide-famille.md#questions-fréquentes)",
            "",
            "| a | b |",
            "|---|---|",
            "| <i>x</i> | `<u>` |",
        ]
    )

    def render(self, text, urls):
        guides._render_cached.cache_clear()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "guide.md"
            path.write_text(text, encoding="utf-8")
            with mock.patch.object(guides, "guide_path", return_value=path):
                result = guides.render("professeur", urls)
        guides._render_cached.cache_clear()
        return result

    def test_html_echappe_et_liens_filtres(self):
        result = self.render(self.PIEGE, {"famille": "/gestion/aide/famille/"})
        html = result.intro_html + result.essential_html + result.body_html
        for forbidden in ("<script", "<img", "<b>", "<i>", "<u>", 'onerror="', "../exploitation"):
            with self.subTest(interdit=forbidden):
                self.assertNotIn(forbidden, html)
        # Seules ces adresses restent dans des liens (l'image coupée devient un simple lien https).
        self.assertEqual(
            set(re.findall(r'href="([^"]*)"', html)),
            {
                "https://exemple.invalid/page",
                "https://exemple.invalid/x.png",
                "#partie",
                "/gestion/aide/famille/#questions-fréquentes",
            },
        )
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertIn("&lt;b&gt;gras&lt;/b&gt;", result.essential_html)
        self.assertIn('<a href="https://exemple.invalid/page" rel="noopener noreferrer">ext</a>', html)
        self.assertIn('<a href="#partie">ici</a>', html)
        self.assertNotIn("nulle-part", html)
        self.assertIn('<a href="/gestion/aide/famille/#questions-fréquentes">autre guide</a>', html)
        self.assertIn('role="region"', html)
        self.assertEqual(result.title, "Titre")
        self.assertEqual(result.toc, ((2, "partie", "Partie"),))

    def test_lien_vers_un_guide_interdit_devient_du_texte(self):
        result = self.render(self.PIEGE, {})
        self.assertNotIn("guide-famille", result.body_html)
        self.assertIn("autre guide", result.body_html)


class ModesDeConnexionTests(TestCase):
    """Parties « annuaire » et « Microsoft » des guides : affichées seulement si l'installation les a mises en service
    (RESCO_LDAP_URI, RESCO_OIDC_ISSUER)."""

    ANNUAIRE = ("1.2 Compte de l'annuaire de la collectivité", "2.2 Avec un compte de l'annuaire")
    MICROSOFT = ("1.3 Compte Microsoft de la collectivité", "2.7 Avec un compte Microsoft")

    def titles(self, name):
        """Titres du sommaire, coupés à la longueur des titres cherchés (« 2.7 Avec un compte Microsoft : … »)."""
        guides._render_cached.cache_clear()
        found = [text for _level, _anchor, text in guides.render(name, ALL_URLS).toc]
        return [
            text[: len(wanted)] for text in found for wanted in (*self.ANNUAIRE, *self.MICROSOFT, "1.1 Compte local")
        ]

    def test_sans_annuaire_ni_microsoft(self):
        with override_settings(RESCO_LDAP_URI="", RESCO_OIDC_ISSUER=""):
            titles = self.titles("professeur")
            admin = guides.render("administrateur", ALL_URLS).body_html
        for title in (*self.ANNUAIRE, *self.MICROSOFT):
            self.assertNotIn(title, titles)
        self.assertIn("1.1 Compte local", titles)
        self.assertIn("1.1 Se connecter pour la première fois", admin)
        self.assertNotIn("Les comptes reliés à l'annuaire", admin)
        self.assertNotIn("Les comptes reliés au compte Microsoft", admin)
        self.assertNotIn("ID d'objet", admin)

    def test_annuaire_seul_comme_a_la_mairie(self):
        with override_settings(RESCO_LDAP_URI="ldap://127.0.0.1:389", RESCO_OIDC_ISSUER=""):
            titles = self.titles("professeur")
        for title in self.ANNUAIRE:
            self.assertIn(title, titles)
        for title in self.MICROSOFT:
            self.assertNotIn(title, titles)

    def test_les_deux(self):
        with override_settings(RESCO_LDAP_URI="ldap://127.0.0.1:389", RESCO_OIDC_ISSUER="https://127.0.0.1/oidc"):
            titles = self.titles("professeur")
        for title in (*self.ANNUAIRE, *self.MICROSOFT):
            self.assertIn(title, titles)

    def test_balises_bien_formees_dans_les_quatre_guides(self):
        for name in guides.GUIDES:
            text = guides.guide_path(name).read_text(encoding="utf-8")
            for enabled in (frozenset(), frozenset(guides.CONNECTION_KINDS)):
                with self.subTest(guide=name, modes=sorted(enabled)):
                    self.assertNotIn("<!--", guides.filter_connections(text, enabled))

    def test_balises_mal_formees_refusees(self):
        for text in (
            "<!-- connexion:annuaire -->\nx",
            "x\n<!-- /connexion:annuaire -->",
            "<!-- connexion:annuaire -->\n<!-- connexion:microsoft -->\n<!-- /connexion:microsoft -->",
            "<!-- connexion:autre -->\nx\n<!-- /connexion:autre -->",
            "ligne <!-- connexion:autre -->",
        ):
            with self.subTest(texte=text), self.assertRaises(guides.GuideFormatError):
                guides.filter_connections(text, frozenset())


class GuidesCompletsTests(TestCase):
    def test_chaque_guide_a_sa_fiche_l_essentiel(self):
        for name in guides.GUIDES:
            with self.subTest(guide=name):
                guides._render_cached.cache_clear()
                rendered = guides.render(name, ALL_URLS)
                self.assertTrue(rendered.essential_html)
                self.assertIn(rendered.essential_title, guides.ESSENTIAL_TITLES)
                self.assertNotIn(rendered.essential_title, [text for _l, _a, text in rendered.toc])

    @override_settings(RESCO_LDAP_URI="ldap://127.0.0.1:389", RESCO_OIDC_ISSUER="https://127.0.0.1/oidc")
    def test_les_liens_internes_des_guides_menent_a_un_titre(self):
        guides._render_cached.cache_clear()
        anchors = {}
        for name in guides.GUIDES:
            rendered = guides.render(name, ALL_URLS)
            anchors[name] = set(
                re.findall(r'\bid="([^"]+)"', rendered.intro_html + rendered.essential_html + rendered.body_html)
            )
        link = re.compile(r"\]\((guide-[a-z]+\.md)?#([^)\s]+)\)")
        for name in guides.GUIDES:
            source = guides.guide_path(name).read_text(encoding="utf-8")
            for filename, anchor in link.findall(source):
                target = next((key for key, (f, _) in guides.GUIDES.items() if f == filename), name)
                with self.subTest(guide=name, lien=f"{filename}#{anchor}"):
                    self.assertIn(anchor, anchors[target])
