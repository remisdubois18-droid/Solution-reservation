"""Tests d'intégration du module annuaire (accounts/directory.py) contre le banc OpenLDAP RÉEL.

Référence : docs/cadrage/05-connexion-annuaire.md, section 15.2 (couche 2 : ce que seul un vrai serveur prouve),
et scripts/banc-ldap/README.md (comptes : scripts/banc-ldap/users.md). Les simulations sans réseau sont dans
test_directory.py et test_directory_ad.py.

Lancement (le banc écoute sur 127.0.0.1, ports 3389 et 3636) :

    scripts/banc-ldap/start.sh            # ./start.sh --reset après une mise à jour des scripts du banc
    RESCO_BANC_REQUIS=1 RESCO_ENV=test .venv/bin/python manage.py test accounts.tests.test_directory_banc

Banc absent : les tests sont IGNORÉS (poste de développement sans slapd), SAUF avec RESCO_BANC_REQUIS=1
(intégration continue) : l'absence du banc est alors un ÉCHEC, car un banc ignoré en silence ne prouve rien.
Les variables LDAP_FIXTURE_ETAT, LDAP_FIXTURE_PORT_LDAP et LDAP_FIXTURE_PORT_LDAPS des scripts sont respectées.

Règles de ce fichier :
- le banc est PARTAGÉ : chaque test le rend dans son état initial (entrées temporaires effacées, compte vverrou
  déverrouillé, compteurs d'échecs d'un agent remis à zéro par une liaison réussie) ;
- ce qui dérangerait les autres utilisateurs du banc (serveur suspendu, mode « permissif », certificat sans SAN)
  se fait sur un SECOND banc, propre à une classe de tests (dossier temporaire, ports libres), lancé par les mêmes
  scripts avec la même autorité de certification ;
- la preuve qu'une liaison n'a PAS eu lieu se lit dans le journal du serveur (slapd.log : chaque liaison y est
  inscrite « BIND dn=... »). Sur le banc partagé, on ne cherche que des DN propres au test (entrées temporaires),
  pour ne jamais confondre avec les liaisons d'un autre utilisateur du banc ;
- les mots de passe ci-dessous sont ceux, PUBLICS, du banc (scripts/banc-ldap/config.sh) : aucun secret réel.
"""

import contextlib
import hashlib
import os
import re
import shutil
import signal
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unicodedata
import unittest
import uuid
import warnings
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings

from accounts import directory
from accounts.tests.helpers import make_agent
from accounts.tests.ldap_helpers import make_ldap_agent
from core.models import SecurityEvent, StaffUser

# ---------------------------------------------------------------------------
# Le banc : emplacement et comptes (scripts/banc-ldap/config.sh et users.md)
# ---------------------------------------------------------------------------

BANC_SCRIPTS = Path(settings.BASE_DIR) / "scripts" / "banc-ldap"
# Intégration continue : un banc absent fait ÉCHOUER les tests au lieu de les faire ignorer.
BANC_REQUIRED = os.environ.get("RESCO_BANC_REQUIS") == "1"

BASE_DN = "dc=resco,dc=test"
PEOPLE_DN = f"ou=people,{BASE_DN}"
AGENTS_GROUP_DN = f"cn=resco-agents,ou=groups,{BASE_DN}"  # groupe d'admission
MUSIC_GROUP_DN = f"cn=resco-musique,ou=groups,{BASE_DN}"  # sous-groupe de resco-agents (compte nimbrique)
SERVICE_DN = f"cn=svc-resco,ou=services,{BASE_DN}"
SERVICE_PASSWORD = "Svc-Resco-Test-1"
ADMIN_DN = f"cn=admin,{BASE_DN}"  # administrateur de l'annuaire du banc : les tests s'en servent pour le modifier
ADMIN_PASSWORD = "Admin-Test-1"
USER_FILTER = f"(&(objectClass=person)(memberOf={AGENTS_GROUP_DN}))"

PASSWORDS = {
    "cdurand": "Camille-Test-2026",
    "elefevre": "Élodie-Été-Çà-2026",
    "pdesactive": "Paul-Test-2026",
    "jmartin1": "Martin1-Test-2026",
    "jmartin2": "Martin2-Test-2026",
    "hgroupe": "Hugo-Test-2026",
    "nimbrique": "Nadia-Test-2026",
    "aadmin": "Aline-Test-2026",
    "vverrou": "Victor-Test-2026",
    # « ² » (U+00B2) et une espace insécable (U+00A0) entre « passe » et « Test » : piège P1 (SASLprep).
    "pspecial": "Mot2\u00b2passe\u00a0Test-2026",
}
MAILS = {
    "cdurand": "camille.durand@resco.test",
    "elefevre": "elodie.lefevre@resco.test",
    "pdesactive": "paul.desactive@resco.test",
    "jmartin1": "jean.martin@resco.test",
    "jmartin2": "jean.martin2@resco.test",
    "hgroupe": "hugo.horsgroupe@resco.test",
    "nimbrique": "nadia.imbriquee@resco.test",
    "aadmin": "aline.admin@resco.test",
    "vverrou": "victor.verrou@resco.test",
    "pspecial": "pascal.special@resco.test",
}
SHARED_MAIL = "agenda.partage@resco.test"  # adresse portée par deux entrées (partage1 et partage2)

# Verrouillage simulé par le banc (ppolicy) : 5 échecs en 5 minutes = compte verrouillé 30 secondes.
BANC_LOCKOUT_THRESHOLD = 5
BANC_LOCKOUT_WINDOW_MINUTES = 5
# Contrôle « relax » d'OpenLDAP (« ldapmodify -e relax » du README) : permet d'effacer les traces de verrouillage.
RELAX_CONTROL = ("1.3.6.1.4.1.4203.666.5.12", True, None)
STARTTLS_OID = "1.3.6.1.4.1.1466.20037"
# Nom qui désigne le banc (comme une ligne de /etc/hosts) mais qui n'est PAS dans son certificat.
OTHER_NAME = "autre-nom.resco.test"
# Certificats recopiés vers un second banc : même autorité, donc même RESCO_LDAP_CA_FILE.
CERT_FILES = ("ca.pem", "faux-ca.pem", "serveur.pem", "serveur.key", "serveur-sans-san.pem", "serveur-sans-san.key")


def agent_dn(uid):
    return f"uid={uid},{PEOPLE_DN}"


def banc_object_guid(uid):
    """Identifiant épinglé d'un agent du banc, calculé SANS réseau : start.sh fabrique son objectGUID avec les 16
    octets de MD5("resco-guid:<uid>"), que l'application lit dans l'ordre d'Active Directory (UUID little-endian)."""
    digest = hashlib.md5(f"resco-guid:{uid}".encode(), usedforsecurity=False).digest()
    return f"objectGUID:{uuid.UUID(bytes_le=digest)}"


@dataclass(frozen=True)
class Banc:
    """Un banc OpenLDAP lancé par scripts/banc-ldap/start.sh : son dossier d'état et ses deux ports."""

    state: Path
    port_ldap: int  # clair + StartTLS
    port_ldaps: int  # TLS dès le premier octet

    @property
    def ca_file(self):
        return str(self.state / "certs" / "ca.pem")

    @property
    def other_ca_file(self):
        """Une autre autorité, qui n'a pas signé le certificat du serveur."""
        return str(self.state / "certs" / "faux-ca.pem")

    @property
    def log_path(self):
        return self.state / "slapd.log"

    def settings(self, starttls=False, host="localhost", **overrides):
        """Réglages de l'annexe A de la conception pour ce banc (override_settings). L'URI désigne le serveur par
        son NOM (piège P9) ; `starttls` choisit ldap:// (StartTLS imposé) au lieu de ldaps://."""
        uri = f"ldap://{host}:{self.port_ldap}" if starttls else f"ldaps://{host}:{self.port_ldaps}"
        values = {
            "RESCO_LDAP_URI": uri,
            "RESCO_LDAP_CA_FILE": self.ca_file,
            "RESCO_LDAP_BIND_DN": SERVICE_DN,
            "RESCO_LDAP_BIND_PASSWORD": SERVICE_PASSWORD,
            "RESCO_LDAP_BASE_DN": PEOPLE_DN,
            "RESCO_LDAP_USER_FILTER": USER_FILTER,
            "RESCO_LDAP_LOGIN_ATTRIBUTE": "mail",
            "RESCO_LDAP_AD_LOCKOUT_THRESHOLD": "0",
            "RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES": "0",
        }
        values.update(overrides)
        return override_settings(**values)


