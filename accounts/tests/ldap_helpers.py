"""Outils communs aux tests de la connexion par l'annuaire (LDAP / Active Directory).

Référence : docs/cadrage/05-connexion-annuaire.md, section 15. Contenu :
- `ldap_settings()` : réglages RESCO_LDAP_* valides (override_settings), sans aucun vrai serveur ;
- `make_ldap_agent()` : compte agent rattaché à l'annuaire (identifiant épinglé, double authentification activée) ;
- `FakeDirectory` et `fake_ldap()` : un faux annuaire « façon Active Directory » écrit à la main, qui remplace
  ldap3.Tls, ldap3.Server et ldap3.Connection par des ESPIONS : chaque réglage passé à la bibliothèque et chaque
  échange (ouverture, StartTLS, liaison, recherche, fermeture) sont enregistrés. Codes de résultat et
  exceptions paramétrables à chaque étape, sous-codes d'AD, objectGUID binaire, latence simulée (horloge factice).
  Aucun MOCK_SYNC (D22 : il compare les mots de passe sans tenir compte de la casse) ;
- `LdapTestCase`, `LdapSimpleTestCase` (et `LdapTestMixin`) : directory.reset_state() avant et après chaque
  test (les disjoncteurs sont gardés en mémoire par le module), réglages LDAP valides par défaut ;
- `FakeDirectoryTestCase` : idem, avec un faux annuaire déjà branché (self.fake) et un agent (self.entry) ;
- `SENTINEL_PASSWORD` : mot de passe sentinelle des tests de fuite ; `capture_all_logs()` : tout le journal.

Ce fichier ne contient AUCUN secret réel : mots de passe de test inventés, certificat d'une autorité de test
(public, sa clé privée n'a pas été conservée).
"""

import atexit
import contextlib
import itertools
import os
import re
import shutil
import socket
import tempfile
import uuid
from dataclasses import dataclass, field
from unittest import mock

from django.test import SimpleTestCase, TestCase, override_settings

from accounts import directory, totp
from core import timeutils
from core.models import StaffUser

# Mot de passe sentinelle : il ne doit JAMAIS apparaître ailleurs que dans la liaison de l'agent.
SENTINEL_PASSWORD = "SENTINELLE-PW-7F3"
# Mot de passe d'annuaire (inventé) des agents du faux annuaire.
AGENT_PASSWORD = "Mot-de-passe-Annuaire-1"

TEST_HOST = "dc1.resco.test"
TEST_BASE_DN = "OU=Agents,DC=resco,DC=test"
TEST_SERVICE_DN = "CN=svc-resco,OU=Comptes de service,DC=resco,DC=test"
# Faux mot de passe de service (32 caractères permis : lettres, chiffres, - et _).
TEST_SERVICE_PASSWORD = "Faux-Secret-De-Test-Resco-000001"
# Filtre façon Active Directory : personnes, comptes non désactivés, groupe d'admission (groupes imbriqués).
TEST_USER_FILTER = (
    "(&(objectCategory=person)(objectClass=user)(!(userAccountControl:1.2.840.113556.1.4.803:=2))"
    "(memberOf:1.2.840.113556.1.4.1941:=CN=RESCO-Agents,OU=Groupes,DC=resco,DC=test))"
)
# Date d'expiration du certificat présenté par le faux contrôleur (format de ssl.getpeercert()).
TEST_CERT_NOT_AFTER = "Sep 22 08:43:08 2126 GMT"

