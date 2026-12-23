"""Sécurité du contenu et accessibilité des pages de connexion (ENF-04, ENF-07).

Chaque page est rendue puis contrôlée : aucun script ni style en ligne (politique de sécurité du
contenu stricte), un seul titre de niveau 1, un libellé par champ, des erreurs reliées aux champs.
"""

import re
from pathlib import Path

from django.test import Client
from django.urls import reverse

from accounts import services
from accounts.authentication import FIRST_ADMIN_ENROLLMENT_HOURS, open_password_enrollment
from accounts.tests.helpers import NEW_PASSWORD, AccountsTestCase, last_email_link, make_agent, make_invited_user

MODULE_DIR = Path(__file__).resolve().parent.parent


def inline_code_problems(html):
    """Liste des scripts, styles et gestionnaires d'événements en ligne trouvés dans une page."""
    problems = []
    for match in re.finditer(r"<script\b([^>]*)>(.*?)</script>", html, re.S | re.I):
        if "src=" not in match.group(1) or match.group(2).strip():
            problems.append("script en ligne")
    if re.search(r"<style\b", html, re.I):
        problems.append("balise style")
    if re.search(r"\son[a-z]+\s*=", html, re.I):
        problems.append("gestionnaire d'événement en ligne")
    if re.search(r"javascript:", html, re.I):
        problems.append("adresse javascript:")
    return problems


def form_controls(html):
    """(identifiant, type) de chaque champ saisissable de la page (hors champs cachés et boutons)."""
    controls = []
    for tag in re.findall(r"<input\b[^>]*>", html):
        kind = re.search(r'type="([^"]+)"', tag)
        kind = kind.group(1) if kind else "text"
        if kind in {"hidden", "submit", "button"}:
            continue
        identifier = re.search(r'\bid="([^"]+)"', tag)
        controls.append((identifier.group(1) if identifier else None, kind))
    return controls


class PagesTestCase(AccountsTestCase):
    def pages(self):
        """Toutes les pages visibles par un visiteur, avec un contexte réaliste (chargées une fois par test)."""
        if not hasattr(self, "_pages"):
            self._pages = self._load_pages()
        return self._pages

    def _load_pages(self):
        pages = {}
        pages["connexion"] = self.client.get(reverse("accounts:login"))
        pages["connexion avec erreurs"] = Client().post(reverse("accounts:login"), {"email": "", "password": ""})
        pages["connexion refusée"] = Client().post(
            reverse("accounts:login"), {"email": "x@example.invalid", "password": "mauvais"}
        )
        pages["mot de passe oublié"] = self.client.get(reverse("accounts:password_reset_request"))
        pages["mot de passe oublié (erreur)"] = Client().post(
            reverse("accounts:password_reset_request"), {"email": "nimporte"}
        )
        pages["demande envoyée"] = self.client.get(reverse("accounts:password_reset_sent"))
        # Réinitialisation et invitation.
        services.send_password_reset(self.user)
        reset_link = last_email_link(self.user.email)
        pages["nouveau mot de passe"] = Client().get(reset_link)
        pages["nouveau mot de passe (erreurs)"] = Client().post(
            reset_link, {"new_password1": "a", "new_password2": "b"}
        )
        pages["lien invalide"] = Client().get("/gestion/reinitialisation/AAAA/inconnu/")
        invited = make_invited_user()
        services.send_invitation(invited)
        pages["invitation"] = Client().get(last_email_link(invited.email))
        # Double authentification : code, activation.
        verify = Client()
        self.post_password(client=verify)
        pages["code"] = verify.get(reverse("accounts:mfa_verify"))
        pages["code (erreur)"] = verify.post(reverse("accounts:mfa_verify"), {"code": "12"})
        newcomer = make_agent(with_mfa=False)
        open_password_enrollment(newcomer, FIRST_ADMIN_ENROLLMENT_HOURS)  # compte préparé sur le serveur
        setup = Client()
        self.post_password(email=newcomer.email, client=setup)
        pages["activation"] = setup.get(reverse("accounts:mfa_setup"))
        pages["activation (erreur)"] = setup.post(reverse("accounts:mfa_setup"), {"code": "x"})
        # Compte local sans téléphone, après son seul mot de passe : page qui envoie le lien d'activation.
        reset_user = make_agent(with_mfa=False)
        by_mail = Client()
        self.post_password(email=reset_user.email, client=by_mail)
        pages["activation par e-mail"] = by_mail.get(reverse("accounts:mfa_setup"))
        pages["activation par e-mail (envoyé)"] = by_mail.post(reverse("accounts:mfa_setup"), {"action": "envoyer-lien"})
        phone_link = last_email_link(reset_user.email)
        pages["lien d'activation du téléphone"] = Client().get(phone_link)
        pages["lien d'activation du téléphone (erreur)"] = Client().post(phone_link, {"password": "faux"})
        # Changement de mot de passe (espace agents).
        agent = Client()
        self.force_agent_session(agent)
        pages["changement de mot de passe"] = agent.get(reverse("accounts:password_change"))
        pages["changement (erreurs)"] = agent.post(reverse("accounts:password_change"), {"old_password": "x"})
        return pages