MAIN_BANC = Banc(
    Path(os.environ.get("LDAP_FIXTURE_ETAT") or BANC_SCRIPTS / ".etat"),
    int(os.environ.get("LDAP_FIXTURE_PORT_LDAP") or 3389),
    int(os.environ.get("LDAP_FIXTURE_PORT_LDAPS") or 3636),
)


def main_banc_problem():
    """Pourquoi le banc du dépôt n'est pas utilisable (phrase), ou None s'il tourne."""
    if not Path(MAIN_BANC.ca_file).is_file() or not MAIN_BANC.log_path.is_file():
        return f"banc OpenLDAP absent ({MAIN_BANC.state}), lancer scripts/banc-ldap/start.sh"
    for port in (MAIN_BANC.port_ldap, MAIN_BANC.port_ldaps):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=2).close()
        except OSError:
            return f"banc OpenLDAP arrêté (port {port} fermé), lancer scripts/banc-ldap/start.sh"
    with contextlib.suppress(OSError):
        if (MAIN_BANC.state / "certificat").read_text().strip() == "sans-san":
            return "banc démarré avec le certificat sans SAN, relancer ./stop.sh puis ./start.sh"
    return None


def require_main_banc():
    """Banc absent : test ignoré, ou ÉCHEC avec RESCO_BANC_REQUIS=1."""
    problem = main_banc_problem()
    if problem is None:
        return
    if BANC_REQUIRED:
        raise AssertionError(f"RESCO_BANC_REQUIS=1 et {problem}")
    raise unittest.SkipTest(problem)


# ---------------------------------------------------------------------------
# Connexions de TEST au banc (hors du module) : administrateur, repères du journal
# ---------------------------------------------------------------------------


def ldap3_library():
    """La vraie bibliothèque ldap3, importée par le module lui-même (avertissements de pyasn1 filtrés)."""
    return directory._ldap3()


def open_test_connection(banc, user, password):
    """Connexion LDAPS vérifiée par l'autorité du banc, puis liaison simple. À fermer par l'appelant (unbind).
    `password` en str passe par SASLprep, en octets il part tel quel (piège P1)."""
    ldap3 = ldap3_library()
    tls = ldap3.Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=banc.ca_file)
    server = ldap3.Server(
        "localhost", port=banc.port_ldaps, use_ssl=True, tls=tls, get_info=ldap3.NONE, connect_timeout=5
    )
    conn = ldap3.Connection(server, user=user, password=password, raise_exceptions=False, receive_timeout=5)
    conn.open()
    conn.bind()
    return conn


def bind_code(banc, dn, password):
    """Code de résultat d'une liaison simple faite directement (0 : acceptée, 49 : refusée)."""
    conn = open_test_connection(banc, dn, password)
    try:
        return conn.result["result"]
    finally:
        conn.unbind()


@contextlib.contextmanager
def admin_connection(banc):
    """Connexion de l'administrateur de l'annuaire du banc (pour créer, renommer, supprimer, déverrouiller)."""
    conn = open_test_connection(banc, ADMIN_DN, ADMIN_PASSWORD)
    try:
        if conn.result["result"] != 0:
            raise AssertionError("liaison de l'administrateur du banc refusée")
        yield conn
    finally:
        conn.unbind()


def check_done(conn, *accepted):
    """Vérifie le code de la dernière opération de l'administrateur (0, ou un code toléré)."""
    code = conn.result["result"]
    if code not in (0, *accepted):
        raise AssertionError(f"opération refusée par le banc (code {code}, {conn.result['description']})")
    return code


def entry_attributes(admin, dn, attributes):
    """Valeurs brutes (octets) d'attributs d'une entrée, lues par l'administrateur."""
    admin.search(dn, "(objectClass=*)", ldap3_library().BASE, attributes=attributes)
    check_done(admin)
    return admin.response[0]["raw_attributes"]


class ServerLog:
    """Journal d'un banc (slapd.log, niveau « stats ») à partir de maintenant. Chaque tentative de liaison y est
    inscrite « BIND dn="..." method=128 » ; chaque connexion « ACCEPT from ... »."""

    def __init__(self, banc):
        self.banc = banc
        self.start = banc.log_path.stat().st_size

    def text(self):
        """Ce qui a été écrit depuis la création de ce lecteur. Pour être sûr que le journal est à jour, on fait
        d'abord une liaison REPÈRE (DN unique, refusée) et on attend qu'elle apparaisse : tout ce qui s'est passé
        avant elle est alors écrit. Le texte renvoyé s'arrête avant la connexion du repère."""
        marker = agent_dn(f"repere-{uuid.uuid4().hex}")
        bind_code(self.banc, marker, "repere-sans-importance")
        deadline = time.monotonic() + 5
        while True:
            with open(self.banc.log_path, "rb") as handle:
                handle.seek(self.start)
                text = handle.read().decode("utf-8", "replace")
            position = text.find(f'BIND dn="{marker}"')
            if position >= 0:
                text = text[:position]
                return text[: text.rfind("ACCEPT from")]  # sans la connexion du repère elle-même
            if time.monotonic() > deadline:
                raise AssertionError("le repère n'apparaît pas dans le journal du serveur")
            time.sleep(0.05)

    def binds(self):
        """DN de chaque tentative de liaison, dans l'ordre."""
        return bind_dns(self.text())


def bind_dns(text):
    """DN des tentatives de liaison inscrites dans un extrait du journal du serveur."""
    return re.findall(r'BIND dn="([^"]*)" method=', text)


class TemporaryAgent:
    """Entrée d'agent créée pour UN test (DN et adresse uniques), membre du groupe d'admission, effacée à la fin.
    Sans objectGUID : son identifiant épinglé est donc entryUUID (cas d'OpenLDAP)."""

    def __init__(self, admin):
        self.admin = admin
        self.name = f"t12-{uuid.uuid4().hex[:12]}"
        self.uid = self.name
        self.dn = agent_dn(self.uid)
        self.mail = f"{self.name}@resco.test"
        self.password = "Tempo-Test-2026"
        self.group_values = set()  # DN inscrits dans le groupe (le banc ne les met pas à jour seul)

    def create(self):
        """Crée l'entrée et l'inscrit au groupe (memberOf n'est calculé qu'à la modification du groupe)."""
        ldap3 = ldap3_library()
        attributes = {
            "uid": self.uid,
            "cn": "Agent Temporaire",
            "sn": "Temporaire",
            "displayName": "Agent Temporaire",
            "mail": self.mail,
            "userPassword": self.password,
        }
        self.admin.add(self.dn, ["inetOrgPerson"], attributes)
        check_done(self.admin)
        changes = [(ldap3.MODIFY_ADD, [self.dn])]
        if self.dn in self.group_values:  # entrée recréée : on la retire puis l'inscrit de nouveau, comme la DSI
            changes.insert(0, (ldap3.MODIFY_DELETE, [self.dn]))
        self.admin.modify(AGENTS_GROUP_DN, {"member": changes})
        check_done(self.admin)
        self.group_values.add(self.dn)

    def rename(self):
        """Renomme l'entrée (nouveau DN) et change son adresse : l'identifiant immuable, lui, ne change pas."""
        ldap3 = ldap3_library()
        self.uid = f"{self.name}-renomme"
        self.admin.modify_dn(self.dn, f"uid={self.uid}")
        check_done(self.admin)
        self.dn = agent_dn(self.uid)
        self.mail = f"{self.uid}@resco.test"
        self.admin.modify(self.dn, {"mail": [(ldap3.MODIFY_REPLACE, [self.mail])]})
        check_done(self.admin)

    def delete(self):
        self.admin.delete(self.dn)
        check_done(self.admin)

    def cleanup(self):
        """Efface l'entrée et ses inscriptions au groupe, qu'elles existent encore ou non."""
        ldap3 = ldap3_library()
        self.admin.delete(self.dn)
        check_done(self.admin, 32)  # 32 : déjà supprimée
        for value in self.group_values:
            self.admin.modify(AGENTS_GROUP_DN, {"member": [(ldap3.MODIFY_DELETE, [value])]})
            check_done(self.admin, 16)  # 16 : valeur déjà absente