# Autorité de certification de TEST (« Autorite de test RESCO (fausse) », valable jusqu'en 2126, RSA 2048,
# SKI/AKI présents). Seul le certificat public figure ici : il sert à ce que RESCO_LDAP_CA_FILE désigne un vrai
# fichier PEM lisible. Aucune clé privée n'existe plus.
TEST_CA_PEM = """-----BEGIN CERTIFICATE-----
MIIDRzCCAi+gAwIBAgIUZJ2S3OJi106rEHzLCGWpgyUdesQwDQYJKoZIhvcNAQEL
BQAwKjEoMCYGA1UEAwwfQXV0b3JpdGUgZGUgdGVzdCBSRVNDTyAoZmF1c3NlKTAg
Fw0yNjEwMTYwODQzMDhaGA8yMTI2MDkyMjA4NDMwOFowKjEoMCYGA1UEAwwfQXV0
b3JpdGUgZGUgdGVzdCBSRVNDTyAoZmF1c3NlKTCCASIwDQYJKoZIhvcNAQEBBQAD
ggEPADCCAQoCggEBAKpVhCalINtaACXs/s2vANnDVfvZWevhcWhOhl18keG1pk4q
Bioi83MPuJe89r59uUfwXsoN9v7RfAARuDDjC5nvTwC1FBz14Qb/cbqCHJofDFBj
3wUWURTFCMHQLPUeSkittO9HURh9DupWOeVXUaM5quZE7RZvn5i2nvlytbPUz+Hy
9efKVoGxiKRliR5Hkye3QbVNMjQiE9E2041+eVcZGQ5nY8a7KNwkkRa2zQPB0UYD
hteQmgDXAxR3Vz3n79liK9oMmeo7+4mSqn8Q/zqPCBp/M29d82kh2oii3gNv0qwq
zL5pFM62fncVPzfw+Pp4J8epEWqlpta/Ojf+aXMCAwEAAaNjMGEwDwYDVR0TAQH/
BAUwAwEB/zAOBgNVHQ8BAf8EBAMCAQYwHQYDVR0OBBYEFNqewRAqJ/gqXSF8KH8y
v3SXHJ45MB8GA1UdIwQYMBaAFNqewRAqJ/gqXSF8KH8yv3SXHJ45MA0GCSqGSIb3
DQEBCwUAA4IBAQBRruDj+WYX5t1PtikWjZ7nFYO26JcRG5LwlslfOkCdAKzoROlC
n/L8A0UCqliQLy7Y5i21nXTNym40UEcw9pHEUZSA9OMOOTwDlVsOCvQSb758Y31Z
sCwOKfuIgDfTPb+iHdh4DB3fFATaB65xm2EjfEr3h9qqoacPZN/eVeBuRKeFRLYT
c9X4sDyqRq06Ay0QliQsOb+MZVZ8CylBOwdk1k2U+ZzOuB/dFY0jB/kGjxgqcLiA
X86oL5x1GGNa8UV+ZVTL/OYlZ/CpvjjSaG2zxJSBSlFJrR8CVkOe31xty2V24cLT
nGQIKgPVSjr5I8wlqOgJWJGzWeUWdhm4s8CZ
-----END CERTIFICATE-----
"""

_ca_directory = None
_counter = itertools.count(1)


def ca_file_for_tests():
    """Chemin absolu d'un fichier PEM contenant l'autorité de test (créé une fois par processus, effacé à la fin)."""
    global _ca_directory
    if _ca_directory is None:
        _ca_directory = tempfile.mkdtemp(prefix="resco-ldap-test-")
        atexit.register(shutil.rmtree, _ca_directory, True)
    path = os.path.join(_ca_directory, "ldap-ca.pem")
    if not os.path.exists(path):
        with open(path, "w", encoding="ascii") as handle:
            handle.write(TEST_CA_PEM)
    return path


def ldap_settings(**overrides):
    """override_settings avec une configuration LDAP complète et valide (aucun vrai serveur n'est contacté
    tant que fake_ldap() remplace la bibliothèque). Exemple : `with ldap_settings(RESCO_LDAP_URI=""):`."""
    values = {
        "RESCO_LDAP_URI": f"ldaps://{TEST_HOST}:636",
        "RESCO_LDAP_CA_FILE": ca_file_for_tests(),
        "RESCO_LDAP_BIND_DN": TEST_SERVICE_DN,
        "RESCO_LDAP_BIND_PASSWORD": TEST_SERVICE_PASSWORD,
        "RESCO_LDAP_BASE_DN": TEST_BASE_DN,
        "RESCO_LDAP_USER_FILTER": TEST_USER_FILTER,
        "RESCO_LDAP_LOGIN_ATTRIBUTE": "mail",
        "RESCO_LDAP_AD_LOCKOUT_THRESHOLD": "5",
        "RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES": "30",
    }
    values.update(overrides)
    return override_settings(**values)


