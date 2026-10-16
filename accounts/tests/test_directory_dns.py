"""Résolution DNS bornée, prouvée avec un VRAI serveur DNS muet (revue « exploitation réelle »).

Le problème : ldap3 2.9.1 ne borne pas la résolution du nom du contrôleur et, quand le nom ne se résout pas,
appelle getaddrinfo jusqu'à 4 fois par ouverture. Avec des serveurs DNS qui ne répondent plus (et le contrôleur
absent de /etc/hosts), chaque tentative bloquait un processus gunicorn, qui sert aussi les familles : 8 s avec un
serveur DNS muet, 24 s avec trois, 48 s avec une ligne « search », malgré RES_OPTIONS. Le budget de 10 s n'était
pas tenu. Correction : accounts/directory.py résout le nom lui-même, dans un fil abandonné au bout de 3 s au plus
(_resolve_within), AVANT que ldap3 ne le fasse.

Montage du test (rien n'est simulé côté application) :
- trois sockets UDP locaux (127.0.0.211 à 213 par exemple, port 53) reçoivent les requêtes DNS et ne répondent JAMAIS ;
- un processus fils, dans un espace de noms de montage privé (`unshare --mount`), voit un /etc/resolv.conf qui ne
  désigne QUE ces faux serveurs, avec une ligne « search » (le fichier du système n'est pas touché) ;
- le fils utilise le vrai module annuaire, la vraie bibliothèque ldap3 et le vrai résolveur du système, avec la
  valeur de RES_OPTIONS lue dans deploy/systemd/resco.service, et mesure authenticate, lookup et find_entry.

Il faut être root (port 53, montage) sur Linux : sinon le test est ignoré. La même règle est vérifiée partout, sans
réseau, par BoundedResolutionTests (test_directory_corrections.py).
"""

import json
import os
import selectors
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from accounts import directory
from accounts.tests.ldap_helpers import (
    TEST_BASE_DN,
    TEST_SERVICE_DN,
    TEST_SERVICE_PASSWORD,
    TEST_USER_FILTER,
    ca_file_for_tests,
)

# Trois serveurs (le maximum de glibc), pris dans le premier bloc libre (plusieurs suites de tests peuvent tourner
# en même temps sur la machine).
MUTE_SERVER_BLOCKS = [tuple(f"127.0.0.{first + index}" for index in range(3)) for first in range(211, 251, 10)]
HOST = "dc-muet.resco-essai.test"  # absent de /etc/hosts : la résolution passe par le DNS
SEARCH_DOMAIN = "mairie-essai.test"  # ligne « search » : glibc essaie aussi le nom suffixé (deux fois plus long)
CHILD_TIMEOUT = 60  # secondes ; sans la correction, le fils durerait 3 × 48 s

# Programme du processus fils : trois appels réels, chacun après remise à zéro du disjoncteur. Une ligne JSON par
# appel, écrite aussitôt (en cas de délai dépassé, le père sait où le fils en était).
PROBE = """
import json, sys, time
import django
django.setup()
from accounts import directory
external_id = "objectGUID:6f1c0a52-8d4b-4e71-9c3a-2b5d7e9f1a30"
calls = (
    ("authenticate", lambda: directory.authenticate(external_id, "Mot-de-passe-d-essai-1")),
    ("lookup", lambda: directory.lookup("camille.durand@resco.test")),
    ("find_entry", lambda: directory.find_entry(external_id)),
)
print("SONDE-PRETE", flush=True)
for name, call in calls:
    directory.reset_state()
    started = time.monotonic()
    result = call()
    seconds = time.monotonic() - started
    worker = getattr(directory, "_pending_resolution", None)
    print(json.dumps({
        "call": name,
        "seconds": round(seconds, 2),
        "status": result.status,
        "detail": result.detail,
        "counts_as_failure": result.counts_as_failure,
        # Témoin : le résolveur du système est-il TOUJOURS bloqué au moment où l'appel rend la main ?
        "resolver_still_blocked": bool(worker is not None and worker.is_alive()),
    }), flush=True)
"""


def service_res_options():
    """Valeur de RES_OPTIONS dans deploy/systemd/resco.service (conditions réelles du service)."""
    unit = Path(settings.BASE_DIR) / "deploy" / "systemd" / "resco.service"
    for line in unit.read_text(encoding="utf-8").splitlines():
        if line.startswith("Environment=") and "RES_OPTIONS=" in line:
            for word in shlex.split(line.removeprefix("Environment=")):
                if word.startswith("RES_OPTIONS="):
                    return word.removeprefix("RES_OPTIONS=")
    raise AssertionError("RES_OPTIONS absent de deploy/systemd/resco.service")


class MuteDnsServers:
    """Sockets UDP qui lisent chaque requête DNS, la comptent, et ne répondent jamais (ni réponse, ni ICMP)."""

    def __init__(self, addresses):
        self.addresses = addresses
        self.received = 0
        self.sockets = []
        self.stopping = threading.Event()
        self.selector = selectors.DefaultSelector()
        try:
            for address in addresses:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self.sockets.append(sock)
                sock.bind((address, 53))
                sock.setblocking(False)
                self.selector.register(sock, selectors.EVENT_READ)
        except OSError:
            self.close()
            raise
        self.thread = threading.Thread(target=self._serve, name="faux-dns-muet", daemon=True)
        self.thread.start()

    def _serve(self):
        while not self.stopping.is_set():
            for key, _ in self.selector.select(timeout=0.2):
                try:
                    key.fileobj.recvfrom(4096)
                except OSError:
                    continue
                self.received += 1

    def close(self):
        self.stopping.set()
        if getattr(self, "thread", None) is not None:
            self.thread.join(timeout=2)
        for sock in self.sockets:
            sock.close()
        self.selector.close()


