"""Durcissement de nginx (audit du 21/12/2026, chantier 11) : SRV-06, SRV-08, SRV-09 et SRV-10.

- SRV-06 : l'espace de gestion (/gestion/…) n'écrit au journal d'erreurs que le niveau « crit » : quand l'application est
  lente ou arrêtée, nginx y citait en clair les recherches des agents (nom d'élève, e-mail) ;
- SRV-08 : « server_tokens off » au niveau « http » : le bloc du port 80 (redirection) ne donne plus la version ;
- SRV-09 : la clé de limitation de débit regroupe TOUTES les adresses IPv6 d'un même /64, y compris quand nginx écrit
  le préfixe sous forme abrégée (« :: ») ;
- SRV-10 : pas de compression des pages de l'application (attaque BREACH), les fichiers statiques restent compressés.

Deux niveaux, comme core/tests/test_nginx_journal_erreurs.py : lecture des fichiers livrés (toujours), puis un VRAI nginx
lancé dans un dossier temporaire avec ces fichiers (si nginx est installé, sinon ignoré).
"""

import gzip
import http.client
import http.server
import ipaddress
import random
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.test import SimpleTestCase

from core.tests.test_nginx_journal_erreurs import NGINX, TEMP_DIRS, free_port

NGINX_DIR = Path(settings.BASE_DIR) / "deploy" / "nginx"
# Adresses IPv4 écrites à la mode IPv6, telles que nginx les écrit (relais à double pile).
ADRESSES_IPV4 = ("::ffff:203.0.113.5", "::ffff:198.51.100.7", "::ffff:10.0.0.1")
GESTION_RECHERCHE = "/gestion/reservations?q=SENTINELLE-ELEVE-DUPONT&email=parent%40exemple.invalid"


def read(name):
    return (NGINX_DIR / name).read_text(encoding="utf-8")


def cle_ip_map():
    """[(expression, valeur)] de la table $resco_cle_ip de resco-http.inc, dans l'ordre (dernier : défaut)."""
    block = re.search(r"^map \$remote_addr \$resco_cle_ip \{\n(.*?)^\}", read("resco-http.inc"), re.M | re.S).group(1)
    rules = []
    for line in block.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        found = re.fullmatch(r'"~(.+)"\s+"?(.+?)"?;', line) or re.fullmatch(r"(default)\s+(\S+);", line)
        assert found, line
        rules.append(found.groups())
    return rules


def cle_simulee(address):
    """Clé que la table de nginx donne pour `address` (écrite comme nginx l'écrit), simulée en Python."""
    for pattern, value in cle_ip_map():
        if pattern == "default":
            return address
        match = re.search(pattern.replace("(?<", "(?P<"), address)
        if match:
            return re.sub(r"\$\{(\w+)\}", lambda m, found=match: found.group(m.group(1)), value)
    raise AssertionError("aucune valeur par défaut")


def cle_attendue(address):
    """Les quatre premiers groupes (préfixe /64) d'une adresse IPv6, sans zéros en tête ; l'adresse IPv4 telle quelle."""
    ip = ipaddress.ip_address(address)
    if ip.version == 4:
        return address
    if ip.ipv4_mapped:  # ::ffff:a.b.c.d : l'adresse IPv4 elle-même, comme si elle était arrivée en IPv4
        return str(ip.ipv4_mapped)
    return ":".join(f"{int(group, 16):x}" for group in ip.exploded.split(":")[:4])


def adresses_ipv6(count=400, seed=20261221):
    """Adresses variées, beaucoup de groupes nuls (dans le préfixe comme dans l'identifiant d'interface)."""
    rng = random.Random(seed)
    choices = (0, 0, 0, 1, 0xDB8, 0xFFFF, 0x2001, 0xA)
    found = {"2001:db8::1", "2001:db8::", "::1", "2001:db8:0:1::", "2001:db8:a:b::", "2a01:e0a:0:0:1:2:3:4"}
    while len(found) < count:
        groups = [rng.choice(choices) if rng.random() < 0.6 else rng.randrange(0x10000) for _ in range(8)]
        groups[0] = groups[0] or 0x2001  # adresse « publique » : premier groupe non nul
        found.add(str(ipaddress.IPv6Address(":".join(f"{g:x}" for g in groups))))
    return sorted(found)