def new_external_id(attribute="objectGUID"):
    return f"{attribute}:{uuid.uuid4()}"


def make_ldap_agent(with_mfa=True, external_id=None, **extra):
    """Agent rattaché à l'annuaire, tel que le crée l'administrateur : source « ldap », identifiant épinglé,
    mot de passe local inutilisable, et (par défaut) double authentification activée."""
    number = next(_counter)
    values = {
        "email": f"agent.annuaire{number}@example.invalid",
        "full_name": f"Agent Annuaire {number}",
        "role": StaffUser.Role.PROFESSOR,
        **extra,
    }
    user = StaffUser.objects.create_user(
        auth_source=StaffUser.AuthSource.LDAP, external_id=external_id or new_external_id(), **values
    )
    if with_mfa:
        user.totp_secret = totp.generate_secret()
        user.totp_confirmed_at = timeutils.now()
        user.save(update_fields=["totp_secret", "totp_confirmed_at"])
    return user


def ad_bind_message(subcode):
    """Message d'un refus 49 d'Active Directory (avec le NUL final qu'ajoute AD)."""
    return f"80090308: LdapErr: DSID-0C09044E, comment: AcceptSecurityContext error, data {subcode}, v4563\x00"


# ---------------------------------------------------------------------------
# Faux annuaire « façon Active Directory »
# ---------------------------------------------------------------------------


@dataclass
class FakeEntry:
    """Une entrée du faux annuaire. `password` : octets attendus à la liaison (None = liaison impossible)."""

    dn: str
    password: bytes | None = None
    mail: str = ""
    upn: str = ""
    display_name: str | bytes = ""
    cn: str | bytes = ""
    object_guid: bytes | None = None  # 16 octets, ordre d'Active Directory (UUID.bytes_le)
    entry_uuid: str | None = None
    in_filter: bool = True  # satisfait RESCO_LDAP_USER_FILTER (groupe d'admission, compte actif…)
    wrong_password_subcode: str = "52e"  # sous-code d'un refus 49 pour un mauvais mot de passe
    refuse_subcode: str | None = None  # refus 49 MÊME avec le bon mot de passe (533 désactivé, 532 expiré…)
    readable_id: bool = True  # l'agent a le droit de relire son identifiant
    reread_raw: dict | None = None  # attributs renvoyés à la relecture à la place des vrais (identifiant différent)

    def external_id(self, attribute=None):
        if attribute == "entryUUID" or (attribute is None and self.object_guid is None):
            return f"entryUUID:{uuid.UUID(self.entry_uuid)}"
        return f"objectGUID:{uuid.UUID(bytes_le=self.object_guid)}"

    def raw(self, attributes):
        values = {
            "objectGUID": [self.object_guid] if self.object_guid is not None else None,
            "entryUUID": [self.entry_uuid.encode("ascii")] if self.entry_uuid else None,
            "displayName": [_as_bytes(self.display_name)] if self.display_name else None,
            "cn": [_as_bytes(self.cn)] if self.cn else None,
            "mail": [self.mail.encode("utf-8")] if self.mail else None,
            "userPrincipalName": [self.upn.encode("utf-8")] if self.upn else None,
        }
        wanted = {name.lower() for name in attributes or ()}
        return {name: value for name, value in values.items() if value and name.lower() in wanted}


def _as_bytes(value):
    return value if isinstance(value, bytes) else value.encode("utf-8")


class _UnformattableAttributes:
    """Imite les attributs « formatés » de ldap3 qui lèvent ValueError sur une valeur mal formée (piège P12) :
    le module ne doit lire que raw_attributes."""

    def _refuse(self, *args, **kwargs):
        raise ValueError("formateur ldap3 : valeur mal formée (simulation)")

    __getitem__ = get = items = keys = values = __iter__ = __contains__ = __len__ = _refuse


class FakeTlsSocket:
    def __init__(self, fake):
        self._fake = fake

    def getpeercert(self):
        return self._fake.peer_certificate

    def version(self):
        return "TLSv1.3"


class FakePlainSocket:
    """Socket en clair : pas de getpeercert()."""