class ContentSecurityTests(PagesTestCase):
    def test_aucun_script_ni_style_en_ligne(self):
        for name, response in self.pages().items():
            with self.subTest(page=name):
                self.assertIn(response.status_code, (200, 429))
                self.assertEqual(inline_code_problems(response.content.decode()), [])

    def test_scripts_et_styles_charges_depuis_des_fichiers_statiques(self):
        html = self.client.get(reverse("accounts:login")).content.decode()
        self.assertIn('<link rel="stylesheet" href="/static/accounts/accounts.css">', html)
        self.assertIn('<script src="/static/accounts/accounts.js" defer></script>', html)

    def test_en_tetes_de_securite(self):
        response = self.client.get(reverse("accounts:login"))
        policy = response["Content-Security-Policy"]
        self.assertIn("script-src 'self'", policy)
        self.assertIn("frame-ancestors 'none'", policy)
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertIn("no-store", response["Cache-Control"])

    def test_fichiers_statiques_sans_dependance_externe(self):
        for name in ("accounts.js", "accounts.css"):
            text = (MODULE_DIR / "static" / "accounts" / name).read_text(encoding="utf-8")
            self.assertNotRegex(text, r"https?://")
            self.assertNotIn("eval(", text)
            self.assertNotIn("innerHTML", text)

    def test_pas_de_style_ni_de_script_dans_les_gabarits_du_module(self):
        for template in (MODULE_DIR / "templates" / "accounts").glob("*.html"):
            text = template.read_text(encoding="utf-8")
            with self.subTest(template=template.name):
                self.assertNotRegex(text, r"<style\b")
                self.assertNotRegex(text, r"<script\b(?![^>]*\bsrc=)")
                self.assertNotRegex(text, r"\bon[a-z]+\s*=")
                self.assertNotIn("|safe", text)
                self.assertNotIn("{% autoescape off", text)

    def test_pas_de_filtre_safe_dans_le_code(self):
        # Une seule utilisation de mark_safe, documentée : le SVG du code QR produit par segno.
        text = (MODULE_DIR / "views.py").read_text(encoding="utf-8")
        self.assertEqual(text.count("mark_safe("), 1)