class ConfigurationTests(SimpleTestCase):
    def test_srv08_version_masquee_au_niveau_http(self):
        self.assertRegex(read("resco-http.inc"), r"(?m)^server_tokens off;")

    def test_srv10_pages_non_compressees_statiques_compressees(self):
        locations = read("resco-locations.inc")
        self.assertRegex(locations, r"(?m)^gzip off;")
        static = re.search(r"^location \^~ /static/ \{\n(.*?)^\}", locations, re.M | re.S).group(1)
        self.assertIn("gzip on;", static)

    def test_srv06_espace_de_gestion_journal_crit(self):
        locations = read("resco-locations.inc")
        block = re.search(r"^location /gestion/ \{\n(.*?)^\}", locations, re.M | re.S)
        self.assertIsNotNone(block, "emplacement « location /gestion/ » absent")
        self.assertIn("error_log /var/log/nginx/resco-error.log crit;", block.group(1))
        self.assertIn("limit_req zone=resco_global", block.group(1))
        for exact in ("/gestion", "/couleurs-professeurs.css"):  # sans barre finale ; feuille chargée par l'agenda
            block = re.search(rf"^location = {re.escape(exact)} \{{\n(.*?)^\}}", locations, re.M | re.S)
            self.assertIsNotNone(block, exact)
            self.assertIn("error_log /var/log/nginx/resco-error.log crit;", block.group(1))
        # Préfixe simple (sans « ^~ ») : les emplacements « regex » de la connexion gardent leurs limites de débit.
        self.assertNotRegex(locations, r"location \^~ /gestion/")
        for pattern, body in re.findall(r"^location ~ (\S+) \{\n(.*?)^\}", locations, re.M | re.S):
            if re.search(pattern.strip('"'), "/gestion/connexion"):
                self.assertIn("error_log /var/log/nginx/resco-error.log crit;", body)

    def test_srv09_cle_par_bloc_64(self):
        for address in [*adresses_ipv6(), *ADRESSES_IPV4, "192.0.2.10", "203.0.113.254"]:
            with self.subTest(adresse=address):
                self.assertEqual(cle_simulee(address), cle_attendue(address))

    def test_srv09_ipv4_ecrites_en_ipv6_gardent_chacune_leur_cle(self):
        """Relecture : « ::ffff:a.b.c.d » donnait « 0:0:0:0 » à tous les visiteurs, donc une seule limite pour tous."""
        self.assertEqual(cle_simulee("::ffff:203.0.113.5"), "203.0.113.5")
        self.assertEqual(cle_simulee("::ffff:198.51.100.7"), "198.51.100.7")

    def test_srv09_l_ancienne_table_ne_regroupait_pas(self):
        """Le défaut d'origine : un préfixe écrit avec « :: » donnait une clé par adresse."""
        old = re.compile(r"^(?P<p64>[0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}):")
        keys = {old.match(a).group("p64") if old.match(a) else a for a in ("2001:db8::1", "2001:db8::2")}
        self.assertEqual(len(keys), 2)
        self.assertEqual({cle_simulee(a) for a in ("2001:db8::1", "2001:db8::2")}, {"2001:db8:0:0"})