class FakeTls:
    def __init__(self, fake, kwargs):
        self.kwargs = kwargs
        fake.tls_calls.append(kwargs)


class FakeServer:
    def __init__(self, fake, host, kwargs):
        self.host = host
        self.kwargs = kwargs
        fake.server_calls.append({"host": host, **kwargs})


_ESCAPED_BYTE = re.compile(rb"\\([0-9a-fA-F]{2})")
_LAST_ASSERTION = re.compile(r"\(([A-Za-z]+)=((?:[^()\\*]|\\[0-9a-fA-F]{2})*)\)\)$")


class FakeConnection:
    """Imite ldap3.Connection (stratégie synchrone, raise_exceptions=False) et enregistre chaque échange."""

    _ids = itertools.count(1)

    def __init__(self, fake, server, kwargs):
        self.fake = fake
        self.server = server
        self.kwargs = kwargs
        self.user = kwargs.get("user")
        self.password = kwargs.get("password")
        self.number = next(self._ids)
        self.result = None
        self.response = None
        self.socket = None
        self.closed = True
        self.bound = False
        fake.connection_calls.append(kwargs)

    def __repr__(self):
        # Comme la vraie bibliothèque (piège P8) : le mot de passe figure dans repr().
        return f"Connection(user={self.user!r}, password={self.password!r})"

    @property
    def is_service(self):
        return self.user == self.fake.service_dn

    def _record(self, *event):
        self.fake.calls.append((event[0], self.number, *event[1:]))

    def open(self, read_server_info=True):
        timeout = self.server.kwargs.get("connect_timeout") or 0
        self._record(
            "open", self.server.host, self.server.kwargs.get("port"), self.server.kwargs.get("use_ssl"), timeout
        )
        self.fake.advance(self.fake.latency + self.fake.dead_addresses * timeout)
        self.fake.maybe_fail("open" if self.is_service else "agent_open")
        self.closed = False
        self.socket = FakeTlsSocket(self.fake) if self.server.kwargs.get("use_ssl") else FakePlainSocket()

    def start_tls(self, read_server_info=True):
        self._record("start_tls", read_server_info)
        self.fake.advance(self.fake.latency)
        self.fake.maybe_fail("start_tls")
        if self.fake.start_tls_result is True:
            self.socket = FakeTlsSocket(self.fake)
        return self.fake.start_tls_result

    def bind(self, read_server_info=True):
        self._record("bind", self.user, self.password, read_server_info)
        self.fake.advance(self.fake.latency)
        if not self.password:  # comme ldap3 : aucun envoi sans mot de passe
            from ldap3.core.exceptions import LDAPPasswordIsMandatoryError

            raise LDAPPasswordIsMandatoryError("password is mandatory in simple bind")
        if self.is_service:
            self.fake.maybe_fail("service_bind")
            code, message = self.fake.service_bind_result(self.password)
        else:
            self.fake.maybe_fail("agent_bind")
            code, message = self.fake.agent_bind_result(self.user, self.password)
        self.result = _result(code, "bindResponse", message)
        self.bound = code == 0
        return self.bound

    def search(
        self,
        search_base,
        search_filter,
        search_scope=None,
        dereference_aliases=None,
        attributes=None,
        size_limit=0,
        time_limit=0,
        **extra,
    ):
        self._record(
            "search", search_base, search_filter, search_scope, dereference_aliases, attributes, size_limit, time_limit
        )
        self.fake.advance(self.fake.latency)
        # Contrôle de syntaxe du filtre par la VRAIE bibliothèque, avant tout envoi (piège P20).
        from ldap3.operation.search import parse_filter

        parse_filter(search_filter, None, True, True, None, False)
        self.fake.maybe_fail("search" if self.is_service else "reread")
        if self.is_service:
            code, entries = self.fake.service_search(search_filter, attributes, size_limit)
        else:
            code, entries = self.fake.agent_reread(self.user, search_base, attributes)
        self.response = [_entry_response(entry, raw) for entry, raw in entries]
        if self.fake.references:
            self.response.append({"type": "searchResRef", "uri": ["ldap://annuaire-inexistant.invalid/DC=resco"]})
        self.result = _result(code, "searchResDone")
        return bool(entries)

    def unbind(self):
        self._record("unbind")
        self.closed = True
        self.fake.maybe_fail("unbind")
        return True


