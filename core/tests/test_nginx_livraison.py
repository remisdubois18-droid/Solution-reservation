"""Fichiers nginx livrés : ce que l'installation et la mise à jour peuvent remplacer, et ce qui est montré au public.

- deploy/nginx/modeles-livres.sha256 garde l'empreinte de chaque version livrée des fichiers que scripts/lib/nginx.sh
  remplace : un fichier du serveur identique à l'une d'elles n'a pas été adapté à la main. La version actuelle doit y
  figurer, sinon la prochaine mise à jour prendrait les serveurs à jour pour des serveurs adaptés et ne remplacerait
  plus rien (constat securite-exploitation#4 de l'audit 0.3.4).
- Les réseaux de la supervision vivent dans resco-supervision.inc, fichier du site jamais remplacé.
- Page de maintenance et réponse « fichier trop gros » (413) : servies par nginx au public, en français, sans trace
  interne (constats securite-exploitation#13 et #14).
- Refus des noms inconnus (constat complement-securite#3).
"""

import base64
import hashlib
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

NGINX_DIR = Path(settings.BASE_DIR) / "deploy" / "nginx"
# Modèles du fichier du site (resco.conf, resco-frontal.conf) : remplacés eux aussi depuis SRV-13 (scripts/lib/nginx.sh).
REPLACED_FILES = (
    "resco-http.inc",
    "resco-locations.inc",
    "maintenance.html",
    "resco-noms-inconnus.conf",
    "resco.conf",
    "resco-frontal.conf",
)
# Traces internes interdites dans ce que voit le public : identifiants d'exigences, paragraphes, noms de fichiers.
INTERNAL_TRACES = re.compile(r"\bE?NF-\d|\bEF-\d|§|\.py\b|\.md\b|\.inc\b|deploy/|core/|<!--")


def read(name):
    return (NGINX_DIR / name).read_text(encoding="utf-8")


def style_digest(html):
    style = re.search(r"<style>(.*?)</style>", html, re.S).group(1)
    return base64.b64encode(hashlib.sha256(style.encode()).digest()).decode()


def page_413():
    """Corps de la réponse 413 (chaîne entre apostrophes de « return 413 ») et bloc de l'emplacement @trop_gros."""
    block = re.search(r"^location @trop_gros \{\n(.*?)^';\n\}", read("resco-locations.inc"), re.M | re.S).group(1)
    return block.split("return 413 '", 1)[1], block


class ModelesLivresTests(SimpleTestCase):
    def test_version_actuelle_de_chaque_fichier_dans_la_liste(self):
        listed = set()
        for line in read("modeles-livres.sha256").splitlines():
            if line and not line.startswith("#"):
                digest, name = line.split()[:2]
                self.assertRegex(digest, r"^[0-9a-f]{64}$")
                listed.add((digest, name))
        for name in REPLACED_FILES:
            with self.subTest(name):
                digest = hashlib.sha256((NGINX_DIR / name).read_bytes()).hexdigest()
                self.assertIn(
                    (digest, name), listed, f"ajoutez « {digest}  {name} » à deploy/nginx/modeles-livres.sha256"
                )

    def test_les_versions_deja_livrees_restent_dans_la_liste(self):
        # Version 0.3.0 (archive livrée) : sans ces lignes, les serveurs installés avec elle ne seraient plus mis à jour.
        text = read("modeles-livres.sha256")
        for digest in (
            "0d1019ebee961498eb1db9f5254cf835dd3e41fc46b07da082a04802388d5614",
            "624c6a09010d4fc271d6ec8266dd6d12e8e80af00e910a00866fbd908dca268e",
            "5fc79d7baab07f2e1541a0a063d50b43b0ccc1c820484e846195fcfde15ee38e",
        ):
            self.assertIn(digest, text)
        # Même version, ramenée à la forme comparée (ligne d'exemple de supervision décommentée sur le serveur).
        self.assertIn(
            "02ec5cadf8861b5f7fa2f8ccb47a436c237640e2718027a37e33e39a997b2605  resco-locations.inc~sante-sans-reseaux",
            text,
        )


class SupervisionTests(SimpleTestCase):
    def test_reseaux_de_supervision_dans_un_fichier_a_part(self):
        block = re.search(r"^location = /sante \{\n(.*?)^\}", read("resco-locations.inc"), re.M | re.S).group(1)
        self.assertIn("include /etc/nginx/snippets/resco-supervision.inc;", block)
        self.assertLess(block.index("resco-supervision.inc"), block.index("deny all;"))
        # Aucune autre ligne « allow », même commentée : le modèle est ainsi identique à sa forme ramenée (bloc /sante
        # sans réseau), et la liste « ~sante-sans-reseaux » de modeles-livres.sha256 reste figée.
        self.assertNotRegex(block, r"(?m)^\s*#?\s*allow\s+(?!127\.0\.0\.1;|::1;)")
        # Livré sans aucune autorisation : seul le serveur lui-même lit /sante tant que la DSI n'a rien ajouté.
        self.assertNotRegex(read("resco-supervision.inc"), r"(?m)^\s*allow ")


class PagesPubliquesTests(SimpleTestCase):
    def test_page_de_maintenance_sans_commentaire_ni_trace_interne(self):
        html = read("maintenance.html")
        self.assertNotIn("<!--", html)
        self.assertIsNone(INTERNAL_TRACES.search(html))

    def test_fichier_trop_gros_page_francaise_avec_issue(self):
        locations = read("resco-locations.inc")
        self.assertRegex(locations, r"(?m)^error_page 413 @trop_gros;$")
        html, block = page_413()
        self.assertIn('<html lang="fr">', html)
        self.assertIn("Fichier trop gros", html)
        self.assertIn("1 Mo", html)
        self.assertIn('href="/gestion/"', html)
        self.assertIn('href="/"', html)
        self.assertIsNone(INTERNAL_TRACES.search(html))
        self.assertNotIn("'", html)  # une apostrophe droite fermerait la chaîne de nginx
        # En-têtes de sécurité, et son style autorisé par son empreinte (aucun autre style, aucun script).
        self.assertIn(f"style-src 'sha256-{style_digest(html)}'", block)
        self.assertIn("default-src 'none'", block)
        self.assertIn('add_header X-Content-Type-Options "nosniff" always;', block)
        self.assertIn("error_log /var/log/nginx/resco-error.log crit;", block)


class NomsInconnusTests(SimpleTestCase):
    def test_refus_des_noms_inconnus(self):
        text = read("resco-noms-inconnus.conf")
        self.assertRegex(text, r"(?m)^\s+listen 80 default_server;$")
        self.assertRegex(text, r"(?m)^\s+listen 443 ssl default_server;$")
        self.assertRegex(text, r"(?m)^\s+return 444;$")
        self.assertRegex(text, r"(?m)^\s+ssl_reject_handshake on;$")
        # Le site lui-même n'est jamais le site « par défaut » : seul ce fichier l'est (un seul par port).
        self.assertNotIn("default_server", re.sub(r"(?m)^#.*$", "", read("resco.conf")))