@contextlib.contextmanager
def temporary_agent(banc):
    """Entrée temporaire (TemporaryAgent), effacée à la sortie même si le test échoue.
    Usage : `agent = self.enterContext(temporary_agent(self.banc))`."""
    with admin_connection(banc) as admin:
        agent = TemporaryAgent(admin)
        try:
            agent.create()
            yield agent
        finally:
            agent.cleanup()


# ---------------------------------------------------------------------------
# Second banc, propre à une classe de tests
# ---------------------------------------------------------------------------


def free_ports(count):
    """Ports TCP libres sur la boucle locale."""
    sockets = [socket.socket() for _ in range(count)]
    try:
        for sock in sockets:
            sock.bind(("127.0.0.1", 0))
        return [sock.getsockname()[1] for sock in sockets]
    finally:
        for sock in sockets:
            sock.close()


class PrivateBanc:
    """Second banc lancé par les scripts du dépôt (dossier temporaire, ports libres) : on peut le suspendre, le
    démarrer en mode « permissif » ou avec le certificat sans SAN sans gêner les autres utilisateurs du banc.
    Il reçoit une copie des certificats du banc du dépôt : même autorité, aucune clé générée."""

    def __init__(self, mode="defaut", cert="normal"):
        port_ldap, port_ldaps = free_ports(2)
        self.banc = Banc(Path(tempfile.mkdtemp(prefix="resco-banc-")), port_ldap, port_ldaps)
        self.env = {
            **os.environ,
            "LDAP_FIXTURE_ETAT": str(self.banc.state),
            "LDAP_FIXTURE_PORT_LDAP": str(port_ldap),
            "LDAP_FIXTURE_PORT_LDAPS": str(port_ldaps),
            "LDAP_FIXTURE_MODE": mode,
            "LDAP_FIXTURE_CERT": cert,
        }
        try:
            (self.banc.state / "certs").mkdir()
            for name in CERT_FILES:
                shutil.copy(MAIN_BANC.state / "certs" / name, self.banc.state / "certs" / name)
            self.run_script("start.sh")
        except BaseException:
            self.stop()
            raise

    def run_script(self, name):
        completed = subprocess.run(  # noqa: S603 (scripts du banc, arguments fixes)
            [str(BANC_SCRIPTS / name)],
            env=self.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if completed.returncode != 0:
            raise AssertionError(f"{name} a échoué ({completed.returncode})\n{completed.stdout}{completed.stderr}")

    @contextlib.contextmanager
    def suspended(self):
        """Serveur figé (kill -STOP) : il accepte encore les connexions (noyau) mais ne répond plus."""
        pid = int((self.banc.state / "slapd.pid").read_text())
        os.kill(pid, signal.SIGSTOP)
        try:
            yield
        finally:
            os.kill(pid, signal.SIGCONT)

    def stop(self):
        with contextlib.suppress(Exception):
            self.run_script("stop.sh")
        shutil.rmtree(self.banc.state, ignore_errors=True)


# ---------------------------------------------------------------------------
# Petits serveurs défaillants (StartTLS refusé ou retiré, TLS 1.1) : ils gardent tout ce qu'ils reçoivent
# ---------------------------------------------------------------------------


def _ber(tag, value):
    """Élément BER court (moins de 128 octets) : étiquette, longueur, valeur."""
    return bytes([tag, len(value)]) + value


def _read_exactly(conn, count):
    data = b""
    while len(data) < count:
        chunk = conn.recv(count - len(data))
        if not chunk:
            raise ValueError("connexion fermée au milieu d'un message")
        data += chunk
    return data


def read_ldap_message(conn):
    """Un message LDAP entier : séquence BER (0x30), longueur (courte ou longue), contenu."""
    header = _read_exactly(conn, 2)
    length = header[1]
    if length & 0x80:
        size = _read_exactly(conn, length & 0x7F)
        header += size
        length = int.from_bytes(size, "big")
    return header + _read_exactly(conn, length)


def extended_response(request, result_code):
    """Réponse « ExtendedResponse » au message `request` (même numéro), avec le code de résultat donné."""
    start = 2 + (request[1] & 0x7F if request[1] & 0x80 else 0)  # le numéro de message suit l'en-tête
    message_id = request[start : start + 2 + request[start + 1]]  # entier BER complet (0x02, longueur, valeur)
    result = _ber(0x0A, bytes([result_code])) + _ber(0x04, b"") + _ber(0x04, b"")  # code, matchedDN, message
    return _ber(0x30, message_id + _ber(0x78, result))


class FaultyServer(threading.Thread):
    """Serveur local (127.0.0.1, port libre) qui joue un serveur LDAP défaillant. `handle(serveur, connexion)`
    décrit sa conduite ; tout ce qu'il reçoit est gardé dans `received`, ce qu'il constate dans `events`."""

    def __init__(self, handle):
        super().__init__(daemon=True)
        self.handle = handle
        self.received = bytearray()
        self.events = []
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.listener.settimeout(0.2)
        self.port = self.listener.getsockname()[1]
        self.stopping = threading.Event()
        self.start()

    def run(self):
        while not self.stopping.is_set():
            try:
                conn, _ = self.listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with conn:
                conn.settimeout(5)
                try:
                    self.handle(self, conn)
                except (OSError, ValueError) as exc:  # ssl.SSLError est un OSError
                    self.events.append(type(exc).__name__)

    def receive_all(self, conn):
        """Garde tout ce qui arrive, jusqu'à la fermeture par le client."""
        while chunk := conn.recv(4096):
            self.received += chunk

    def stop(self):
        self.stopping.set()
        self.join(5)
        self.listener.close()


def refuse_starttls(server, conn):
    """Le serveur refuse StartTLS (code 2, protocolError) : le client doit s'arrêter là."""
    request = read_ldap_message(conn)
    server.received += request
    conn.sendall(extended_response(request, 2))
    server.receive_all(conn)


def strip_starttls(server, conn):
    """Un intermédiaire « retire » le TLS : il accepte StartTLS puis répond en clair à la poignée de main."""
    request = read_ldap_message(conn)
    server.received += request
    conn.sendall(extended_response(request, 0))
    # On attend le début de la poignée de main du client : envoyé plus tôt, le texte en clair pourrait arriver
    # avec la réponse et rester dans la mémoire tampon de ldap3 (le client attendrait alors jusqu'au délai).
    server.received += conn.recv(4096)
    conn.sendall(b"ceci n'est pas du TLS\r\n")
    server.receive_all(conn)


def tls_1_1_context(purpose, banc):
    """Contexte limité à TLS 1.1 (OpenSSL 3 ne l'accepte qu'au niveau de sécurité 0). Lève une erreur si la
    bibliothèque de cette machine ne le permet plus."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)  # TLS 1.1 est déprécié : c'est le sujet du test
        context = ssl.SSLContext(purpose)
        context.minimum_version = ssl.TLSVersion.TLSv1_1
        context.maximum_version = ssl.TLSVersion.TLSv1_1
    context.set_ciphers("DEFAULT:@SECLEVEL=0")
    if purpose == ssl.PROTOCOL_TLS_SERVER:
        context.load_cert_chain(banc.state / "certs" / "serveur.pem", banc.state / "certs" / "serveur.key")
    else:
        context.load_verify_locations(banc.ca_file)
    return context


def serve_tls_1_1(context):
    def handle(server, conn):
        with context.wrap_socket(conn, server_side=True) as tls:
            server.events.append(tls.version())
            server.receive_all(tls)

    return handle


def speaks_tls_1_1(port, banc):
    """Un client réglé pour TLS 1.1 obtient-il bien TLS 1.1 de ce serveur ? (sinon le test ne prouverait rien)"""
    try:
        context = tls_1_1_context(ssl.PROTOCOL_TLS_CLIENT, banc)
        with (
            socket.create_connection(("127.0.0.1", port), timeout=3) as raw,
            context.wrap_socket(raw, server_hostname="localhost") as tls,
        ):
            return tls.version() == "TLSv1.1"
    except (OSError, ValueError):
        return False


@contextlib.contextmanager
def other_name_points_to_the_banc():
    """OTHER_NAME désigne le banc, comme une ligne de /etc/hosts : bon serveur, mais nom absent du certificat."""
    real_getaddrinfo = socket.getaddrinfo

    def resolve(host, *args, **kwargs):
        return real_getaddrinfo("127.0.0.1" if host == OTHER_NAME else host, *args, **kwargs)

    with mock.patch("socket.getaddrinfo", resolve):
        yield


# ---------------------------------------------------------------------------
# Classes de base
# ---------------------------------------------------------------------------


class BancMixin:
    """Banc du dépôt exigé (sinon test ignoré, ou échec avec RESCO_BANC_REQUIS=1), réglages de l'annexe A,
    disjoncteurs du module remis à zéro avant et après chaque test."""

    banc = MAIN_BANC

    @classmethod
    def setUpClass(cls):
        require_main_banc()
        super().setUpClass()

    def setUp(self):
        super().setUp()
        directory.reset_state()
        self.addCleanup(directory.reset_state)
        override = self.banc.settings()
        override.enable()
        self.addCleanup(override.disable)

    def assertRefusedBeforeSending(self, result, status, detail=None):
        """Refus sans que le mot de passe ait pu partir : ne compte pas dans le budget d'échecs."""
        self.assertEqual(result.status, status, result)
        self.assertFalse(result.counts_as_failure, result)
        if detail is not None:
            self.assertEqual(result.detail, detail, result)
        self.assertTrue(directory.is_known_detail(result.detail), result.detail)

    def assertPasswordRefused(self, result):
        """Code 49 de l'annuaire : le mot de passe est parti, l'échec compte (OpenLDAP n'a pas de sous-code)."""
        self.assertEqual(result.status, directory.BAD_CREDENTIALS, result)
        self.assertTrue(result.counts_as_failure, result)
        self.assertEqual(result.detail, "password", result)

    def assertOk(self, result, external_id):
        self.assertEqual(result.status, directory.OK, result)
        self.assertEqual(result.external_id, external_id)
        self.assertFalse(result.counts_as_failure)

    def lookup_id(self, uid):
        """Identifiant épinglé d'un agent du banc, tel que l'administrateur l'obtient au rattachement."""
        result = directory.lookup(MAILS[uid])
        self.assertEqual(result.status, directory.FOUND, result)
        return result.external_id


class BancTestCase(BancMixin, SimpleTestCase):
    """Tests du module seul, contre le banc du dépôt (aucune base de données)."""


class PrivateBancTestCase(BancTestCase):
    """Tests contre un second banc propre à la classe (voir PrivateBanc)."""

    private_mode = "defaut"
    private_cert = "normal"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        private = PrivateBanc(mode=cls.private_mode, cert=cls.private_cert)
        cls.addClassCleanup(private.stop)
        cls.private = private
        cls.banc = private.banc


# ---------------------------------------------------------------------------
# Transport : LDAPS, StartTLS, autorité, nom, TLS 1.1, StartTLS refusé (section 15.2, premier point)
# ---------------------------------------------------------------------------


class TransportTests(BancTestCase):
    def test_ldaps_and_starttls_with_the_dsi_authority(self):
        expected = banc_object_guid("cdurand")
        for starttls in (False, True):
            with self.subTest(starttls=starttls), self.banc.settings(starttls=starttls):
                self.assertEqual(self.lookup_id("cdurand"), expected)
                self.assertOk(directory.authenticate(expected, PASSWORDS["cdurand"]), expected)

    def test_another_authority_is_refused(self):
        other_ca = self.banc.other_ca_file
        for starttls in (False, True):
            with self.subTest(starttls=starttls), self.banc.settings(starttls, RESCO_LDAP_CA_FILE=other_ca):
                directory.reset_state()
                result = directory.authenticate(banc_object_guid("cdurand"), PASSWORDS["cdurand"])
                self.assertRefusedBeforeSending(result, directory.UNAVAILABLE, "tls_unknown_ca")
                directory.reset_state()
                self.assertRefusedBeforeSending(
                    directory.lookup(MAILS["cdurand"]), directory.UNAVAILABLE, "tls_unknown_ca"
                )

    def test_name_absent_from_the_certificate_is_refused(self):
        """Le serveur et l'autorité sont les bons ; seul le nom de l'URI manque dans le SAN du certificat."""
        for starttls in (False, True):
            with (
                self.subTest(starttls=starttls),
                other_name_points_to_the_banc(),
                self.banc.settings(starttls, host=OTHER_NAME),
            ):
                directory.reset_state()
                result = directory.authenticate(banc_object_guid("cdurand"), PASSWORDS["cdurand"])
                self.assertRefusedBeforeSending(result, directory.UNAVAILABLE, "tls_hostname")

    def test_tls_1_1_server_is_refused(self):
        try:
            context = tls_1_1_context(ssl.PROTOCOL_TLS_SERVER, self.banc)
        except (OSError, ValueError):
            self.skipTest("la bibliothèque TLS de cette machine ne sait plus servir TLS 1.1")
        server = FaultyServer(serve_tls_1_1(context))
        self.addCleanup(server.stop)
        if not speaks_tls_1_1(server.port, self.banc):
            self.skipTest("la bibliothèque TLS de cette machine ne sait plus servir TLS 1.1")
        with self.banc.settings(RESCO_LDAP_URI=f"ldaps://localhost:{server.port}"):
            result = directory.authenticate(banc_object_guid("cdurand"), PASSWORDS["cdurand"])
        self.assertRefusedBeforeSending(result, directory.UNAVAILABLE)
        self.assertTrue(result.detail.startswith("tls_"), result.detail)
        server.stop()
        # L'essai de contrôle a obtenu TLS 1.1 ; les poignées de main du module, elles, ont toutes échoué (erreur TLS).
        # Le module peut en tenter plusieurs (une par adresse de « localhost » : leur nombre dépend de /etc/hosts,
        # par exemple dans le conteneur de l'intégration continue) ; aucune ne doit aboutir en TLS 1.1.
        self.assertGreaterEqual(len(server.events), 2, server.events)
        self.assertEqual(server.events[0], "TLSv1.1")
        self.assertNotIn("TLSv1.1", server.events[1:], server.events)
        self.assertEqual(server.received, b"")  # aucune donnée applicative, donc aucun mot de passe

    def test_starttls_refused_or_stripped_sends_no_password(self):
        """StartTLS refusé par le serveur, ou « retiré » par un intermédiaire : ni le DN ni le mot de passe du compte
        de service (envoyés en premier) ni celui de l'agent ne partent ; le serveur ne reçoit que la demande de
        StartTLS (puis, si le TLS est retiré, le début de la poignée de main, qui échoue)."""
        for behaviour in (refuse_starttls, strip_starttls):
            with self.subTest(behaviour.__name__):
                server = FaultyServer(behaviour)
                self.addCleanup(server.stop)
                directory.reset_state()
                with self.banc.settings(RESCO_LDAP_URI=f"ldap://localhost:{server.port}"):
                    result = directory.authenticate(banc_object_guid("cdurand"), PASSWORDS["cdurand"])
                self.assertRefusedBeforeSending(result, directory.UNAVAILABLE, "tls_other")
                server.stop()
                received = bytes(server.received)
                self.assertIn(STARTTLS_OID.encode(), received)
                for secret in (SERVICE_PASSWORD, "svc-resco", PASSWORDS["cdurand"]):
                    self.assertNotIn(secret.encode(), received)


# ---------------------------------------------------------------------------
# Mots de passe tels que le serveur les compare (octets UTF-8, sans normalisation : piège P1)
# ---------------------------------------------------------------------------


class PasswordTests(BancTestCase):
    def test_good_and_wrong_password(self):
        external_id = banc_object_guid("cdurand")
        self.assertPasswordRefused(directory.authenticate(external_id, "Camille-Test-2025"))
        self.assertPasswordRefused(directory.authenticate(external_id, PASSWORDS["cdurand"].lower()))
        # La liaison réussie remet aussi à zéro le compteur d'échecs du banc (état initial rendu).
        self.assertOk(directory.authenticate(external_id, PASSWORDS["cdurand"]), external_id)

    def test_accented_password_is_sent_as_typed(self):
        external_id = self.lookup_id("elefevre")
        decomposed = unicodedata.normalize("NFD", PASSWORDS["elefevre"])  # mêmes lettres, autres octets (Mac)
        self.assertNotEqual(decomposed, PASSWORDS["elefevre"])
        self.assertPasswordRefused(directory.authenticate(external_id, decomposed))
        self.assertOk(directory.authenticate(external_id, PASSWORDS["elefevre"]), external_id)

    def test_superscript_and_no_break_space_end_to_end(self):
        """pspecial (« ² » et espace insécable) : le module envoie les octets exacts et le serveur les accepte ;
        toute transformation est refusée, y compris celle que ferait ldap3 avec un mot de passe str (SASLprep)."""
        external_id = self.lookup_id("pspecial")
        password = PASSWORDS["pspecial"]
        # Le piège est réel sur ce serveur : ldap3 avec un str (SASLprep) est refusé, avec les octets accepté.
        self.assertEqual(bind_code(self.banc, agent_dn("pspecial"), password), 49)
        self.assertEqual(bind_code(self.banc, agent_dn("pspecial"), password.encode("utf-8")), 0)
        for altered in (
            password.replace("\u00b2", "2"),
            password.replace("\u00a0", " "),
            "Mot22passe Test-2026",  # forme produite par SASLprep
        ):
            with self.subTest(altered=altered):
                self.assertPasswordRefused(directory.authenticate(external_id, altered))
        # La liaison réussie remet aussi à zéro le compteur d'échecs du banc (état initial rendu).
        self.assertOk(directory.authenticate(external_id, password), external_id)

    def test_empty_password_never_reaches_the_server(self):
        """Mode « défaut » du banc (le serveur répondrait 53) : rien ne part, aucune liaison dans le journal.
        Le mode « permissif » est essayé sur un second banc (PermissiveServerTests)."""
        agent = self.enterContext(temporary_agent(self.banc))
        external_id = directory.lookup(agent.mail).external_id
        log = ServerLog(self.banc)
        for password in ("", "   ", "\u00a0\t", "avec\x00nul"):
            with self.subTest(password=password):
                result = directory.authenticate(external_id, password)
                self.assertRefusedBeforeSending(result, directory.BAD_CREDENTIALS, "")
        self.assertOk(directory.authenticate(external_id, agent.password), external_id)
        # Une seule liaison de cet agent : celle du bon mot de passe.
        self.assertEqual(log.binds().count(agent.dn), 1)


# ---------------------------------------------------------------------------
# Identifiant immuable : objectGUID, entryUUID, renommage, suppression puis recréation
# ---------------------------------------------------------------------------


class IdentifierTests(BancTestCase):
    def test_object_guid_bytes_read_in_active_directory_order(self):
        """L'objectGUID binaire du serveur donne l'UUID attendu (ordre little-endian d'AD), et c'est lui qui
        retrouve l'entrée à la connexion."""
        external_id = self.lookup_id("cdurand")
        self.assertEqual(external_id, banc_object_guid("cdurand"))
        result = directory.find_entry(external_id)
        self.assertEqual(result.status, directory.FOUND)
        self.assertEqual(result.external_id, external_id)
        self.assertOk(directory.authenticate(external_id, PASSWORDS["cdurand"]), external_id)

    def test_entry_uuid(self):
        with admin_connection(self.banc) as admin:
            raw = entry_attributes(admin, agent_dn("cdurand"), ["entryUUID"])
        entry_uuid = raw["entryUUID"][0].decode("ascii")
        external_id = f"entryUUID:{entry_uuid.lower()}"
        self.assertEqual(directory.find_entry(external_id).status, directory.FOUND)
        # Casse indifférente à l'entrée, forme canonique (minuscules) à la sortie.
        result = directory.authenticate(f"entryUUID:{entry_uuid.upper()}", PASSWORDS["cdurand"])
        self.assertOk(result, external_id)

    def test_unknown_identifier_is_not_found(self):
        for external_id in (f"entryUUID:{uuid.uuid4()}", f"objectGUID:{uuid.uuid4()}"):
            with self.subTest(external_id=external_id):
                self.assertRefusedBeforeSending(directory.find_entry(external_id), directory.NOT_FOUND, "")
                result = directory.authenticate(external_id, PASSWORDS["cdurand"])
                self.assertRefusedBeforeSending(result, directory.NOT_FOUND, "")

    def test_renamed_entry_is_still_found(self):
        agent = self.enterContext(temporary_agent(self.banc))
        first_mail = agent.mail
        external_id = directory.lookup(first_mail).external_id
        self.assertTrue(external_id.startswith("entryUUID:"), external_id)  # pas d'objectGUID sur cette entrée
        agent.rename()
        self.assertEqual(directory.find_entry(external_id).status, directory.FOUND)
        self.assertOk(directory.authenticate(external_id, agent.password), external_id)
        # L'ancienne adresse ne sert plus à rien : seul l'identifiant compte après le rattachement.
        self.assertEqual(directory.lookup(first_mail).status, directory.NOT_FOUND)
        self.assertEqual(directory.lookup(agent.mail).external_id, external_id)

    def test_deleted_then_recreated_entry_is_not_found(self):
        """Une entrée supprimée puis recréée (même DN, même adresse, même groupe, même mot de passe) a un nouvel
        identifiant : l'ancien est introuvable et AUCUNE liaison n'a lieu avec le DN recréé."""
        agent = self.enterContext(temporary_agent(self.banc))
        pinned = directory.lookup(agent.mail).external_id
        agent.delete()
        agent.create()  # recréation par l'administrateur de l'annuaire (cn=admin)
        recreated = directory.lookup(agent.mail)
        self.assertEqual(recreated.status, directory.FOUND)
        self.assertNotEqual(recreated.external_id, pinned)
        log = ServerLog(self.banc)
        self.assertRefusedBeforeSending(directory.find_entry(pinned), directory.NOT_FOUND, "")
        result = directory.authenticate(pinned, agent.password)
        self.assertRefusedBeforeSending(result, directory.NOT_FOUND, "")
        text = log.text()
        self.assertIn(pinned.partition(":")[2], text)  # l'annuaire a bien été interrogé par cet identifiant
        self.assertNotIn(agent.dn, bind_dns(text))


# ---------------------------------------------------------------------------
# Entrées particulières : homonymes, adresse partagée, désactivé, hors groupe, groupe imbriqué, référence
# ---------------------------------------------------------------------------


class EntryCasesTests(BancTestCase):
    def test_shared_mail_is_ambiguous(self):
        result = directory.lookup(SHARED_MAIL)
        self.assertEqual(result.status, directory.AMBIGUOUS)
        self.assertEqual(result.external_id, "")  # jamais de choix arbitraire

    def test_namesakes_get_distinct_identifiers(self):
        """Deux « Jean Martin » : même nom affiché, adresses et identifiants distincts ; le mot de passe de l'un
        ne vaut rien pour l'autre."""
        first, second = directory.lookup(MAILS["jmartin1"]), directory.lookup(MAILS["jmartin2"])
        self.assertEqual((first.status, second.status), (directory.FOUND, directory.FOUND))
        self.assertEqual(first.display_name, "Jean Martin")
        self.assertEqual(second.display_name, "Jean Martin")
        self.assertNotEqual(first.external_id, second.external_id)
        self.assertPasswordRefused(directory.authenticate(first.external_id, PASSWORDS["jmartin2"]))
        self.assertOk(directory.authenticate(second.external_id, PASSWORDS["jmartin2"]), second.external_id)
        self.assertOk(directory.authenticate(first.external_id, PASSWORDS["jmartin1"]), first.external_id)

    def test_display_name_with_accents(self):
        self.assertEqual(directory.lookup(MAILS["elefevre"]).display_name, "Élodie Lefèvre")
        self.assertEqual(directory.lookup(MAILS["pspecial"]).display_name, "Pascal Spécial")

    def test_disabled_entry(self):
        """pdesactive : sans critère d'état dans le filtre, le serveur refuse la liaison (49, l'échec compte) ;
        avec un critère d'état (comme le bit « désactivé » d'AD), l'entrée est introuvable, sans liaison."""
        external_id = self.lookup_id("pdesactive")
        self.assertPasswordRefused(directory.authenticate(external_id, PASSWORDS["pdesactive"]))
        active_only = f"(&(objectClass=person)(memberOf={AGENTS_GROUP_DN})(!(userAccountControl=514)))"
        with self.banc.settings(RESCO_LDAP_USER_FILTER=active_only):
            self.assertEqual(directory.lookup(MAILS["pdesactive"]).status, directory.NOT_FOUND)
            result = directory.authenticate(external_id, PASSWORDS["pdesactive"])
            self.assertRefusedBeforeSending(result, directory.NOT_FOUND, "")
            self.assertEqual(self.lookup_id("cdurand"), banc_object_guid("cdurand"))  # un agent actif, lui, passe

    def test_entry_outside_the_admission_group(self):
        external_id = banc_object_guid("hgroupe")
        self.assertEqual(directory.lookup(MAILS["hgroupe"]).status, directory.NOT_FOUND)
        self.assertRefusedBeforeSending(directory.find_entry(external_id), directory.NOT_FOUND, "")
        result = directory.authenticate(external_id, PASSWORDS["hgroupe"])
        self.assertRefusedBeforeSending(result, directory.NOT_FOUND, "")

    def test_nested_group(self):
        """nimbrique n'est dans resco-agents que par le sous-groupe resco-musique : memberOf ne le montre pas, et
        OpenLDAP ne connaît pas la règle de chaîne d'AD (1.2.840.113556.1.4.1941). Il faut alors nommer le
        sous-groupe dans le filtre."""
        self.assertEqual(directory.lookup(MAILS["nimbrique"]).status, directory.NOT_FOUND)
        chain_rule = f"(&(objectClass=person)(memberOf:1.2.840.113556.1.4.1941:={AGENTS_GROUP_DN}))"
        with self.banc.settings(RESCO_LDAP_USER_FILTER=chain_rule):
            self.assertEqual(directory.lookup(MAILS["nimbrique"]).status, directory.NOT_FOUND)
        both_groups = f"(&(objectClass=person)(|(memberOf={AGENTS_GROUP_DN})(memberOf={MUSIC_GROUP_DN})))"
        with self.banc.settings(RESCO_LDAP_USER_FILTER=both_groups):
            external_id = self.lookup_id("nimbrique")
            self.assertOk(directory.authenticate(external_id, PASSWORDS["nimbrique"]), external_id)

    def test_functional_administrator_is_an_ordinary_entry(self):
        """aadmin est dans resco-admins : l'annuaire ne donne aucun rôle (D7), c'est une entrée comme une autre."""
        external_id = self.lookup_id("aadmin")
        self.assertOk(directory.authenticate(external_id, PASSWORDS["aadmin"]), external_id)

    def test_referral_is_never_followed(self):
        """ou=externe renvoie vers ldap://annuaire-inexistant.invalid : sous la racine, la référence est ignorée ;
        comme base de recherche, c'est une configuration fautive. Jamais ce nom n'est même résolu."""
        external_id = banc_object_guid("cdurand")
        with mock.patch("socket.getaddrinfo", wraps=socket.getaddrinfo) as resolver:
            with self.banc.settings(RESCO_LDAP_BASE_DN=BASE_DN):
                self.assertEqual(self.lookup_id("cdurand"), external_id)
                self.assertOk(directory.authenticate(external_id, PASSWORDS["cdurand"]), external_id)
            with self.banc.settings(RESCO_LDAP_BASE_DN=f"ou=externe,{BASE_DN}"):
                self.assertRefusedBeforeSending(
                    directory.lookup(MAILS["cdurand"]), directory.MISCONFIGURED, "search_10"
                )
                # Disjoncteur d'une heure : plus aucune connexion tant qu'on n'a pas corrigé et redémarré. Il garde
                # le statut de la panne qui l'a ouvert (configuration fautive), pas « indisponible ».
                result = directory.authenticate(external_id, PASSWORDS["cdurand"])
                self.assertRefusedBeforeSending(result, directory.MISCONFIGURED, "breaker")
        resolved = {call.args[0] for call in resolver.call_args_list}
        self.assertIn("localhost", resolved)
        self.assertNotIn("annuaire-inexistant.invalid", resolved)


# ---------------------------------------------------------------------------
# Verrouillage de l'annuaire (compte vverrou : 5 échecs = verrouillé 30 s)
# ---------------------------------------------------------------------------


class DirectoryLockoutTests(BancTestCase):
    def setUp(self):
        super().setUp()
        override = self.banc.settings(
            RESCO_LDAP_AD_LOCKOUT_THRESHOLD=str(BANC_LOCKOUT_THRESHOLD),
            RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES=str(BANC_LOCKOUT_WINDOW_MINUTES),
        )
        override.enable()
        self.addCleanup(override.disable)
        self.unlock()
        self.addCleanup(self.unlock)

    def unlock(self):
        """Efface les traces de verrouillage de vverrou (comme « ldapmodify -e relax » du README)."""
        ldap3 = ldap3_library()
        with admin_connection(self.banc) as admin:
            for attribute in ("pwdFailureTime", "pwdAccountLockedTime"):
                admin.modify(agent_dn("vverrou"), {attribute: [(ldap3.MODIFY_DELETE, [])]}, controls=[RELAX_CONTROL])
                check_done(admin, 16)  # 16 : attribut déjà absent

    def lock_state(self):
        """(nombre d'échecs enregistrés par l'annuaire, compte verrouillé ?)"""
        with admin_connection(self.banc) as admin:
            raw = entry_attributes(admin, agent_dn("vverrou"), ["pwdFailureTime", "pwdAccountLockedTime"])
        return len(raw.get("pwdFailureTime") or []), bool(raw.get("pwdAccountLockedTime"))

    def test_application_budget_stops_before_the_directory_lockout(self):
        """N = lock_policy() mots de passe faux (le budget de l'application) laissent le compte ouvert dans
        l'annuaire : chaque tentative fait UNE seule liaison (aucune relance cachée), et il reste une marge pour
        les autres appareils de l'agent (N ≤ S − 2)."""
        failures, minutes = directory.lock_policy()
        self.assertEqual((failures, minutes), (3, 30))
        self.assertLessEqual(failures, BANC_LOCKOUT_THRESHOLD - 2)
        external_id = self.lookup_id("vverrou")
        for attempt in range(failures):
            self.assertPasswordRefused(directory.authenticate(external_id, f"Faux-{attempt}"))
        self.assertEqual(self.lock_state(), (failures, False))
        # Un échec venu d'un autre appareil de l'agent : toujours pas verrouillé.
        self.assertEqual(bind_code(self.banc, agent_dn("vverrou"), "Faux-telephone"), 49)
        self.assertEqual(self.lock_state(), (failures + 1, False))
        # Le seuil de l'annuaire est bien réel : un échec de plus verrouille, et même le bon mot de passe est
        # alors refusé. C'est ce que le budget de l'application évite.
        self.assertEqual(bind_code(self.banc, agent_dn("vverrou"), "Faux-messagerie"), 49)
        self.assertTrue(self.lock_state()[1])
        self.assertPasswordRefused(directory.authenticate(external_id, PASSWORDS["vverrou"]))
        self.unlock()
        self.assertOk(directory.authenticate(external_id, PASSWORDS["vverrou"]), external_id)


# ---------------------------------------------------------------------------
# Second banc en mode « permissif » : journal propre au test, serveur que l'on peut suspendre
# ---------------------------------------------------------------------------


class PermissiveServerTests(PrivateBancTestCase):
    """Le mode « permissif » imite les serveurs qui ACCEPTENT un DN avec un mot de passe vide, en liaison anonyme
    (Active Directory serait de ceux-là, à confirmer par la DSI ; scripts/banc-ldap/selftest.sh le vérifie sur le
    banc). Ce banc ne sert qu'à cette classe : son journal ne contient que nos échanges."""

    private_mode = "permissif"

    def test_empty_password_never_leaves_even_in_permissive_mode(self):
        external_id = banc_object_guid("cdurand")  # calculé sans réseau
        log = ServerLog(self.banc)
        for password in ("", "   ", "avec\x00nul"):
            with self.subTest(password=password):
                result = directory.authenticate(external_id, password)
                self.assertRefusedBeforeSending(result, directory.BAD_CREDENTIALS, "")
        text = log.text()
        self.assertNotIn("ACCEPT from", text)  # aucune connexion du tout
        self.assertNotIn("BIND dn=", text)

    def test_good_password_makes_exactly_one_agent_bind(self):
        """Témoin de la méthode : une connexion réussie se voit bien dans le journal (service, puis agent)."""
        external_id = banc_object_guid("cdurand")
        log = ServerLog(self.banc)
        self.assertOk(directory.authenticate(external_id, PASSWORDS["cdurand"]), external_id)
        self.assertEqual(log.binds(), [SERVICE_DN, agent_dn("cdurand")])

    def test_unknown_identifier_means_no_agent_bind(self):
        unknown = [f"entryUUID:{uuid.uuid4()}", f"objectGUID:{uuid.uuid4()}"]
        log = ServerLog(self.banc)
        for external_id in unknown:
            result = directory.authenticate(external_id, PASSWORDS["cdurand"])
            self.assertRefusedBeforeSending(result, directory.NOT_FOUND, "")
        text = log.text()
        self.assertEqual(bind_dns(text), [SERVICE_DN, SERVICE_DN])  # le compte de service seulement
        self.assertIn(f"entryUUID={unknown[0].partition(':')[2]}", text)
        self.assertIn("objectGUID=", text)

    def test_failed_tls_means_no_bind_at_all(self):
        """Autorité inconnue, en LDAPS comme après StartTLS : le serveur voit la connexion (et la demande de
        StartTLS) mais aucune liaison, donc aucun mot de passe."""
        other_ca = self.banc.other_ca_file
        for starttls in (False, True):
            with self.subTest(starttls=starttls), self.banc.settings(starttls, RESCO_LDAP_CA_FILE=other_ca):
                directory.reset_state()
                log = ServerLog(self.banc)
                result = directory.authenticate(banc_object_guid("cdurand"), PASSWORDS["cdurand"])
                self.assertRefusedBeforeSending(result, directory.UNAVAILABLE, "tls_unknown_ca")
                text = log.text()
                self.assertIn("ACCEPT from", text)
                self.assertNotIn("BIND dn=", text)
                if starttls:
                    self.assertIn(f"EXT oid={STARTTLS_OID}", text)

    def test_suspended_server_fails_within_the_budget(self):
        """Serveur figé (kill -STOP) : échec « délai dépassé » en quelques secondes, bien avant le budget de 10 s,
        sans que le mot de passe compte ; ensuite le disjoncteur répond aussitôt, sans connexion."""
        external_id = banc_object_guid("cdurand")
        with self.private.suspended():
            for starttls in (False, True):
                with self.subTest(starttls=starttls), self.banc.settings(starttls):
                    directory.reset_state()
                    started = time.monotonic()
                    result = directory.authenticate(external_id, PASSWORDS["cdurand"])
                    self.assertLess(time.monotonic() - started, directory.ATTEMPT_BUDGET_SECONDS)
                    self.assertRefusedBeforeSending(result, directory.UNAVAILABLE, "timeout")
                    started = time.monotonic()
                    result = directory.lookup(MAILS["cdurand"])
                    self.assertLess(time.monotonic() - started, 1)
                    self.assertRefusedBeforeSending(result, directory.UNAVAILABLE, "breaker")
            steps = directory.diagnose()  # ldap_check : l'étape « transport » échoue, rien après
            self.assertEqual((steps[-1].name, steps[-1].level), ("transport", directory.STEP_ERROR))
            self.assertEqual(steps[-1].result.detail, "timeout")
        directory.reset_state()  # serveur relancé : tout refonctionne
        self.assertOk(directory.authenticate(external_id, PASSWORDS["cdurand"]), external_id)


class CertificateWithoutSanTests(PrivateBancTestCase):
    """Second banc qui présente un certificat SANS SAN (CN=localhost seul), signé par la bonne autorité : ldap3 et
    le module ssl de Python l'acceptent (repli sur le CN, piège P17), le module doit le refuser AVANT toute liaison."""

    private_cert = "sans-san"

    def test_refused_before_any_bind(self):
        external_id = banc_object_guid("cdurand")
        for starttls in (False, True):
            with self.subTest(starttls=starttls), self.banc.settings(starttls):
                directory.reset_state()
                log = ServerLog(self.banc)
                result = directory.authenticate(external_id, PASSWORDS["cdurand"])
                self.assertRefusedBeforeSending(result, directory.UNAVAILABLE, "tls_hostname")
                directory.reset_state()
                self.assertRefusedBeforeSending(
                    directory.lookup(MAILS["cdurand"]), directory.UNAVAILABLE, "tls_hostname"
                )
                text = log.text()
                self.assertIn("TLS established", text)  # la chaîne est valide : c'est notre contrôle du SAN qui refuse
                self.assertNotIn("BIND dn=", text)

    def test_ldap_check_explains_the_missing_san(self):
        steps = directory.diagnose()
        self.assertEqual((steps[-1].name, steps[-1].level), ("transport", directory.STEP_ERROR))
        self.assertEqual(steps[-1].result.detail, "tls_hostname")
        self.assertIn("SAN", steps[-1].message)


# ---------------------------------------------------------------------------
# Commande ldap_check contre le banc (section 14), dont --email, --mot-de-passe et --comptes
# ---------------------------------------------------------------------------


class LdapCheckTests(BancMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.admins = [make_agent(role=StaffUser.Role.ADMIN) for _ in range(2)]  # comptes de secours

    def run_check(self, *args, answers=(), password=None):
        """Lance la commande ; renvoie (code de sortie, sortie). `answers` : réponses tapées à la confirmation,
        `password` : saisie sans écho de --mot-de-passe."""
        out = StringIO()
        with (
            mock.patch("builtins.input", side_effect=list(answers)),
            mock.patch("getpass.getpass", return_value=password),
        ):
            try:
                call_command("ldap_check", *args, stdout=out)
                code = 0
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue()

    def test_healthy_banc(self):
        for starttls in (False, True):
            with self.subTest(starttls=starttls), self.banc.settings(starttls):
                steps = directory.diagnose()
                self.assertEqual(
                    [step.name for step in steps if step.level == directory.STEP_OK],
                    ["configuration", "autorite", "resolution", "transport", "compte_service", "recherche", "recette"],
                )
                self.assertEqual([step for step in steps if step.level != directory.STEP_OK], [])
                self.assertEqual(self.run_check()[0], 0)
                self.assertEqual(self.run_check("--silencieux"), (0, ""))  # minuteur : rien à signaler

    def test_email(self):
        external_id = banc_object_guid("cdurand")
        account = make_ldap_agent(email="camille.durand@example.invalid", external_id=external_id)
        code, output = self.run_check("--email", MAILS["cdurand"])
        self.assertEqual(code, 0, output)
        self.assertIn("Camille Durand", output)  # nom affiché, dans le terminal seulement
        self.assertIn(account.email, output)  # compte de l'application relié à cette entrée
        self.assertIn(external_id[:19], output)  # « objectGUID: » et 8 caractères…
        self.assertNotIn(external_id.partition(":")[2], output)  # … jamais l'identifiant entier
        code, output = self.run_check("--email", SHARED_MAIL)
        self.assertEqual(code, 2, output)  # plusieurs entrées : avertissement

    def test_password_of_a_test_account(self):
        with self.assertLogs("resco.security", "INFO"):  # l'essai est inscrit au journal de sécurité
            code, output = self.run_check(
                "--email", MAILS["aadmin"], "--mot-de-passe", answers=["oui"], password=PASSWORDS["aadmin"]
            )
        self.assertEqual(code, 0, output)
        self.assertEqual(SecurityEvent.objects.filter(kind="ldap_check_bind").count(), 1)
        self.assertNotIn(PASSWORDS["aadmin"], output)

    def test_wrong_password_of_a_test_account(self):
        with self.assertLogs("resco.security", "INFO"):
            code, output = self.run_check(
                "--email", MAILS["aadmin"], "--mot-de-passe", answers=["oui"], password="Mauvais-Mot-De-Passe-1"
            )
        self.assertEqual(code, 1, output)
        self.assertNotIn("Mauvais-Mot-De-Passe-1", output)
        # Remet à zéro le compteur d'échecs de l'entrée dans le banc (état initial rendu).
        external_id = self.lookup_id("aadmin")
        self.assertOk(directory.authenticate(external_id, PASSWORDS["aadmin"]), external_id)

    def test_departures_review(self):
        """--comptes : chaque compte annuaire ACTIF est cherché par son identifiant ; ceux dont l'entrée est
        introuvable (hors groupe, supprimée) sont signalés, sans jamais lier un agent."""
        agent = self.enterContext(temporary_agent(self.banc))
        present = make_ldap_agent(email="present@example.invalid", external_id=directory.lookup(agent.mail).external_id)
        outside = make_ldap_agent(email="hors-groupe@example.invalid", external_id=banc_object_guid("hgroupe"))
        gone = make_ldap_agent(email="parti@example.invalid", external_id=f"entryUUID:{uuid.uuid4()}")
        inactive = make_ldap_agent(
            email="inactif@example.invalid", external_id=f"entryUUID:{uuid.uuid4()}", is_active=False
        )
        steps = directory.diagnose(accounts=[present.external_id, outside.external_id, gone.external_id])
        levels = {step.subject: step.level for step in steps if step.name == "compte"}
        self.assertEqual(
            levels,
            {
                present.external_id: directory.STEP_OK,
                outside.external_id: directory.STEP_WARNING,
                gone.external_id: directory.STEP_WARNING,
            },
        )
        log = ServerLog(self.banc)
        code, output = self.run_check("--comptes")
        self.assertEqual(code, 2, output)  # avertissement : des entrées sont introuvables
        for account in (present, outside, gone):
            self.assertIn(account.email, output)
        self.assertNotIn(inactive.email, output)  # un compte désactivé n'est pas vérifié
        for account in (present, outside, gone, inactive):
            self.assertNotIn(account.external_id.partition(":")[2], output)  # jamais l'identifiant entier
        self.assertNotIn(agent.dn, log.binds())  # le compte de service cherche, aucun agent n'est lié
        # Les départs traités (comptes désactivés dans l'application) : tout va bien.
        StaffUser.objects.filter(pk__in=[outside.pk, gone.pk]).update(is_active=False)
        self.assertEqual(self.run_check("--comptes")[0], 0)

    def test_each_failure_is_reported(self):
        """Chaque panne fait échouer la commande (code 1) à la bonne étape, sans aller plus loin."""
        closed_port = free_ports(1)[0]
        cases = (
            ("autorité inconnue", {"RESCO_LDAP_CA_FILE": self.banc.other_ca_file}, "transport", "tls_unknown_ca"),
            ("port fermé", {"RESCO_LDAP_URI": f"ldaps://localhost:{closed_port}"}, "transport", "network"),
            ("nom absent du SAN", {"host": OTHER_NAME}, "transport", "tls_hostname"),
            # Compte de service INCONNU (et non le vrai avec un faux mot de passe) : le compte de service du banc
            # partagé ne doit pas accumuler d'échecs, il serait verrouillé pour tout le monde.
            (
                "compte de service refusé",
                {"RESCO_LDAP_BIND_DN": f"cn=svc-inconnu,ou=services,{BASE_DN}"},
                "compte_service",
                "bind_49",
            ),
            ("base introuvable", {"RESCO_LDAP_BASE_DN": f"ou=inexistante,{BASE_DN}"}, "recherche", None),
            (
                "filtre refusé",
                {"RESCO_LDAP_USER_FILTER": "(&(objectClass=person)(!(objectClass=computer)(cn=x)))"},
                "recherche",
                "filter",
            ),
        )
        for label, overrides, step_name, detail in cases:
            with self.subTest(label), other_name_points_to_the_banc(), self.banc.settings(**overrides):
                steps = directory.diagnose()
                failed = [step for step in steps if step.level == directory.STEP_ERROR]
                self.assertEqual([step.name for step in failed], [step_name], [step.message for step in steps])
                self.assertIs(steps[-1], failed[0])  # rien après l'étape en échec
                if detail is not None:
                    self.assertEqual(failed[0].result.detail, detail)
                code, output = self.run_check("--comptes")
                self.assertEqual(code, 1, output)