def _result(code, kind, message=""):
    return {"result": code, "description": "", "dn": "", "message": message, "referrals": None, "type": kind}


def _entry_response(entry, raw):
    return {
        "type": "searchResEntry",
        "dn": entry.dn,
        "raw_dn": entry.dn.encode("utf-8"),
        "raw_attributes": raw,
        "attributes": _UnformattableAttributes(),
    }


class FakeDirectory:
    """Faux annuaire « façon Active Directory », sans réseau (section 15.1 et 15.3).

    Réglages (à modifier dans le test) :
    - `codes` : code de résultat imposé à une étape : "service_bind", "search" (recherches du compte de
      service), "agent_bind", "reread" (relecture par l'agent) ;
    - `failures` : exception à lever à une étape : "open" (connexion de service), "agent_open", "start_tls",
      "service_bind", "search", "agent_bind", "reread", "unbind" ;
    - `latency` : durée simulée de chaque échange (secondes) ; `dead_addresses` : nombre d'adresses mortes
      essayées à chaque ouverture (chacune coûte le délai d'ouverture) ;
    - `peer_certificate` : certificat présenté (SAN), `start_tls_result`, `references` (ajoute une référence
      à chaque réponse de recherche), `agent_bind_message` (message joint au code imposé de la liaison) ;
    - `addresses` : adresses IPv4 renvoyées par la résolution du nom (liste vide : nom inconnu),
      `resolution_delay` : durée simulée de la résolution (étape « résolution » de diagnose).
    Lecture : `calls` (tous les échanges), `tls_calls`, `server_calls`, `connection_calls` (réglages reçus),
    `resolutions` (noms résolus).
    """

    def __init__(self, host=TEST_HOST, service_dn=TEST_SERVICE_DN, service_password=TEST_SERVICE_PASSWORD):
        self.host = host
        self.service_dn = service_dn
        self.service_password = service_password.encode("utf-8")
        self.entries = []
        self.codes = {}
        self.failures = {}
        self.agent_bind_message = ""
        self.latency = 0.0
        self.dead_addresses = 0
        self.references = False
        self.start_tls_result = True
        self.peer_certificate = {
            "subject": ((("commonName", host),),),
            "subjectAltName": (("DNS", host),),
            "notAfter": TEST_CERT_NOT_AFTER,
        }
        self.addresses = ["192.0.2.10"]
        self.resolution_delay = 0.0
        self.now = 1000.0  # horloge monotone factice (directory._clock)
        self.resolutions = []
        self.calls = []
        self.tls_calls = []
        self.server_calls = []
        self.connection_calls = []

    # --- Contenu -------------------------------------------------------------------

    def add_entry(self, name, password=AGENT_PASSWORD, guid=True, entry_uuid=False, **extra):
        """Ajoute un agent : DN « CN=<name>,OU=Agents,… », objectGUID aléatoire (et/ou entryUUID)."""
        values = {
            "dn": f"CN={name},{TEST_BASE_DN}",
            "password": password.encode("utf-8") if isinstance(password, str) else password,
            "mail": f"{name.lower().replace(' ', '.')}@resco.test",
            "display_name": name,
            "cn": name,
            "object_guid": uuid.uuid4().bytes_le if guid else None,
            "entry_uuid": str(uuid.uuid4()) if entry_uuid else None,
        }
        values.update(extra)
        entry = FakeEntry(**values)
        self.entries.append(entry)
        return entry

    # --- Lecture des échanges ----------------------------------------------------------

    def operations(self):
        return [call[0] for call in self.calls]

    def binds(self):
        """(DN, mot de passe) de chaque liaison, dans l'ordre."""
        return [(call[2], call[3]) for call in self.calls if call[0] == "bind"]

    def agent_binds(self):
        return [bind for bind in self.binds() if bind[0] != self.service_dn]

    def searches(self):
        keys = ("base", "filter", "scope", "dereference_aliases", "attributes", "size_limit", "time_limit")
        return [dict(zip(keys, call[2:])) for call in self.calls if call[0] == "search"]

    # --- Mécanique ------------------------------------------------------------------------

    def advance(self, seconds):
        self.now += seconds

    def clock(self):
        return self.now

    def maybe_fail(self, step):
        failure = self.failures.get(step)
        if failure is not None:
            raise failure

    def service_bind_result(self, password):
        if "service_bind" in self.codes:
            return self.codes["service_bind"], ""
        if _sasl_bytes(password) == self.service_password:
            return 0, ""
        return 49, ad_bind_message("52e")

    def agent_bind_result(self, dn, password):
        if "agent_bind" in self.codes:
            return self.codes["agent_bind"], self.agent_bind_message
        entry = next((item for item in self.entries if item.dn == dn), None)
        if entry is None:
            return 49, ad_bind_message("52e")  # AD répond 52e aussi pour un compte inconnu
        if entry.password is None or _sasl_bytes(password) != entry.password:
            return 49, ad_bind_message(entry.wrong_password_subcode)
        if entry.refuse_subcode:
            return 49, ad_bind_message(entry.refuse_subcode)
        return 0, ""

    def service_search(self, search_filter, attributes, size_limit):
        match = _LAST_ASSERTION.search(search_filter)
        found = []
        if match and search_filter.startswith("(&"):
            attribute, value = match.group(1), _unescape(match.group(2))
            found = [entry for entry in self.entries if entry.in_filter and _matches(entry, attribute, value)]
        elif search_filter.startswith("("):  # recherche d'essai de ldap_check (vrai filtre seul)
            found = [entry for entry in self.entries if entry.in_filter]
        code = 0
        if size_limit and len(found) > size_limit:
            found, code = found[:size_limit], 4
        if "search" in self.codes:
            code = self.codes["search"]
            if code != 4:
                found = []
        return code, [(entry, entry.raw(attributes)) for entry in found]

    def agent_reread(self, dn, base, attributes):
        if "reread" in self.codes:
            return self.codes["reread"], []
        entry = next((item for item in self.entries if item.dn == base == dn), None)
        if entry is None:
            return 0, []
        if entry.reread_raw is not None:
            return 0, [(entry, entry.reread_raw)]
        wanted = [name for name in attributes or () if entry.readable_id or name not in directory.ID_ATTRIBUTES]
        return 0, [(entry, entry.raw(wanted))]

    def resolve(self, host, port):
        """Remplace directory._resolve : aucune vraie requête DNS dans les tests."""
        self.resolutions.append((host, port))
        self.advance(self.resolution_delay)
        if not self.addresses:
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port)) for address in self.addresses]

    # --- Fabriques qui remplacent ldap3.Tls / Server / Connection ------------------------

    def make_tls(self, **kwargs):
        return FakeTls(self, kwargs)

    def make_server(self, host, **kwargs):
        return FakeServer(self, host, kwargs)

    def make_connection(self, server, **kwargs):
        return FakeConnection(self, server, kwargs)