class MuteDnsTests(SimpleTestCase):
    def setUp(self):
        super().setUp()
        if not sys.platform.startswith("linux") or os.geteuid() != 0:
            self.skipTest("il faut être root sous Linux (port 53, unshare --mount)")
        if not shutil.which("unshare") or not shutil.which("mount"):
            self.skipTest("unshare ou mount introuvable")
        with open("/etc/hosts", encoding="utf-8", errors="replace") as hosts:
            self.assertNotIn(HOST, hosts.read())
        self.servers, problem = None, ""
        for addresses in MUTE_SERVER_BLOCKS:
            try:
                self.servers = MuteDnsServers(addresses)
                break
            except OSError as error:
                problem = error.strerror
        if self.servers is None:
            self.skipTest(f"faux serveurs DNS impossibles à ouvrir ({problem})")
        self.addCleanup(self.servers.close)
        folder = tempfile.mkdtemp(prefix="resco-dns-muet-")
        self.addCleanup(shutil.rmtree, folder, True)
        self.resolv_conf = Path(folder) / "resolv.conf"
        lines = [f"nameserver {address}" for address in self.servers.addresses] + [f"search {SEARCH_DOMAIN}"]
        self.resolv_conf.write_text("\n".join(lines) + "\n", encoding="ascii")

    def run_probe(self):
        """Lance le fils dans son espace de montage ; renvoie (lignes JSON, code de sortie, erreur)."""
        environment = dict(os.environ)
        environment.update(
            {
                "DJANGO_SETTINGS_MODULE": "resco.settings",
                "RES_OPTIONS": service_res_options(),
                "RESCO_LDAP_URI": f"ldaps://{HOST}:636",
                "RESCO_LDAP_CA_FILE": ca_file_for_tests(),
                "RESCO_LDAP_BIND_DN": TEST_SERVICE_DN,
                "RESCO_LDAP_BIND_PASSWORD": TEST_SERVICE_PASSWORD,
                "RESCO_LDAP_BASE_DN": TEST_BASE_DN,
                "RESCO_LDAP_USER_FILTER": TEST_USER_FILTER,
                "RESCO_LDAP_LOGIN_ATTRIBUTE": "mail",
                "RESCO_LDAP_AD_LOCKOUT_THRESHOLD": "5",
                "RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES": "30",
            }
        )
        # $0 : le resolv.conf d'essai, monté par-dessus /etc/resolv.conf dans l'espace du fils seulement.
        command = [
            "unshare",
            "--mount",
            "--propagation",
            "private",
            "sh",
            "-c",
            'mount --bind "$0" /etc/resolv.conf && exec "$@"',
            str(self.resolv_conf),
            sys.executable,
            "-c",
            PROBE,
        ]
        try:
            done = subprocess.run(  # noqa: S603 (unshare et interpréteur courant, arguments fixes)
                command,
                cwd=settings.BASE_DIR,
                env=environment,
                capture_output=True,
                text=True,
                timeout=CHILD_TIMEOUT,
                stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired as expired:
            output = expired.stdout.decode() if isinstance(expired.stdout, bytes) else (expired.stdout or "")
            self.fail(f"plus de {CHILD_TIMEOUT} s : résolution DNS non bornée. Sortie du fils : {output!r}")
        return done.stdout.splitlines(), done.returncode, done.stderr

    def test_dns_muet_tentative_bornee(self):
        lines, returncode, errors = self.run_probe()
        if "SONDE-PRETE" not in lines:
            self.skipTest(f"espace de montage privé impossible ici : {errors.strip()[-300:]}")
        self.assertEqual(returncode, 0, errors[-2000:])
        if self.servers.received == 0:
            self.skipTest("la résolution du système ne passe pas par /etc/resolv.conf (nsswitch.conf)")
        results = [json.loads(line) for line in lines if line.startswith("{")]
        self.assertEqual([item["call"] for item in results], ["authenticate", "lookup", "find_entry"], results)
        for item in results:
            with self.subTest(item["call"]):
                # Refus « dns » rapide, qui ne compte jamais comme un échec (aucun mot de passe n'est parti).
                self.assertEqual((item["status"], item["detail"]), (directory.UNAVAILABLE, "dns"), item)
                self.assertFalse(item["counts_as_failure"], item)
                # Au plus le délai d'ouverture (3 s), plus une marge : loin des 48 s d'avant la correction, et
                # dans le budget de 10 s d'une tentative.
                self.assertLess(item["seconds"], directory.TIMEOUT + 1.0, item)
                self.assertLess(item["seconds"], directory.ATTEMPT_BUDGET_SECONDS, item)
                # Témoin : quand l'appel rend la main, le résolveur du système est toujours bloqué par le DNS muet
                # (sans le fil abandonné, le processus l'attendrait).
                self.assertTrue(item["resolver_still_blocked"], item)
        self.assertGreater(self.servers.received, 0)  # les requêtes sont bien parties vers les serveurs muets