class AccessibilityTests(PagesTestCase):
    def test_un_seul_titre_de_niveau_1_et_hierarchie(self):
        for name, response in self.pages().items():
            html = response.content.decode()
            with self.subTest(page=name):
                self.assertEqual(len(re.findall(r"<h1\b", html)), 1)
                levels = [int(level) for level in re.findall(r"<h([1-6])\b", html)]
                for previous, current in zip(levels, levels[1:]):
                    self.assertLessEqual(current - previous, 1, f"saut de niveau de titre : {levels}")

    def test_langue_titre_et_lien_d_evitement(self):
        for name, response in self.pages().items():
            html = response.content.decode()
            with self.subTest(page=name):
                self.assertIn('<html lang="fr">', html)
                self.assertRegex(html, r"<title>[^<]+</title>")
                self.assertIn('href="#main-content"', html)
                self.assertIn('<main id="main-content"', html)

    def test_chaque_champ_a_un_libelle(self):
        for name, response in self.pages().items():
            html = response.content.decode()
            for identifier, kind in form_controls(html):
                with self.subTest(page=name, champ=identifier):
                    self.assertIsNotNone(identifier, "champ sans identifiant")
                    self.assertRegex(html, r'<label for="%s">[^<]+</label>' % re.escape(identifier))

    def test_saisie_assistee_et_types_de_champs(self):
        html = self.client.get(reverse("accounts:login")).content.decode()
        email = re.search(r'<input[^>]*name="email"[^>]*>', html).group(0)
        password = re.search(r'<input[^>]*name="password"[^>]*>', html).group(0)
        self.assertIn('type="email"', email)
        self.assertIn('autocomplete="username"', email)
        self.assertIn('type="password"', password)
        self.assertIn('autocomplete="current-password"', password)
        for name, page in self.pages().items():
            html = page.content.decode()
            for tag in re.findall(r"<input\b[^>]*>", html):
                if 'name="new_password' in tag:
                    self.assertIn('type="password"', tag, name)
                    self.assertIn('autocomplete="new-password"', tag, name)
                if 'name="code"' in tag:
                    # Le champ « code » de la page de connexion accepte aussi un code de secours (lettres et
                    # chiffres) : pas de clavier numérique imposé (audit du 21/12/2026, AUT-01).
                    if not name.startswith("connexion"):
                        self.assertIn('inputmode="numeric"', tag, name)
                    self.assertIn('autocomplete="one-time-code"', tag, name)

    def test_erreurs_reliees_aux_champs_et_resume_en_tete(self):
        for name in (
            "connexion avec erreurs",
            "mot de passe oublié (erreur)",
            "nouveau mot de passe (erreurs)",
            "code (erreur)",
            "activation (erreur)",
            "changement (erreurs)",
        ):
            html = self.pages()[name].content.decode()
            with self.subTest(page=name):
                self.assertIn('id="error-summary"', html)
                self.assertIn("data-focus-on-load", html)
                self.assertLess(
                    html.index('id="error-summary"'), html.index("novalidate")
                )  # avant le formulaire de saisie
                # Chaque lien du résumé pointe vers un champ existant.
                targets = re.findall(r'<li><a href="#([^"]+)">', html)
                self.assertTrue(targets)
                for target in targets:
                    self.assertIn(f'id="{target}"', html)
                # Chaque champ en erreur est décrit par son message.
                for described in re.findall(r'aria-describedby="([^"]+)"', html):
                    for identifier in described.split():
                        self.assertIn(f'id="{identifier}"', html)
                self.assertIn('aria-invalid="true"', html)

    def test_aide_sur_le_mot_de_passe(self):
        reset = Client().get(last_email_link_after(self))
        html = reset.content.decode()
        self.assertIn("Au moins 12", html)
        self.assertIn("minuscules", html)
        self.assertIn('id="aide-new_password1"', html)
        self.assertIn('aria-describedby="aide-new_password1"', html)

    def test_qr_code_avec_alternative_textuelle(self):
        html = self.pages()["activation"].content.decode()
        self.assertRegex(html, r'role="img"[^>]*aria-label="[^"]+"')
        self.assertRegex(html, r"(?:[A-Z2-7]{4} ){7}[A-Z2-7]{4}")  # la clé en texte, pour qui ne peut pas scanner

    def test_les_pages_de_connexion_ne_sont_pas_indexees(self):
        for name, response in self.pages().items():
            if name in {"changement de mot de passe", "changement (erreurs)"}:
                continue
            with self.subTest(page=name):
                self.assertIn('<meta name="robots" content="noindex, nofollow">', response.content.decode())

    def test_interface_en_francais(self):
        for name, response in self.pages().items():
            html = response.content.decode()
            with self.subTest(page=name):
                self.assertNotRegex(html, r"\b(Login|Password|Sign in|Submit|Invalid)\b")

    def test_ponctuation_francaise(self):
        """Espace insécable avant « : », « ? » et « ! » dans les textes de nos gabarits."""
        for template in (MODULE_DIR / "templates" / "accounts").glob("*.html"):
            text = template.read_text(encoding="utf-8")
            text = re.sub(r"\{% comment %\}.*?\{% endcomment %\}", "", text, flags=re.S)
            text = re.sub(r"\{[{%#].*?[}%#]\}", "", text)
            text = re.sub(r"<[^>]+>", "", text)
            with self.subTest(template=template.name):
                self.assertNotRegex(text, r"[A-Za-zÀ-ÿ0-9] [?!;]")
                self.assertNotRegex(text, r"[A-Za-zÀ-ÿ0-9)] :(?!//)")


def last_email_link_after(case):
    services.send_password_reset(case.user)
    return last_email_link(case.user.email)


class MessagesTests(AccountsTestCase):
    def test_aucun_message_ne_revele_l_existence_d_un_compte(self):
        known = Client().post(reverse("accounts:login"), {"email": self.user.email, "password": "mauvais"})
        unknown = Client().post(reverse("accounts:login"), {"email": "personne@example.invalid", "password": "mauvais"})
        for response in (known, unknown):
            html = response.content.decode()
            self.assertNotRegex(html, r"(?i)(introuvable|inconnu|n.existe pas|aucun compte|désactivé|verrouillé)")

    def test_pas_de_mot_de_passe_dans_les_pages_ni_les_cookies(self):
        response = self.post_password(password=NEW_PASSWORD)
        self.assertNotIn(NEW_PASSWORD, response.content.decode())
        self.assertNotIn(NEW_PASSWORD, str(response.cookies))


class TitleTests(PagesTestCase):
    def test_le_titre_de_la_page_signale_les_erreurs(self):
        pages = self.pages()
        self.assertNotIn("Erreur", re.search(r"<title>(.*?)</title>", pages["connexion"].content.decode()).group(1))
        for name in (
            "connexion avec erreurs",
            "code (erreur)",
            "activation (erreur)",
            "changement (erreurs)",
            "nouveau mot de passe (erreurs)",
            "mot de passe oublié (erreur)",
        ):
            with self.subTest(page=name):
                title = re.search(r"<title>(.*?)</title>", pages[name].content.decode()).group(1)
                self.assertTrue(title.startswith("Erreur\xa0:") or title.startswith("Erreur&nbsp;:"), title)

    def test_titres_distincts(self):
        titles = {}
        for name, response in self.pages().items():
            if "erreur" in name or "refusée" in name:
                continue
            title = re.search(r"<title>(.*?)</title>", response.content.decode()).group(1)
            titles.setdefault(title, []).append(name)
        self.assertTrue(all(len(names) == 1 for names in titles.values()), titles)