def _sasl_bytes(password):
    """Ce qu'enverrait ldap3 : les octets tels quels, ou la chaîne passée par SASLprep (piège P1)."""
    if isinstance(password, bytes):
        return password
    from ldap3.protocol.sasl.sasl import validate_simple_password

    return validate_simple_password(password)


def _unescape(value):
    return _ESCAPED_BYTE.sub(lambda match: bytes([int(match.group(1), 16)]), value.encode("utf-8"))


def _matches(entry, attribute, value):
    name = attribute.lower()
    if name == "objectguid":
        return entry.object_guid is not None and entry.object_guid == value
    text = value.decode("utf-8", "replace").lower()
    if name == "entryuuid":
        return entry.entry_uuid is not None and entry.entry_uuid.lower() == text
    if name == "mail":
        return bool(entry.mail) and entry.mail.lower() == text
    if name == "userprincipalname":
        return bool(entry.upn) and entry.upn.lower() == text
    return False


@contextlib.contextmanager
def fake_ldap(fake):
    """Remplace ldap3.Tls, ldap3.Server, ldap3.Connection, l'horloge et la résolution DNS du module par le faux
    annuaire `fake`."""
    directory._ldap3()  # vraie bibliothèque chargée (constantes et exceptions réelles), avertissements filtrés
    with (
        mock.patch("ldap3.Tls", fake.make_tls),
        mock.patch("ldap3.Server", fake.make_server),
        mock.patch("ldap3.Connection", fake.make_connection),
        mock.patch.object(directory, "_clock", fake.clock),
        mock.patch.object(directory, "_resolve", fake.resolve),
    ):
        yield fake


