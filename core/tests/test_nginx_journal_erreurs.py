"""Aucun jeton dans le journal d'ERREURS de nginx (chantier F, limite n° 6 de mesures.md).

nginx cite dans ce journal la ligne de requête complète et le « referrer », sans masquage possible. La configuration
(deploy/nginx/) l'évite ainsi :
- refus de la limitation de débit (429) au niveau « notice », sous le niveau « warn » du journal ;
- adresses à jeton servies par des emplacements dont le journal d'erreurs ne garde que le niveau « crit » ;
- même niveau « crit » pour les fichiers statiques et la page de maintenance (servie à la place d'une page à jeton
  quand l'application ne répond pas : un fichier illisible citait la requête d'origine).

Deux niveaux de tests : lecture de la configuration (toujours), puis un VRAI nginx lancé dans un dossier temporaire
avec les fichiers livrés (si nginx est installé, sinon ignorés) : application arrêtée, puis rafale de requêtes.
"""

import base64
import hashlib
import re
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.test import SimpleTestCase
from django.urls import reverse

from core.tests.test_masquage_jetons import AUTH_TOKEN, embed_success_address, token_paths

NGINX_DIR = Path(settings.BASE_DIR) / "deploy" / "nginx"
# Dossiers temporaires de nginx ramenés dans le dossier du test : il tourne ainsi aussi sans être root.
TEMP_DIRS = ("client_body", "proxy", "fastcgi", "uwsgi", "scgi")
NGINX = shutil.which("nginx") or ("/usr/sbin/nginx" if Path("/usr/sbin/nginx").exists() else None)


def locations():
    """(motif, contenu) de chaque emplacement « location ~ » de resco-locations.inc, dans l'ordre du fichier."""
    text = (NGINX_DIR / "resco-locations.inc").read_text(encoding="utf-8")
    found = re.findall(r"^location ~ (\S+) \{\n(.*?)^\}", text, re.M | re.S)
    return [(pattern.strip('"'), body) for pattern, body in found]


def first_regex_location(path):
    """Contenu de l'emplacement « regex » que nginx choisit pour `path` (le premier qui correspond), ou None."""
    for pattern, body in locations():
        if re.search(pattern, path):
            return body
    return None


def token_addresses():
    paths = [(name, path, token) for name, path, token in token_paths()]
    code = "SENTINELLE-CODE-AUTORISATION"
    paths.append(("accounts:oidc_callback", f"{reverse('accounts:oidc_callback')}?code={code}&state=x", code))
    # Fusion E×F×G : page « merci » de la version intégrable (jeton signé dans les paramètres), qui devient « Vérifiez
    # votre boîte e-mail » quand la confirmation par e-mail est exigée.
    paths.append(("embed:success", *embed_success_address()))
    return paths