@skipUnless(NGINX, "nginx n'est pas installé : configuration vérifiée par lecture seulement")
class VraiNginxTests(SimpleTestCase):
    """Les fichiers livrés dans un vrai nginx, avec « gzip on; » au niveau http comme dans le nginx.conf de Debian."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dir = Path(tempfile.mkdtemp(prefix="resco-nginx-durci-"))
        cls.dir.chmod(0o755)
        cls.addClassCleanup(shutil.rmtree, cls.dir, ignore_errors=True)
        cls.port, cls.port80, cls.port_cle, cls.app_port = free_port(), free_port(), free_port(), free_port()
        app_port = cls.app_port  # personne n'y écoute (application « arrêtée »), sauf pendant test_srv10_compression
        for name in ("logs", "maintenance", "static"):
            (cls.dir / name).mkdir()
        shutil.copy(NGINX_DIR / "maintenance.html", cls.dir / "maintenance" / "maintenance.html")
        shutil.copy(NGINX_DIR / "resco-supervision.inc", cls.dir / "resco-supervision.inc")
        (cls.dir / "static" / "app.css").write_text("body { color: #222; }\n" * 200, encoding="utf-8")
        for name in ("resco-http.inc", "resco-locations.inc"):
            text = (
                read(name)
                .replace("/var/log/nginx/", f"{cls.dir}/logs/")
                .replace("127.0.0.1:8000", f"127.0.0.1:{app_port}")
            )
            text = text.replace("/usr/share/nginx/resco", f"{cls.dir}/maintenance").replace(
                "/etc/nginx/snippets/", f"{cls.dir}/"
            )
            text = text.replace("/opt/resco/current/static/", f"{cls.dir}/static/")
            (cls.dir / name).write_text(text, encoding="utf-8")
        # Bloc du port 80 du mode standard (resco.conf) : redirection, sans resco-locations.inc.
        port80 = re.search(r"^server \{\n(.*?)^\}", read("resco.conf"), re.M | re.S).group(1)
        port80 = re.sub(r"(?m)^\s*listen .*\n", "", port80).replace("/var/log/nginx/", f"{cls.dir}/logs/")
        (cls.dir / "nginx.conf").write_text(
            f"pid {cls.dir}/nginx.pid;\nerror_log {cls.dir}/logs/global-error.log warn;\n"
            "events { worker_connections 64; }\n"
            f"http {{\n  access_log off;\n  gzip on;\n  types {{ text/css css; text/html html; }}\n  include {cls.dir}/resco-http.inc;\n"
            + "".join(f"  {kind}_temp_path {cls.dir}/{kind};\n" for kind in TEMP_DIRS)
            + f"  server {{\n    listen 127.0.0.1:{cls.port};\n    set $resco_proto https;\n"
            + f"    include {cls.dir}/resco-locations.inc;\n  }}\n"
            + f"  server {{\n    listen 127.0.0.1:{cls.port80};\n{port80}  }}\n"
            + f"  server {{\n    listen 127.0.0.1:{cls.port_cle};\n    set_real_ip_from 127.0.0.1;\n"
            + '    real_ip_header X-Forwarded-For;\n    location / { return 200 "$resco_cle_ip"; }\n  }\n}\n',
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

    def get(self, port, path, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            connection.request("GET", path, headers={"Host": "reservation.exemple.fr", **(headers or {})})
            response = connection.getresponse()
            return response.status, response.headers, response.read()
        finally:
            connection.close()

    def test_srv08_port_80_sans_version(self):
        status, headers, _body = self.get(self.port80, "/gestion/")
        self.assertEqual(status, 301)
        self.assertEqual(headers["Server"], "nginx")
        status, headers, body = self.get(self.port80, "/%")  # requête refusée par nginx : sa page d'erreur
        self.assertEqual(headers["Server"], "nginx")
        self.assertNotRegex(body.decode(errors="replace"), r"nginx/\d")

    def test_srv10_compression(self):
        class Page(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 (nom imposé par http.server)
                body = b"<!doctype html><title>Page</title>" + b"<p>csrfmiddlewaretoken</p>" * 200
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", self.app_port), Page)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            for path in ("/a-propos", "/gestion/reservations", "/rendez-vous/" + "J" * 43 + "/"):
                with self.subTest(page=path):
                    status, headers, body = self.get(self.port, path, {"Accept-Encoding": "gzip"})
                    self.assertEqual(status, 200)
                    self.assertIsNone(headers["Content-Encoding"])
                    self.assertIn(b"csrfmiddlewaretoken", body)
        finally:
            server.shutdown()
            server.server_close()
        status, headers, body = self.get(self.port, "/static/app.css", {"Accept-Encoding": "gzip"})
        self.assertEqual((status, headers["Content-Encoding"]), (200, "gzip"))
        self.assertIn(b"color", gzip.decompress(body))

    def test_srv06_recherche_des_agents_absente_du_journal_d_erreurs(self):
        status, _headers, _body = self.get(self.port, GESTION_RECHERCHE)
        self.assertEqual(status, 503)
        # Feuille de style chargée par l'agenda : la page de gestion, recherche comprise, en « referrer ».
        referer = {"Referer": "https://reservation.exemple.fr" + GESTION_RECHERCHE}
        self.assertEqual(self.get(self.port, "/couleurs-professeurs.css", referer)[0], 503)
        self.assertEqual(self.get(self.port, "/gestion?q=SENTINELLE-ELEVE-DUPONT")[0], 503)
        self.assertEqual(self.get(self.port, "/a-propos")[0], 503)
        time.sleep(0.2)
        errors = (self.dir / "logs" / "resco-error.log").read_text(encoding="utf-8", errors="replace")
        self.assertNotIn("SENTINELLE-ELEVE-DUPONT", errors)
        self.assertNotIn("exemple.invalid", errors)
        self.assertIn("/a-propos", errors)  # une panne reste visible par les pages publiques
        access = (self.dir / "logs" / "resco-access.log").read_text(encoding="utf-8", errors="replace")
        self.assertIn('"GET /gestion/reservations?*** HTTP/1.1" 503', access)

    def test_srv09_cle_de_vrai_nginx_par_bloc_64(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port_cle, timeout=5)
        self.addCleanup(connection.close)
        for address in [*adresses_ipv6(), *ADRESSES_IPV4, "192.0.2.10"]:
            connection.request("GET", "/", headers={"X-Forwarded-For": address})
            response = connection.getresponse()
            key = response.read().decode()
            with self.subTest(adresse=address):
                self.assertEqual(key, cle_attendue(address))
