"""Page « À propos » (version, mention de titularité, contact) et liste des composants tiers."""

import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from core import third_party
from core.models import SiteSettings

REPO = Path(settings.BASE_DIR)


def normalize(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def pinned_requirements():
    pins = {}
    for line in (REPO / "requirements.txt").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([A-Za-z0-9_.-]+)==([^\s\\;]+)", line)
        if match:
            pins[normalize(match.group(1))] = match.group(2)
    return pins


class AboutPageTests(TestCase):
    def get(self, url="/a-propos"):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return response, response.content.decode()

    def test_version_lue_dans_le_fichier_version_et_absente_de_la_page_publique(self):
        """La version n'est plus sur la page publique : elle est dans le pied de page de l'espace agents."""
        version = (REPO / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(settings.RESCO_VERSION, version)
        _, html = self.get()
        self.assertIn("Rendevo", html)
        self.assertNotIn(version, html)
        self.assertNotIn("version&nbsp;", html)

    @override_settings(RESCO_AUTHOR_NAME="", RESCO_LICENSEE_NAME="")
    def test_mention_de_titularite_sans_nom_reste_correcte(self):
        _, html = self.get()
        self.assertIn('<span class="text-nowrap">Rendevo</span> est la propriété de son auteur.</p>', html)
        # Collectivité bénéficiaire non renseignée (Convention pas encore signée) : aucun droit annoncé.
        self.assertNotIn("utilisation gratuit", html)
        # Aucun nom inventé ni champ à remplir laissé visible.
        self.assertNotIn("[NOM", html)
        self.assertNotIn("None", html)

    @override_settings(RESCO_AUTHOR_NAME="Camille <Exemple>", RESCO_LICENSEE_NAME="Ville d'Exemple")
    def test_mention_de_titularite_avec_noms_echappes(self):
        _, html = self.get()
        self.assertIn(
            "propriété de son auteur, Camille &lt;Exemple&gt;&nbsp;; la collectivité qui exploite ce service, "
            "Ville d&#x27;Exemple, dispose d'un droit d'utilisation gratuit.</p>",
            html,
        )
        self.assertNotIn("<Exemple>", html)

    @override_settings(RESCO_AUTHOR_NAME="Camille Exemple", RESCO_LICENSEE_NAME="")
    def test_droit_gratuit_annonce_seulement_avec_la_collectivite(self):
        _, html = self.get()
        self.assertIn("est la propriété de son auteur, Camille Exemple.</p>", html)
        self.assertNotIn("utilisation gratuit", html)

    @override_settings(RESCO_AUTHOR_NAME="", RESCO_LICENSEE_NAME="Ville d'Exemple")
    def test_collectivite_nommee_sans_nom_d_auteur(self):
        _, html = self.get()
        self.assertIn(
            "propriété de son auteur&nbsp;; la collectivité qui exploite ce service, Ville d&#x27;Exemple, dispose "
            "d'un droit d'utilisation gratuit.</p>",
            html,
        )

    def test_contact_du_conservatoire_par_le_composant_commun(self):
        _, html = self.get()
        self.assertIn("Pour toute question sur ce service, adressez-vous directement au conservatoire.", html)
        self.assertNotIn("mailto:", html)
        site = SiteSettings.load()
        site.contact_email = "conservatoire@exemple.invalid"
        site.contact_phone = "04 70 00 00 00"
        site.save()
        _, html = self.get()
        self.assertIn("Pour toute question sur ce service, contactez le conservatoire&nbsp;:", html)
        self.assertIn('<a href="mailto:conservatoire@exemple.invalid">conservatoire@exemple.invalid</a>', html)
        self.assertIn('<a href="tel:0470000000">04 70 00 00 00</a>', html)

    def test_lien_vers_les_composants_tiers(self):
        _, html = self.get()
        self.assertIn('href="/a-propos/composants-tiers"', html)

    def test_lien_dans_le_pied_de_page(self):
        _, html = self.get("/")
        self.assertIn('<a href="/a-propos">À propos</a>', html)

    def test_csp_stricte_ni_script_ni_style_en_ligne(self):
        for url in ("/a-propos", "/a-propos/composants-tiers"):
            response, html = self.get(url)
            self.assertIn("script-src 'self'", response["Content-Security-Policy"])
            self.assertNotRegex(html, r"<script(?![^>]*\bsrc=)")
            self.assertNotIn("<style", html)
            self.assertNotRegex(html, r"\sstyle=")
            self.assertNotRegex(html, r"\son[a-z]+=")

    def test_un_seul_titre_de_niveau_1_et_langue(self):
        for url in ("/a-propos", "/a-propos/composants-tiers"):
            _, html = self.get(url)
            self.assertEqual(html.count("<h1"), 1, url)
            self.assertIn('<html lang="fr">', html)


class VersionDansLEspaceAgentsTests(TestCase):
    """Le numéro de version est déplacé de la page publique « À propos » vers le pied de page de l'espace agents.

    La licence (LICENSE, article 7.1 f) protège les mentions de version « qui figurent dans l'interface » : la mention
    reste dans l'interface, vue de tout agent connecté (lecteur compris), et disparaît de ce que voit le public.
    """

    def setUp(self):
        from core.tests.factories import make_teacher

        self.version = settings.RESCO_VERSION
        self.teacher = make_teacher("Élodie N'Guessan")

    def test_pied_de_page_de_l_espace_agents_pour_chaque_role(self):
        from administration.tests.admin_helpers import login
        from core.models import StaffUser
        from core.tests.factories import make_user

        for role in StaffUser.Role.values:
            with self.subTest(role=role):
                teacher = self.teacher if role == StaffUser.Role.PROFESSOR else None
                client = login(self.client_class(), make_user(role, teacher=teacher))
                response = client.get(reverse("staff:agenda"))
                self.assertEqual(response.status_code, 200)
                html = response.content.decode()
                self.assertIn(f'<span class="footer-version">Rendevo, version&nbsp;{self.version}</span>', html)

    def test_aucune_page_publique_ni_point_de_supervision_ne_donne_la_version(self):
        version = re.escape(self.version)
        for url in (
            "/",
            f"/professeur/{self.teacher.pk}/",
            "/integre/",
            "/a-propos",
            "/a-propos/composants-tiers",
            "/confidentialite",
            "/accessibilite",
            "/page-inexistante",
            "/rendez-vous/" + "x" * 43 + "/",
            "/gestion/connexion",
            "/sante",
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                headers = " ".join(f"{key}: {value}" for key, value in response.headers.items())
                self.assertNotRegex(response.content.decode(), rf"(?<![\d.]){version}(?![\d.])")
                self.assertNotRegex(headers, rf"(?<![\d.]){version}(?![\d.])")
                self.assertNotIn('name="generator"', response.content.decode())


class ThirdPartyPageTests(TestCase):
    def test_tous_les_composants_et_licences_affiches(self):
        html = self.client.get("/a-propos/composants-tiers").content.decode()
        for component in (*third_party.PYTHON_PACKAGES, *third_party.EMBEDDED):
            self.assertIn(component.name.replace("'", "&#x27;"), html)
        self.assertIn('href="https://spdx.org/licenses/LGPL-3.0-only.html"', html)
        # Licence au choix (implémentation de référence d'Argon2) : les deux identifiants, reliés par « ou ».
        self.assertIn(">CC0-1.0</a> ou <a", html)
        self.assertIn("(au choix)", html)
        self.assertIn("domaine public", html)

    def test_pas_de_versions_des_composants_sur_la_page_publique(self):
        """Les versions exactes de la pile logicielle aideraient un attaquant (comme server_tokens off)."""
        html = self.client.get("/a-propos/composants-tiers").content.decode()
        self.assertNotIn(">Version<", html)
        for component in (*third_party.PYTHON_PACKAGES, *third_party.EMBEDDED):
            if component.version:
                self.assertNotIn(f">{component.version}<", html, component.name)

    def test_tableaux_accessibles(self):
        html = self.client.get("/a-propos/composants-tiers").content.decode()
        self.assertEqual(html.count("<caption"), 2)
        self.assertEqual(html.count('<th scope="col">Licence</th>'), 2)
        # Zone défilante atteignable au clavier et nommée.
        self.assertEqual(html.count('tabindex="0" role="region" aria-labelledby="titre-'), 2)
        ids = re.findall(r'\sid="([^"]+)"', html)
        self.assertEqual(len(ids), len(set(ids)), "identifiants en double")


class ThirdPartyListConsistencyTests(SimpleTestCase):
    """La liste affichée doit suivre requirements.txt et THIRD-PARTY-NOTICES.md."""

    def test_liste_identique_aux_paquets_epingles(self):
        listed = {normalize(c.name): c.version for c in third_party.PYTHON_PACKAGES}
        self.assertEqual(
            listed,
            pinned_requirements(),
            "core/third_party.py ne correspond plus à requirements.txt : mettez à jour la liste des composants "
            "(et THIRD-PARTY-NOTICES.md).",
        )

    def test_pas_de_doublon(self):
        names = [normalize(c.name) for c in third_party.PYTHON_PACKAGES]
        self.assertEqual(len(names), len(set(names)))

    def test_versions_et_licences_identiques_a_third_party_notices(self):
        notices = (REPO / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
        rows = {}
        for line in notices.splitlines():
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if line.startswith("|") and len(cells) >= 4 and re.fullmatch(r"[\w.-]+", cells[0]):
                rows.setdefault(normalize(cells[0]), cells)
        for component in third_party.PYTHON_PACKAGES:
            row = rows.get(normalize(component.name))
            self.assertIsNotNone(row, f"{component.name} absent du tableau de THIRD-PARTY-NOTICES.md")
            self.assertEqual(row[1], component.version, component.name)
            # La licence principale est la première expression entre accents graves de la cellule.
            main_license = re.match(r"`([^`]+)`", row[3])
            self.assertIsNotNone(main_license, component.name)
            self.assertEqual(main_license.group(1), component.license, component.name)

    def test_composants_inclus_identiques_a_third_party_notices(self):
        notices = (REPO / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
        pins = pinned_requirements()
        # Les sections §6 sont écrites pour une version précise de la roue qui contient ces composants :
        # changer la version épinglée oblige à refaire l'inventaire (et donc la liste EMBEDDED).
        for package in ("psycopg-binary", "cffi", "argon2-cffi-bindings"):
            self.assertRegex(
                notices,
                rf"(?m)^### 6\.\d `{re.escape(package)}` {re.escape(pins[package])} ",
                f"THIRD-PARTY-NOTICES.md §6 ne correspond plus à {package}=={pins[package]}",
            )
        for component in third_party.EMBEDDED:
            if component.version:
                self.assertIn(component.version, notices, component.name)
            for spdx_id in component.spdx_ids:
                self.assertIn(spdx_id, notices, component.name)
            self.assertIn(component.holder.split(" ; ")[0].split(",")[0], notices, component.name)

    def test_identifiants_spdx(self):
        by_name = {c.name: c for c in (*third_party.PYTHON_PACKAGES, *third_party.EMBEDDED)}
        self.assertEqual(by_name["Argon2 (implémentation de référence)"].spdx_ids, ["CC0-1.0", "Apache-2.0"])
        self.assertEqual(by_name["Django"].spdx_ids, ["BSD-3-Clause"])
        self.assertEqual(by_name["libselinux"].spdx_ids, [])
        self.assertEqual(by_name["MIT Kerberos 5"].spdx_ids, [])