class ConfigurationTests(SimpleTestCase):
    def test_refus_de_debit_sous_le_niveau_du_journal(self):
        http = (NGINX_DIR / "resco-http.inc").read_text(encoding="utf-8")
        self.assertRegex(http, r"(?m)^limit_req_log_level notice;")
        self.assertRegex(http, r"(?m)^limit_conn_log_level notice;")
        self.assertRegex(
            (NGINX_DIR / "resco-locations.inc").read_text(encoding="utf-8"),
            r"(?m)^error_log\s+/var/log/nginx/resco-error.log warn;",
        )

    def test_chaque_adresse_a_jeton_a_un_journal_d_erreurs_crit(self):
        for name, path, _token in token_addresses():
            with self.subTest(name):
                body = first_regex_location(path)
                self.assertIsNotNone(body, path)
                self.assertIn("error_log /var/log/nginx/resco-error.log crit;", body)
                self.assertIn("limit_req zone=resco_global", body)
                # La page suivante ne reçoit que l'origine comme « referrer » (jamais le jeton).
                self.assertIn('add_header Referrer-Policy "strict-origin" always;', body)
                self.assertIn("proxy_hide_header Referrer-Policy;", body)

    def test_memes_limites_de_debit_qu_avant_pour_les_pages_de_connexion(self):
        for name in ("accounts:ldap_activation", "accounts:oidc_activation"):
            path = reverse(name, kwargs={"uidb64": "MQ", "token": AUTH_TOKEN})
            self.assertIn("limit_req zone=resco_connexion", first_regex_location(path))
        self.assertIn("limit_req zone=resco_connexion", first_regex_location(reverse("accounts:oidc_callback")))

    def test_empreinte_du_style_de_la_page_de_maintenance(self):
        html = (NGINX_DIR / "maintenance.html").read_text(encoding="utf-8")
        style = re.search(r"<style>(.*?)</style>", html, re.S).group(1)
        digest = base64.b64encode(hashlib.sha256(style.encode()).digest()).decode()
        self.assertIn(f"style-src 'sha256-{digest}'", (NGINX_DIR / "resco-locations.inc").read_text(encoding="utf-8"))

    def test_les_autres_pages_gardent_leur_journal(self):
        # L'espace de gestion (/gestion/…) n'en fait plus partie : ses adresses portent les recherches des agents, son
        # journal d'erreurs ne garde que le niveau « crit » (SRV-06, core/tests/test_nginx_durcissement.py).
        for path in ("/rendez-vous/deplacer/", "/rendez-vous/", "/professeur/1/reserver/2026-01-01T10:00/"):
            body = first_regex_location(path)
            self.assertNotIn("crit", body or "")


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@skipUnless(NGINX, "nginx n'est pas installé : configuration vérifiée par lecture seulement")
class VraiNginxTests(SimpleTestCase):
    """Les fichiers livrés, dans un vrai nginx : application injoignable (502), puis refus de débit (429)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dir = Path(tempfile.mkdtemp(prefix="resco-nginx-"))
        cls.dir.chmod(0o755)  # lisible par les processus de nginx (« nobody » quand il est lancé par root)
        cls.addClassCleanup(shutil.rmtree, cls.dir, ignore_errors=True)
        cls.port, app_port = free_port(), free_port()  # personne n'écoute sur app_port : application « arrêtée »
        (cls.dir / "logs").mkdir()
        (cls.dir / "maintenance").mkdir()
        shutil.copy(NGINX_DIR / "maintenance.html", cls.dir / "maintenance" / "maintenance.html")
        shutil.copy(NGINX_DIR / "resco-supervision.inc", cls.dir / "resco-supervision.inc")
        for name in ("resco-http.inc", "resco-locations.inc"):
            text = (NGINX_DIR / name).read_text(encoding="utf-8")
            text = text.replace("/var/log/nginx/", f"{cls.dir}/logs/").replace("127.0.0.1:8000", f"127.0.0.1:{app_port}")
            text = text.replace("/usr/share/nginx/resco", f"{cls.dir}/maintenance")
            text = text.replace("/etc/nginx/snippets/", f"{cls.dir}/")
            (cls.dir / name).write_text(text, encoding="utf-8")
        (cls.dir / "nginx.conf").write_text(
            f"pid {cls.dir}/nginx.pid;\nerror_log {cls.dir}/logs/global-error.log warn;\n"
            "events { worker_connections 64; }\n"
            f"http {{\n  access_log off;\n  include {cls.dir}/resco-http.inc;\n"
            + "".join(f"  {kind}_temp_path {cls.dir}/{kind};\n" for kind in TEMP_DIRS)
            + f"  server {{\n    listen 127.0.0.1:{cls.port};\n    set $resco_proto https;\n"
            + f"    include {cls.dir}/resco-locations.inc;\n  }}\n}}\n",
            encoding="utf-8",
        )
        command = [NGINX, "-p", str(cls.dir), "-c", str(cls.dir / "nginx.conf")]
        check = subprocess.run([*command, "-t"], capture_output=True, text=True)  # noqa: S603 (nginx du système, arguments fixes)
        assert check.returncode == 0, check.stderr
        subprocess.run(command, check=True, capture_output=True)  # noqa: S603 (idem)
        cls.addClassCleanup(subprocess.run, [*command, "-s", "stop"], capture_output=True)
        for _ in range(50):
            if (cls.dir / "nginx.pid").exists():
                break
            time.sleep(0.1)

    def response(self, path, method="GET"):
        """(statut, en-têtes, corps) de la réponse de nginx."""
        data = b"x=1" if method == "POST" else None
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310 (nginx de test local)
                return response.status, response.headers, response.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, error.headers, error.read().decode()

    def test_reponses_de_nginx_avec_politique_de_securite(self):
        # Page de maintenance (application arrêtée) et refus de débit : produites par nginx, pas par l'application.
        status, headers, body = self.response("/a-propos")
        self.assertEqual(status, 503)
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertIn("Maintenance en cours", body)
        statuses = [self.response("/gestion/connexion", method="POST") for _ in range(30)]  # réserve de 20
        refused = [entry for entry in statuses if entry[0] == 429]
        self.assertTrue(refused)
        _status, headers, body = refused[0]
        self.assertEqual(headers["Content-Security-Policy"].split(";")[0], "default-src 'none'")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("Trop de requêtes", body)

    def request(self, path, method="GET", referer=None):
        headers = {"Referer": referer} if referer else {}
        data = b"x=1" if method == "POST" else None
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310 (nginx de test local)
                return response.status
        except urllib.error.HTTPError as error:
            return error.code

    def logs(self, name):
        path = self.dir / "logs" / name
        return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""

    def test_application_arretee_aucun_jeton_mais_les_pannes_restent_visibles(self):
        for _name, path, _token in token_addresses():
            self.assertEqual(self.request(path), 503, path)  # page de maintenance
        self.assertEqual(self.request("/a-propos"), 503)
        self.assertEqual(self.request("/static/absent.css", referer=f"http://x/rendez-vous/{'A' * 43}/"), 404)
        self.assertIn("/a-propos", self.logs("resco-error.log"))
        time.sleep(0.2)
        errors, access = self.logs("resco-error.log"), self.logs("resco-access.log")
        for _name, path, token in token_addresses():
            self.assertNotIn(token, errors)
            self.assertNotIn(token, access)
        self.assertNotIn("A" * 43, errors)
        # Une panne de l'application reste visible : dans le journal d'erreurs pour une page sans jeton, et dans le
        # journal d'accès (503, jeton masqué) pour les autres.
        self.assertIn("/a-propos", errors)
        self.assertIn("connect() failed", errors)
        self.assertRegex(access, r'"GET /rendez-vous/\*\*\*/ HTTP/1.1" 503')

    def test_page_de_maintenance_illisible_sans_jeton_au_journal(self):
        page = self.dir / "maintenance" / "maintenance.html"
        page.chmod(0o000)
        self.addCleanup(page.chmod, 0o644)
        self.assertIn(self.request(f"/rendez-vous/{'M' * 43}/"), (403, 404, 500, 503))
        time.sleep(0.2)
        self.assertNotIn("M" * 43, self.logs("resco-error.log") + self.logs("global-error.log"))

    def big_post(self, path, size=1_200_000):
        """(statut, en-têtes, corps) d'un envoi trop gros pour nginx (plus de 1 Mo)."""
        boundary = "frontiere"
        body = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"fichier\"; filename=\"liste.txt\"\r\n"
            "Content-Type: text/plain\r\n\r\n"
        ).encode() + b"exemple.invalid\n" * (size // 16) + f"\r\n--{boundary}--\r\n".encode()
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=body,
            method="POST",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310 (nginx de test local)
                return response.status, response.headers, response.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, error.headers, error.read().decode()
        except (ConnectionResetError, BrokenPipeError, urllib.error.URLError) as error:
            self.skipTest(f"nginx a fermé la connexion avant la fin de l'envoi ({error})")

    def test_fichier_trop_gros_page_francaise(self):
        # Constat securite-exploitation#14 : page anglaise de nginx, sans lien ni en-têtes de sécurité.
        status, headers, body = self.big_post("/gestion/administration/liste-de-blocage/importer")
        self.assertEqual(status, 413)
        self.assertIn("Fichier trop gros", body)
        self.assertIn('href="/gestion/"', body)
        self.assertNotIn("nginx", body)
        self.assertEqual(headers["Content-Security-Policy"].split(";")[0], "default-src 'none'")
        self.assertIn("style-src 'sha256-", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertTrue(headers["Content-Type"].startswith("text/html"))

    def test_fichier_trop_gros_sur_une_adresse_a_jeton_sans_jeton_au_journal(self):
        status, _headers, _body = self.big_post(f"/rendez-vous/{'G' * 43}/")
        self.assertEqual(status, 413)
        time.sleep(0.2)
        self.assertNotIn("G" * 43, self.logs("resco-error.log") + self.logs("global-error.log"))

    def test_refus_de_debit_sans_jeton_au_journal(self):
        path = reverse("accounts:ldap_activation", kwargs={"uidb64": "MQ", "token": "SENTINELLE-JETON-429"})
        statuses = [self.request(path, method="POST") for _ in range(30)]  # réserve de 20
        self.assertIn(429, statuses)
        time.sleep(0.2)
        self.assertNotIn("SENTINELLE-JETON-429", self.logs("resco-error.log"))
        self.assertNotIn("SENTINELLE-JETON-429", self.logs("global-error.log"))
        self.assertIn('/gestion/connexion-annuaire/activation/***/***/ HTTP/1.1" 429', self.logs("resco-access.log"))

    def test_security_txt_servi_seulement_une_fois_ecrit(self):
        # CHA-06 : fichier du site (/etc/nginx/snippets/resco-security.txt, ici dans le dossier de test), écrit par
        # l'assistant. Pas encore écrit : 404, sans ligne au journal d'erreurs ; écrit : servi tel quel, en texte.
        target = self.dir / "resco-security.txt"
        target.unlink(missing_ok=True)
        status, _headers, _body = self.response("/.well-known/security.txt")
        self.assertEqual(status, 404)
        time.sleep(0.2)
        self.assertNotIn("security.txt", self.logs("resco-error.log"))
        target.write_text("Contact: mailto:rssi@ville.invalid\nExpires: 2027-06-30T23:59:59+02:00\n", encoding="utf-8")
        target.chmod(0o644)
        self.addCleanup(target.unlink, missing_ok=True)
        status, headers, body = self.response("/.well-known/security.txt")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "text/plain; charset=utf-8")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("Contact: mailto:rssi@ville.invalid", body)