# ---------------------------------------------------------------------------
# Classes de base
# ---------------------------------------------------------------------------


class LdapTestMixin:
    """Disjoncteurs remis à zéro avant et après chaque test ; réglages LDAP valides sauf `ldap_enabled = False`."""

    ldap_enabled = True

    def setUp(self):
        directory.reset_state()
        if self.ldap_enabled:
            override = ldap_settings()
            override.enable()
            self.addCleanup(override.disable)
        super().setUp()

    def tearDown(self):
        directory.reset_state()
        super().tearDown()


class LdapSimpleTestCase(LdapTestMixin, SimpleTestCase):
    """Tests sans base de données (module annuaire seul)."""


class LdapTestCase(LdapTestMixin, TestCase):
    """Tests avec base de données (comptes, budget d'échecs, vues)."""


class FakeDirectoryTestCase(LdapSimpleTestCase):
    """Réglages LDAP valides, faux annuaire branché (self.fake), un agent « Camille Durand » (objectGUID)."""

    def setUp(self):
        super().setUp()
        self.fake = FakeDirectory()
        self.enterContext(fake_ldap(self.fake))
        self.entry = self.fake.add_entry("Camille Durand")
        self.external_id = self.entry.external_id()

    def authenticate(self, password=AGENT_PASSWORD, external_id=None):
        return directory.authenticate(external_id or self.external_id, password)

    def assertNoNetwork(self):
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(self.fake.connection_calls, [])

    def assertWhitelisted(self, result):
        self.assertIn(result.status, directory.STATUSES)
        self.assertTrue(directory.is_known_detail(result.detail), result.detail)

    def assertAllClosed(self):
        """Chaque connexion ouverte a été fermée (unbind), même après une erreur."""
        opened = {call[1] for call in self.fake.calls if call[0] == "open"}
        closed = {call[1] for call in self.fake.calls if call[0] == "unbind"}
        self.assertEqual(opened, closed)


@dataclass
class CapturedLogs:
    """Tous les enregistrements de journal émis pendant un bloc, quel que soit le niveau (tests de fuite)."""

    records: list = field(default_factory=list)

    def text(self):
        return "\n".join(f"{record.name} {record.getMessage()} {record.args!r}" for record in self.records)


@contextlib.contextmanager
def capture_all_logs():
    import logging

    captured = CapturedLogs()

    class _Handler(logging.Handler):
        def emit(self, record):
            captured.records.append(record)

    handler = _Handler(level=logging.NOTSET)
    root = logging.getLogger()
    previous = root.level
    root.addHandler(handler)
    root.setLevel(logging.NOTSET)
    try:
        yield captured
    finally:
        root.removeHandler(handler)
        root.setLevel(previous)


def fresh_code(user):
    """Code juste « d'un nouvel instant » : depuis la relecture de AUT-01, un code est consommé dès qu'il fait partir
    un mot de passe vers l'annuaire, même refusé. L'horloge des tests étant figée, on oublie le dernier pas utilisé,
    comme si l'agent saisissait le code suivant de son application."""
    from accounts.tests.helpers import code_for

    StaffUser.objects.filter(pk=user.pk).update(totp_last_step=0)
    user.totp_last_step = 0
    return code_for(user)


def ldap_login(client, user, password, code):
    """Connexion d'un compte de l'annuaire sur la page commune, en UN SEUL ENVOI (audit du 21/12/2026, AUT-01) :
    adresse, mot de passe de session et code (de l'application ou de secours). Renvoie la réponse."""
    from django.urls import reverse

    return client.post(reverse("accounts:login"), {"email": user.email, "password": password, "code": code})
