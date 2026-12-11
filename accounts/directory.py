"""Annuaire de la collectivité (LDAP / Active Directory) : le SEUL fichier qui parle à l'annuaire.

Référence : docs/cadrage/05-connexion-annuaire.md (sections 3.2, 7, 8, 12, 14 et annexe B).

Ce que fait ce fichier :
- `lookup(adresse)` : l'administrateur cherche l'entrée d'un agent au rattachement (identifiant + nom affiché) ;
- `find_entry(identifiant)` : l'entrée épinglée existe-t-elle encore ? (revue trimestrielle des départs) ;
- `authenticate(identifiant, mot_de_passe)` : vérifie le mot de passe d'annuaire d'un agent ;
- `diagnose(...)` : contrôles pas à pas pour la commande `ldap_check` ;
- `config_problems()`, `lock_policy()`, `is_enabled()`, `reset_state()`.

Règles de ce fichier (chacune est couverte par un test, accounts/tests/test_directory*.py) :
- la bibliothèque ldap3 n'est importée QU'ICI, et seulement au moment d'un échange : fonction désactivée
  (RESCO_LDAP_URI vide) = ldap3 jamais chargée ;
- aucune lecture ni écriture en base, aucun journal : on reçoit des chaînes, on renvoie un DirectoryResult.
  Compter les échecs, verrouiller et journaliser est le travail de accounts/authentication.py ;
- lookup, find_entry, authenticate et diagnose ne lèvent JAMAIS d'exception ;
- tout ce qui n'est pas prévu est un refus (jamais « ok », jamais « mot de passe refusé » par défaut) ;
- `detail` ne contient qu'une valeur des listes blanches ci-dessous : jamais un message de l'annuaire, un DN,
  une adresse, un mot de passe ni le texte d'une exception ;
- le mot de passe part en OCTETS UTF-8, tel que saisi, sans aucune normalisation (piège P1).
"""

import contextlib
import re
import socket
import ssl
import sys
import threading
import time
import unicodedata
import uuid
import warnings
from dataclasses import dataclass, field

from django.conf import settings
from django.views.decorators.debug import sensitive_variables

# ---------------------------------------------------------------------------
# Constantes (fixées dans le code, jamais en réglage : section 5)
# ---------------------------------------------------------------------------

TIMEOUT = 3  # secondes : délai d'ouverture (au plus), de réponse, et limite de temps des recherches
ATTEMPT_BUDGET_SECONDS = 10  # durée totale d'une tentative, vérifiée avant chaque échange
BREAKER_NETWORK_SECONDS = 30  # disjoncteur après une panne réseau, TLS ou un délai dépassé
BREAKER_SERVICE_SECONDS = 3600  # disjoncteur après un refus du compte de service ou une base / un filtre fautif
ID_SEARCH_SIZE_LIMIT = 2  # recherche par identifiant : deux entrées = configuration fautive
LOOKUP_SIZE_LIMIT = 3  # recherche de rattachement
DISPLAY_NAME_MAX = 100  # nom affiché à l'administrateur, tronqué
MAX_CA_FILE_BYTES = 1_000_000  # un fichier d'autorité normal fait quelques kilo-octets

DEFAULT_USER_FILTER = "(&(objectClass=person)(!(objectClass=computer)))"
DEFAULT_LOGIN_ATTRIBUTE = "mail"
LOGIN_ATTRIBUTES = ("mail", "userPrincipalName")  # sAMAccountName et uid ne contiennent jamais une adresse e-mail
ID_ATTRIBUTES = ("objectGUID", "entryUUID")  # ordre de préférence au rattachement
LOOKUP_ATTRIBUTES = ["objectGUID", "entryUUID", "displayName", "cn"]

# Budget de mots de passe d'annuaire (lock_policy, section 5)
MAX_FAILURES = 3
LOCK_FLOOR_MINUTES = 30
LOCK_MARGIN_MINUTES = 5

# Codes de résultat LDAP utilisés (annexe B). Tout autre code est un refus fermé.
CODE_SUCCESS = 0
CODE_SIZE_LIMIT = 4
CODE_REFERRAL = 10
CODE_NO_SUCH_OBJECT = 32
CODE_INVALID_CREDENTIALS = 49
SERVICE_REJECTED_CODES = (8, 49, 50, 53)  # liaison du compte de service
SEARCH_REJECTED_CODES = (50, 53)  # droits insuffisants du compte de service
SEARCH_MISCONFIGURED_CODES = (CODE_NO_SUCH_OBJECT, CODE_REFERRAL)  # base introuvable, référence

# ---------------------------------------------------------------------------
# Statuts et listes blanches de `detail` (sections 7.1 et 7.4)
# ---------------------------------------------------------------------------

OK = "ok"  # liaison de l'agent réussie et identifiant relu identique (authenticate seulement)
FOUND = "found"  # une entrée correspond (lookup, find_entry) : ne prouve RIEN sur l'authentification
BAD_CREDENTIALS = "bad_credentials"
NOT_FOUND = "not_found"
AMBIGUOUS = "ambiguous"
IDENTITY_MISMATCH = "identity_mismatch"
UNAVAILABLE = "unavailable"
SERVICE_REJECTED = "service_rejected"
MISCONFIGURED = "misconfigured"
STATUSES = (
    OK,
    FOUND,
    BAD_CREDENTIALS,
    NOT_FOUND,
    AMBIGUOUS,
    IDENTITY_MISMATCH,
    UNAVAILABLE,
    SERVICE_REJECTED,
    MISCONFIGURED,
)

TLS_CAUSES = (
    "tls_expired",
    "tls_unknown_ca",
    "tls_hostname",
    "tls_weak_digest",
    "tls_weak_key",
    "tls_strict",
    "tls_other",
)
NETWORK_CAUSES = ("timeout", "network", "dns", "breaker")
AD_CATEGORIES = (
    "ad_expired",
    "ad_must_change",
    "ad_locked",
    "ad_disabled",
    "ad_logon_hours",
    "ad_workstation",
    "ad_other",
    "password",
)
# Catégories d'une configuration fautive (statut misconfigured ; `problem` de l'événement ldap_config_error) :
# config : réglages RESCO_LDAP_* fautifs (détail : config_problems()) ; external_id : identifiant épinglé absent ou
# mal formé ; filter : RESCO_LDAP_USER_FILTER refusé par la bibliothèque ; duplicate : plusieurs entrées pour un
# même identifiant ; no_identifier : entrée sans identifiant lisible ; tls_config : fichier d'autorité inutilisable.
CONFIG_CAUSES = ("config", "external_id", "filter", "duplicate", "no_identifier", "tls_config")
# Codes de résultat : « bind_49 » (compte de service), « search_32 », « agent_bind_51 », « reread_50 »…
CODE_DETAIL_RE = re.compile(r"(bind|search|agent_bind|reread)_([0-9]{1,4}|other)")

# Sous-codes d'Active Directory dans le message d'un refus 49 (« AcceptSecurityContext error, data 52e, v4563 »).
# Ils ne servent QU'AU JOURNAL : jamais affichés, jamais renvoyés tels quels (annexe B).
AD_SUBCODE_RE = re.compile(r"AcceptSecurityContext error, data ([0-9a-f]{1,8})", re.IGNORECASE)
AD_SUBCODES = {
    "525": "password",  # utilisateur inexistant
    "52e": "password",  # identifiants invalides
    "52f": "ad_other",  # restriction de compte
    "530": "ad_logon_hours",  # hors des heures de connexion autorisées
    "531": "ad_workstation",  # poste non autorisé
    "532": "ad_expired",  # mot de passe expiré
    "533": "ad_disabled",  # compte désactivé
    "701": "ad_expired",  # compte expiré
    "773": "ad_must_change",  # mot de passe à changer à la prochaine ouverture de session
    "775": "ad_locked",  # compte verrouillé
}

# Causes d'un refus de certificat. Le texte d'OpenSSL n'est lu QUE pour choisir une valeur de la liste blanche ;
# il n'est jamais renvoyé ni journalisé.
_CERTIFICATE_CAUSES = (
    ("certificate has expired", "tls_expired"),
    ("unable to get local issuer", "tls_unknown_ca"),
    ("unable to get issuer", "tls_unknown_ca"),
    ("self-signed certificate", "tls_unknown_ca"),
    ("self signed certificate", "tls_unknown_ca"),
    ("unable to verify the first certificate", "tls_unknown_ca"),
    ("hostname mismatch", "tls_hostname"),
    ("ip address mismatch", "tls_hostname"),
    ("digest algorithm too weak", "tls_weak_digest"),
    ("md too weak", "tls_weak_digest"),
    ("key too weak", "tls_weak_key"),
    ("key too small", "tls_weak_key"),
    ("key identifier", "tls_strict"),
    ("basic constraints", "tls_strict"),
    ("key usage", "tls_strict"),
    ("subject alternative name", "tls_strict"),
    ("subject name is empty", "tls_strict"),
)

# Niveaux des étapes de diagnose()
STEP_OK = "ok"
STEP_INFO = "info"
STEP_WARNING = "warning"
STEP_ERROR = "error"

_UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_URI_RE = re.compile(r"(ldaps?)://([^:/?#@\s\[\]]+)(?::([0-9]{1,5}))?/?", re.IGNORECASE)
_HOST_LABEL_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_NUMBER_RE = re.compile(r"[0-9]{1,5}")
# Caractères altérés par la lecture du fichier d'environnement (systemd, shell) : section 5. « $ » et « # » n'en sont
# pas (version 0.7.0-rc8) : systemd et les scripts les lisent tels quels.
_ENV_FILE_UNSAFE = set("\"'\\")


# ---------------------------------------------------------------------------
# Résultats
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DirectoryResult:
    """Réponse de l'annuaire, traduite. Voir le tableau des statuts (section 7.1).

    `external_id` et `display_name` n'apparaissent pas dans repr() : l'identifiant ne doit jamais être journalisé
    en entier et le nom affiché jamais journalisé du tout, même par erreur.
    """

    status: str
    external_id: str = field(default="", repr=False)  # "objectGUID:<uuid>" ou "entryUUID:<uuid>" (found, ok)
    display_name: str = field(default="", repr=False)  # lookup seulement : affiché à l'administrateur, jamais stocké
    counts_as_failure: bool = False  # authenticate : mot de passe parti, et l'annuaire n'a pas dit qu'il était bon
    detail: str = ""  # valeur d'une liste blanche (is_known_detail)


@dataclass(frozen=True)
class Step:
    """Une ligne du diagnostic de `ldap_check` (section 14).

    `name` : configuration, autorite, resolution, transport, compte_service, recherche, recette, email,
    mot_de_passe, compte (un par identifiant de --comptes) ou erreur. `level` : ok, info, warning, error.
    `message` : phrase en français pour le terminal (jamais de mot de passe ni de texte d'exception).
    `result` : résultat de lookup / authenticate / find_entry pour les étapes email, mot_de_passe et compte.
    `subject` : étape compte, l'identifiant examiné tel que fourni (à ne jamais afficher en entier).
    """

    name: str
    level: str
    message: str
    result: DirectoryResult | None = None
    subject: str = field(default="", repr=False)


def is_known_detail(value):
    """Vrai si `value` appartient à une liste blanche de `detail` (chaîne vide comprise)."""
    if value == "" or value in TLS_CAUSES or value in NETWORK_CAUSES or value in AD_CATEGORIES:
        return True
    return value in CONFIG_CAUSES or bool(CODE_DETAIL_RE.fullmatch(value))


class _Refusal(Exception):
    """Arrêt anticipé d'un échange, avec le statut à renvoyer. Usage interne : jamais propagé hors du module."""

    def __init__(self, status, detail="", breaker=0):
        super().__init__(status)
        self.status = status
        self.detail = detail
        self.breaker = breaker


# ---------------------------------------------------------------------------
# Disjoncteurs (en mémoire, par processus : section 12.3)
# ---------------------------------------------------------------------------

# Instant (horloge monotone) avant lequel aucune connexion n'est tentée. Remis à zéro par un redémarrage.
_blocked_until = 0.0
# Statut renvoyé tant que le disjoncteur est ouvert : celui de la panne qui l'a ouvert. Après un refus du compte de
# service ou une base fautive (disjoncteur d'une heure), chaque tentative reste « service_rejected » ou
# « misconfigured » (detail « breaker ») pendant toute l'heure : l'agent lit « prévenez votre administrateur » et non
# « réessayez dans quelques minutes », et le journal garde la cause (ldap_service_rejected, ldap_config_error).
_blocked_status = UNAVAILABLE
# Fil de résolution DNS encore en cours (voir _resolve_within) : un seul à la fois par processus.
_pending_resolution = None


def _clock():
    """Horloge monotone (les tests la remplacent pour simuler le temps qui passe)."""
    return time.monotonic()


def _wall_clock():
    """Heure réelle en secondes (dates d'expiration des certificats ; remplacée par les tests)."""
    return time.time()


def reset_state():
    """Ferme les disjoncteurs de ce processus (tests, et `ldap_check` qui contourne ainsi un disjoncteur ouvert).
    Oublie aussi un fil de résolution DNS encore en cours (il se termine seul)."""
    global _blocked_until, _blocked_status, _pending_resolution
    _blocked_until = 0.0
    _blocked_status = UNAVAILABLE
    _pending_resolution = None


def _breaker_open():
    return _clock() < _blocked_until


def _breaker_result():
    """Réponse d'un disjoncteur ouvert : aucun socket, statut de la panne qui l'a ouvert (voir _blocked_status)."""
    return DirectoryResult(_blocked_status, detail="breaker")


def _trip(seconds, status=UNAVAILABLE):
    """Ouvre le disjoncteur pour `seconds` secondes (sans jamais raccourcir un disjoncteur déjà ouvert) et retient
    `status`, le statut de la panne, s'il ouvre ou prolonge le disjoncteur."""
    global _blocked_until, _blocked_status
    until = _clock() + seconds
    if seconds and until > _blocked_until:
        _blocked_until = until
        _blocked_status = status


class _Budget:
    """Budget de temps d'une tentative (10 s), vérifié AVANT chaque échange (piège P5)."""

    def __init__(self):
        self.deadline = _clock() + ATTEMPT_BUDGET_SECONDS

    def remaining(self):
        return self.deadline - _clock()

    def check(self):
        if self.remaining() <= 0:
            raise _Refusal(UNAVAILABLE, "timeout", BREAKER_NETWORK_SECONDS)

    def connect_timeout(self):
        """Délai d'ouverture : 3 s, ou moins s'il reste moins de 3 s dans le budget (piège P15)."""
        self.check()
        return min(TIMEOUT, self.remaining())


# ---------------------------------------------------------------------------
# Configuration (réglages RESCO_LDAP_* bruts, convertis ici : section 5)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Config:
    """Réglages convertis. Le mot de passe du compte de service n'y figure pas (il est lu au moment de la liaison)."""

    host: str
    port: int
    use_ssl: bool
    ca_file: str  # vide quand encrypted est faux
    bind_dn: str
    base_dn: str
    user_filter: str
    login_attribute: str
    # Faux seulement avec RESCO_LDAP_TLS=non (décision de la DSI) : ni LDAPS ni StartTLS, mots de passe en clair.
    encrypted: bool = True


def is_enabled():
    """La fonction existe-t-elle ? Même expression que core.context_processors (ldap_enabled) : URI non vide."""
    return bool(settings.RESCO_LDAP_URI)


def _setting(name):
    value = getattr(settings, name, "")
    return value if isinstance(value, str) else ""


def _has_control_characters(text):
    return any(unicodedata.category(char) == "Cc" for char in text)


def _parse_number(value):
    """Entier écrit en chiffres (espaces autour tolérés), sinon None."""
    value = value.strip()
    return int(value) if _NUMBER_RE.fullmatch(value) else None


def _parse_uri(value):
    """Renvoie (hôte, port, ldaps) ou None si l'adresse n'est pas « ldaps://nom[:port] » ou « ldap://nom[:port] »."""
    match = _URI_RE.fullmatch(value)
    if not match:
        return None
    scheme, host, port = match.group(1).lower(), match.group(2).lower(), match.group(3)
    use_ssl = scheme == "ldaps"
    port = int(port) if port else (636 if use_ssl else 389)
    if not 1 <= port <= 65535 or len(host) > 253:
        return None
    labels = host.split(".")
    if not all(_HOST_LABEL_RE.fullmatch(label) for label in labels):
        return None
    # Un NOM DNS, jamais une adresse IP : le certificat doit porter ce nom dans son SAN (pièges P9 et P17).
    # (Une adresse IPv6 ne passe pas l'expression ci-dessus ; une adresse IPv4 n'a que des chiffres.)
    if all(label.isdigit() for label in labels):
        return None
    return host, port, use_ssl


def _ca_file_problem(path):
    """Le fichier d'autorité est relu à chaque appel : un renouvellement ne demande aucun redémarrage (D17)."""
    if not path:
        return "RESCO_LDAP_CA_FILE manquant\u00a0: fichier PEM de l'autorité de la DSI (racine et intermédiaires)."
    if not path.startswith("/"):
        return "RESCO_LDAP_CA_FILE doit être un chemin absolu (par exemple /etc/resco/ldap-ca.pem)."
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_CA_FILE_BYTES + 1)
    except OSError:
        return "RESCO_LDAP_CA_FILE\u00a0: fichier absent ou illisible par le service."
    if len(data) > MAX_CA_FILE_BYTES:
        return "RESCO_LDAP_CA_FILE\u00a0: fichier trop gros pour un fichier d'autorité."
    if b"-----BEGIN CERTIFICATE-----" not in data:
        return (
            "RESCO_LDAP_CA_FILE\u00a0: aucun certificat au format PEM (un fichier .cer au format DER se convertit par "
            "« openssl x509 -inform der -in ca.cer -out ldap-ca.pem »)."
        )
    try:
        ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(cafile=path)
    except (ssl.SSLError, OSError, ValueError):
        return "RESCO_LDAP_CA_FILE\u00a0: certificat illisible ou abîmé."
    return None


def _filter_problem(text):
    """Contrôle de forme du filtre : un seul filtre entre parenthèses, parenthèses équilibrées (piège P20).

    La syntaxe fine est vérifiée par la bibliothèque à chaque recherche (erreur = misconfigured) et par
    `ldap_check`, qui fait une recherche d'essai avec le vrai filtre.
    """
    if _has_control_characters(text):
        return "RESCO_LDAP_USER_FILTER contient un caractère de contrôle."
    depth = 0
    for position, char in enumerate(text):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0 or (depth == 0 and position != len(text) - 1):
                break
    else:
        if depth == 0 and text.startswith("(") and text.endswith(")"):
            return None
    return (
        "RESCO_LDAP_USER_FILTER\u00a0: un seul filtre entre parenthèses, parenthèses équilibrées, sans espace autour "
        "(une parenthèse dans un nom de groupe s'écrit \\28 ou \\29)."
    )


def _lockout_problems():
    problems = []
    threshold_text = _setting("RESCO_LDAP_AD_LOCKOUT_THRESHOLD")
    window_text = _setting("RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES")
    threshold = _parse_number(threshold_text)
    window = _parse_number(window_text)
    if not threshold_text.strip():
        problems.append(
            "RESCO_LDAP_AD_LOCKOUT_THRESHOLD manquant\u00a0: seuil de verrouillage de l'annuaire, à demander à la DSI "
            "(0 si l'annuaire ne verrouille jamais les comptes)."
        )
    elif threshold is None:
        problems.append("RESCO_LDAP_AD_LOCKOUT_THRESHOLD doit être un nombre entier (0, ou le seuil de l'annuaire).")
    elif threshold in (1, 2):
        problems.append(
            "RESCO_LDAP_AD_LOCKOUT_THRESHOLD vaut 1 ou 2\u00a0: trop bas pour laisser une marge aux autres appareils "
            "de l'agent (il faut au moins 3, et 5 de préférence)."
        )
    if threshold and threshold > 0 and (window is None or window < 1):
        problems.append(
            "RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES manquant ou invalide\u00a0: durée (en minutes, au moins 1) avant "
            "la remise à zéro du compteur d'échecs de l'annuaire, à demander à la DSI."
        )
    elif threshold == 0 and window_text.strip() and window is None:
        problems.append("RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES doit être un nombre entier de minutes.")
    return problems


def _tls_choice():
    """RESCO_LDAP_TLS : vide ou « oui » = chiffrement obligatoire (True) ; « non » = liaison en clair, par décision
    de la DSI (False) ; toute autre valeur = None (problème de configuration, la fonction reste fermée)."""
    value = _setting("RESCO_LDAP_TLS").strip().lower()
    if value in ("", "oui"):
        return True
    if value == "non":
        return False
    return None


def is_plaintext():
    """Vrai si la connexion par l'annuaire est activée SANS chiffrement (RESCO_LDAP_TLS=non). Ne lève jamais."""
    try:
        return is_enabled() and _tls_choice() is False
    except Exception:
        return False


def _read_config():
    """Renvoie (configuration, problèmes). La configuration vaut None dès qu'il y a un problème."""
    problems = []
    uri = _parse_uri(_setting("RESCO_LDAP_URI"))
    if uri is None:
        problems.append(
            "RESCO_LDAP_URI doit être « ldaps://nom-du-controleur[:port] » ou « ldap://nom-du-controleur[:port] » "
            "(un nom DNS présent dans le certificat, pas une adresse IP)."
        )
    encrypted = _tls_choice()
    if encrypted is None:
        problems.append("RESCO_LDAP_TLS doit valoir oui (ou rester vide) ou non.")
    elif not encrypted and uri is not None and uri[2]:
        problems.append(
            "RESCO_LDAP_TLS=non va avec une adresse « ldap://nom-du-controleur[:389] », jamais « ldaps:// » : "
            "pour du LDAPS, laissez RESCO_LDAP_TLS vide."
        )
    ca_file = _setting("RESCO_LDAP_CA_FILE") if encrypted is not False else ""
    ca_problem = _ca_file_problem(ca_file) if encrypted is not False else None
    if ca_problem:
        problems.append(ca_problem)
    bind_dn = _setting("RESCO_LDAP_BIND_DN")
    if not bind_dn.strip() or _has_control_characters(bind_dn):
        problems.append("RESCO_LDAP_BIND_DN manquant ou invalide\u00a0: identité du compte de service (DN ou UPN).")
    password = _setting("RESCO_LDAP_BIND_PASSWORD")
    if not password:
        problems.append("RESCO_LDAP_BIND_PASSWORD manquant\u00a0: mot de passe du compte de service.")
    elif _ENV_FILE_UNSAFE & set(password) or _has_control_characters(password) or password != password.strip():
        problems.append(
            "RESCO_LDAP_BIND_PASSWORD contient un caractère altéré par la lecture du fichier d'environnement "
            "(\" ' \\, espace au début ou à la fin)\u00a0: utilisez des lettres, des chiffres et, par exemple, "
            "- _ $ # ! @ % * . ou +."
        )
    base_dn = _setting("RESCO_LDAP_BASE_DN")
    if not base_dn.strip() or _has_control_characters(base_dn):
        problems.append("RESCO_LDAP_BASE_DN manquant ou invalide\u00a0: unité d'organisation des agents.")
    user_filter = _setting("RESCO_LDAP_USER_FILTER") or DEFAULT_USER_FILTER
    filter_problem = _filter_problem(user_filter)
    if filter_problem:
        problems.append(filter_problem)
    login_attribute = _setting("RESCO_LDAP_LOGIN_ATTRIBUTE") or DEFAULT_LOGIN_ATTRIBUTE
    canonical = {name.lower(): name for name in LOGIN_ATTRIBUTES}.get(login_attribute.lower())
    if canonical is None:
        problems.append(
            "RESCO_LDAP_LOGIN_ATTRIBUTE doit valoir mail ou userPrincipalName (sAMAccountName et uid ne peuvent "
            "pas contenir une adresse e-mail)."
        )
    problems.extend(_lockout_problems())
    if problems:
        return None, problems
    host, port, use_ssl = uri
    config = _Config(host, port, use_ssl, ca_file, bind_dn, base_dn, user_filter, canonical, encrypted)
    return config, []


def config_problems():
    """Problèmes de configuration, en français, recalculés à chaque appel (jamais mémorisés : D17). Ne lève jamais.

    Liste vide si tout va bien ou si la fonction est désactivée (rien à vérifier). Un problème ferme la fonction
    (tout appel renvoie misconfigured, sans réseau) sans jamais empêcher le site de démarrer.
    """
    try:
        if not is_enabled():
            return []
        return _read_config()[1]
    except Exception:  # filet de sécurité : un réglage d'un type inattendu ne doit rien faire tomber
        return ["Configuration de l'annuaire illisible (RESCO_LDAP_*)."]


def _usable_config():
    """Configuration convertie, ou None si la fonction est désactivée ou mal configurée."""
    if not is_enabled():
        return None
    return _read_config()[0]


def lock_policy():
    """(N, minutes) : nombre de mots de passe d'annuaire refusés avant suspension, et durée de la suspension.

    SEULE définition de la règle (section 5), appelée par accounts.authentication et accounts.services :
    N = max(1, min(3, S − 2)) et verrou = max(30, W + 5) minutes, S et W étant le seuil et la fenêtre de
    verrouillage de l'annuaire fournis par la DSI. S = 0 (l'annuaire ne verrouille pas) : 3 essais, 30 minutes.
    Valeurs absentes ou illisibles : la règle la plus prudente (1 essai, 30 minutes) ; la fonction est de toute
    façon fermée dans ce cas (config_problems). Ne lève jamais.
    """
    threshold = _parse_number(_setting("RESCO_LDAP_AD_LOCKOUT_THRESHOLD"))
    window = _parse_number(_setting("RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES"))
    if threshold is None:
        return 1, LOCK_FLOOR_MINUTES
    if threshold == 0:
        return MAX_FAILURES, LOCK_FLOOR_MINUTES
    failures = max(1, min(MAX_FAILURES, threshold - 2))
    minutes = max(LOCK_FLOOR_MINUTES, (window or 0) + LOCK_MARGIN_MINUTES)
    return failures, minutes


# ---------------------------------------------------------------------------
# Identifiants d'entrée (« objectGUID:<uuid> » ou « entryUUID:<uuid> »)
# ---------------------------------------------------------------------------


def _parse_external_id(value):
    """Renvoie (attribut, UUID) pour un identifiant épinglé bien formé, sinon None (refus AVANT tout réseau)."""
    if not isinstance(value, str):
        return None
    attribute, separator, text = value.partition(":")
    if not separator or attribute not in ID_ATTRIBUTES or not _UUID_RE.fullmatch(text):
        return None
    return attribute, uuid.UUID(text)


def _format_external_id(attribute, identifier):
    return f"{attribute}:{identifier}"  # str(UUID) est toujours en minuscules


def _filter_value(attribute, identifier):
    """Valeur cherchée dans le filtre. objectGUID est binaire : ses 16 octets, dans l'ordre d'Active Directory
    (UUID « little-endian »), chacun écrit \\xx. entryUUID est un texte : l'UUID canonique."""
    if attribute == "objectGUID":
        return "".join(f"\\{byte:02x}" for byte in identifier.bytes_le)
    return str(identifier)


def _raw_values(entry, name):
    """Valeurs BRUTES (octets) d'un attribut d'une entrée, quelle que soit la casse du nom (piège P12 : jamais
    les valeurs « formatées » par la bibliothèque, qui lèvent ValueError sur une valeur mal formée)."""
    raw = entry.get("raw_attributes") if isinstance(entry, dict) else None
    if not hasattr(raw, "items"):
        return []
    for key, values in raw.items():
        if str(key).lower() == name.lower():
            return list(values) if isinstance(values, (list, tuple)) else [values]
    return []


def _identifier_of(entry, attribute):
    """UUID lu dans l'attribut `attribute` d'une entrée, ou None s'il est absent, multiple ou mal formé."""
    values = _raw_values(entry, attribute)
    if len(values) != 1:
        return None
    value = values[0]
    if attribute == "objectGUID":
        if isinstance(value, bytes) and len(value) == 16:
            return uuid.UUID(bytes_le=value)
        return None
    if isinstance(value, bytes):
        try:
            value = value.decode("ascii")
        except UnicodeDecodeError:
            return None
    if isinstance(value, str) and _UUID_RE.fullmatch(value):
        return uuid.UUID(value)
    return None


def _display_name(entry):
    """Nom affiché à l'administrateur au rattachement : displayName, sinon cn ; sans caractère de contrôle ni de
    mise en forme invisible, 100 caractères au plus. Jamais stocké, jamais journalisé."""
    for name in ("displayName", "cn"):
        values = _raw_values(entry, name)
        if not values:
            continue
        value = values[0]
        text = value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)
        text = "".join(char for char in text if not unicodedata.category(char).startswith("C"))
        text = " ".join(text.split())
        if text:
            return text[:DISPLAY_NAME_MAX]
    return ""


def _ad_category(message):
    """Catégorie d'un refus 49, d'après le sous-code d'Active Directory (journal seulement : annexe B)."""
    match = AD_SUBCODE_RE.search(message) if isinstance(message, str) else None
    if match is None:
        return "password"
    return AD_SUBCODES.get(match.group(1).lower(), "ad_other")


def _code_detail(prefix, code):
    return f"{prefix}_{code}" if 0 <= code <= 9999 else f"{prefix}_other"


# ---------------------------------------------------------------------------
# Bibliothèque ldap3 : import paresseux, connexions, traduction des erreurs
# ---------------------------------------------------------------------------


# Module ldap3, une fois chargé (voir _ldap3).
_library = None


def _ldap3():
    """Importe ldap3 au premier échange seulement : fonction désactivée = bibliothèque jamais chargée (D2).

    pyasn1 0.6 signale à l'import deux alias dépréciés utilisés par ldap3 2.9.1 (piège P14) : ces deux
    avertissements précis sont ignorés ici, pour que l'import réussisse même si les avertissements sont des erreurs.
    """
    global _library
    if _library is None:
        try:
            with warnings.catch_warnings():
                warnings.filterwarnings(
                    "ignore", message=r"(tagMap|typeMap) is deprecated", category=DeprecationWarning
                )
                import ldap3
                import ldap3.core.exceptions  # traduction des erreurs (_classify)
                import ldap3.utils.conv  # échappement des valeurs dans les filtres
                import ldap3.utils.log
        except ImportError:
            raise _Refusal(MISCONFIGURED, "config") from None
        _library = ldap3
    # Piège P18 : le journal interne de ldap3 écrit les échanges, mots de passe compris. Ce module ne l'active
    # jamais ; si quelqu'un d'autre l'a fait, on refuse d'envoyer quoi que ce soit.
    log = _library.utils.log
    if log.get_library_log_detail_level() != log.OFF:
        raise _Refusal(MISCONFIGURED, "config")
    return _library


def _certificate_cause(exc):
    text = str(exc).lower()  # lu pour choisir une catégorie, jamais renvoyé
    for fragment, cause in _CERTIFICATE_CAUSES:
        if fragment in text:
            return cause
    return "tls_other"


def _classify(exc):
    """Traduit une exception en (statut, détail de la liste blanche, disjoncteur). Jamais str(exception) en sortie."""
    if isinstance(exc, _Refusal):
        return exc.status, exc.detail, exc.breaker
    errors = sys.modules.get("ldap3.core.exceptions")
    if errors is not None:
        if isinstance(exc, errors.LDAPInvalidFilterError):
            return MISCONFIGURED, "filter", BREAKER_SERVICE_SECONDS
        if isinstance(exc, errors.LDAPSSLConfigurationError):
            return MISCONFIGURED, "tls_config", 0
    return UNAVAILABLE, _network_cause(exc, errors), BREAKER_NETWORK_SECONDS


def _network_cause(exc, errors):
    # Nom à deux adresses (D15) : ldap3 regroupe les échecs de chaque adresse dans UN LDAPSocketOpenError
    # (« unable to open socket », [(exception, adresse), …]). Chaque tentative est classée ; une cause TLS (contrôleur
    # joint, certificat refusé : à corriger par la DSI) l'emporte sur une panne réseau de l'autre adresse, quel que
    # soit l'ordre des adresses. Sinon, la cause de la première tentative.
    grouped = errors is not None and isinstance(exc, errors.LDAPSocketOpenError) and len(exc.args) > 1
    history = exc.args[1] if grouped else None
    if isinstance(history, list):
        causes = [
            _network_cause(item[0], errors)
            for item in history
            if isinstance(item, tuple) and item and isinstance(item[0], BaseException)
        ]
        for cause in causes:
            if cause in TLS_CAUSES:
                return cause
        if causes:
            return causes[0]
    if isinstance(exc, ssl.SSLCertVerificationError):
        return _certificate_cause(exc)
    if errors is not None and isinstance(exc, errors.LDAPCertificateError):
        return "tls_hostname"  # contrôle de nom de ldap3 (le nôtre, plus strict, est _check_san)
    if isinstance(exc, (ssl.SSLZeroReturnError, ssl.SSLEOFError, ssl.SSLSyscallError)):
        return "network"  # connexion coupée pendant un échange chiffré
    if isinstance(exc, ssl.SSLError) or (errors is not None and isinstance(exc, errors.LDAPStartTLSError)):
        return "tls_other"
    if isinstance(exc, TimeoutError) or (errors is not None and isinstance(exc, errors.LDAPResponseTimeoutError)):
        return "timeout"
    if isinstance(exc, socket.gaierror):
        return "dns"
    if isinstance(exc, OSError):
        return "network"
    # ldap3 signale par ce texte fixe qu'un nom ne se résout en aucune adresse IPv4.
    no_address = errors is not None and isinstance(exc, errors.LDAPSocketOpenError)
    if no_address and exc.args[:1] == ("invalid server address",):
        return "dns"
    return "network"


def _result_from_exception(exc, counts_as_failure=False):
    status, detail, breaker = _classify(exc)
    _trip(breaker, status)
    return DirectoryResult(status, counts_as_failure=counts_as_failure, detail=detail)


def _service_secret():
    return _setting("RESCO_LDAP_BIND_PASSWORD").encode("utf-8")


@sensitive_variables()
def _new_connection(ldap3, config, user, secret, budget):
    """Fabrique durcie, SEUL endroit où ldap3 est paramétré (section 7.3). Aucun échange réseau ici.

    Tls : seule l'autorité de la DSI est acceptée (P2), avec le SNI (P16), sans `version` ni `valid_names` (P9).
    Server : IPv4 seulement (P15), aucune lecture du schéma (P6), aucune référence suivie (P3).
    Connection : liaison simple explicite (P4), jamais automatique (P7), lecture seule, stratégie synchrone,
    mot de passe en octets (P1), délai de réponse fixe (P5).
    """
    # Sans chiffrement (RESCO_LDAP_TLS=non, décision de la DSI) : aucun objet Tls, aucun StartTLS (_establish).
    tls = None
    if config.encrypted:
        tls = ldap3.Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=config.ca_file, sni=config.host)
    server = ldap3.Server(
        config.host,
        port=config.port,
        use_ssl=config.use_ssl,
        tls=tls,
        get_info=ldap3.NONE,
        mode=ldap3.IP_V4_ONLY,
        connect_timeout=budget.connect_timeout(),
        allowed_referral_hosts=[],
    )
    return ldap3.Connection(
        server,
        user=user,
        password=secret,
        authentication=ldap3.SIMPLE,
        auto_bind=False,
        auto_referrals=False,
        raise_exceptions=False,
        receive_timeout=TIMEOUT,
        read_only=True,
        client_strategy=ldap3.SYNC,
    )


def _san_matches(certificate, host):
    """Le certificat porte-t-il `host` dans ses noms alternatifs DNS (SAN) ? Un joker « *.domaine » couvre une
    seule étiquette. Le nom commun (CN) n'est JAMAIS pris en compte, contrairement à ldap3 (piège P17)."""
    host = host.lower()
    for item in certificate.get("subjectAltName", ()):
        if not (isinstance(item, tuple) and len(item) == 2 and item[0] == "DNS" and isinstance(item[1], str)):
            continue
        name = item[1].lower()
        if name == host:
            return True
        if name.startswith("*.") and "." in name[2:] and "." in host and host.split(".", 1)[1] == name[2:]:
            return True
    return False


def _check_san(conn, host):
    sock = getattr(conn, "socket", None)
    getpeercert = getattr(sock, "getpeercert", None)
    certificate = getpeercert() if callable(getpeercert) else None
    if not isinstance(certificate, dict) or not certificate:
        raise _Refusal(UNAVAILABLE, "tls_other", BREAKER_NETWORK_SECONDS)  # aucun certificat vérifié : pas de TLS
    if not _san_matches(certificate, host):
        raise _Refusal(UNAVAILABLE, "tls_hostname", BREAKER_NETWORK_SECONDS)


def _establish(conn, config, budget):
    """Ouvre la connexion chiffrée et vérifiée AVANT toute liaison : LDAPS d'emblée, ou StartTLS sur ldap://.

    StartTLS est demandé sans lecture des informations du serveur et doit répondre « vrai » (P11) ; un refus
    ou un échec arrête tout, sans liaison. Puis contrôle propre du SAN (P17).
    """
    conn.open(read_server_info=False)
    if not config.encrypted:
        return  # RESCO_LDAP_TLS=non : liaison en clair, choisie par la DSI ; rien à vérifier
    if not config.use_ssl:
        budget.check()
        if conn.start_tls(read_server_info=False) is not True:
            raise _Refusal(UNAVAILABLE, "tls_other", BREAKER_NETWORK_SECONDS)
    _check_san(conn, config.host)


def _close(conn):
    """Ferme une connexion (unbind), en ignorant toute erreur. Aucune connexion n'est conservée."""
    if conn is not None:
        with contextlib.suppress(Exception):
            conn.unbind()


def _result_code(conn):
    """Code de résultat de la dernière opération ; pas de réponse lisible = annuaire indisponible."""
    result = getattr(conn, "result", None)
    code = result.get("result") if isinstance(result, dict) else None
    if isinstance(code, int) and not isinstance(code, bool):
        return code
    raise _Refusal(UNAVAILABLE, "network", BREAKER_NETWORK_SECONDS)


def _bind_service(conn, budget):
    """Liaison du compte de service (mot de passe en octets). 49, 50, 53, 8 : refusé (disjoncteur 1 h)."""
    budget.check()
    conn.bind(read_server_info=False)
    code = _result_code(conn)
    if code == CODE_SUCCESS:
        return
    if code in SERVICE_REJECTED_CODES:
        raise _Refusal(SERVICE_REJECTED, _code_detail("bind", code), BREAKER_SERVICE_SECONDS)
    raise _Refusal(UNAVAILABLE, _code_detail("bind", code))


def _resolve_within(config, budget):
    """Résout le nom du contrôleur en temps borné, AVANT que ldap3 ne le fasse elle-même (D15).

    ldap3 2.9.1 ne borne pas la résolution DNS et, quand le nom ne se résout pas, appelle getaddrinfo jusqu'à
    4 fois par ouverture : avec un DNS muet, 8 à 48 secondes selon /etc/resolv.conf, malgré RES_OPTIONS, pendant
    lesquelles un processus gunicorn (qui sert aussi le public) est bloqué. La résolution se fait donc dans un fil
    séparé, abandonné au bout de min(TIMEOUT, reste du budget) : il se termine seul, et le disjoncteur de 30 s
    évite d'en lancer d'autres. Un seul fil à la fois par processus : tant que le précédent n'a pas fini (DNS
    toujours muet), la tentative est refusée aussitôt, sans en lancer un autre. Aucun mot de passe n'est encore
    parti : ce refus ne compte jamais comme un échec.
    """
    global _pending_resolution
    if _pending_resolution is not None and _pending_resolution.is_alive():
        raise _Refusal(UNAVAILABLE, "dns", BREAKER_NETWORK_SECONDS)
    found = []

    def resolve():
        with contextlib.suppress(Exception):  # aucune exception ne doit sortir du fil (elle serait affichée)
            found.extend(_resolve(config.host, config.port))

    timeout = budget.connect_timeout()  # min(3 s, reste du budget) ; budget épuisé : refus « timeout »
    worker = threading.Thread(target=resolve, name="resco-ldap-dns", daemon=True)  # daemon : n'empêche aucun arrêt
    _pending_resolution = worker
    worker.start()
    worker.join(timeout)
    if not found:
        raise _Refusal(UNAVAILABLE, "dns", BREAKER_NETWORK_SECONDS)


@sensitive_variables()
def _service_connection(ldap3, config, budget):
    """Connexion du compte de service : ouverte, vérifiée et liée. À fermer par l'appelant (_close)."""
    _resolve_within(config, budget)
    conn = _new_connection(ldap3, config, config.bind_dn, _service_secret(), budget)
    try:
        _establish(conn, config, budget)
        _bind_service(conn, budget)
    except BaseException:
        _close(conn)
        raise
    return conn


def _search(ldap3, conn, budget, base, search_filter, scope, attributes, size_limit):
    """Recherche ; renvoie (entrées, code). Seules les entrées « searchResEntry » comptent : les références
    (searchResRef) sont ignorées, jamais suivies (pièges P3 et P13)."""
    budget.check()
    conn.search(
        base,
        search_filter,
        search_scope=scope,
        dereference_aliases=ldap3.DEREF_NEVER,
        attributes=attributes,
        size_limit=size_limit,
        time_limit=TIMEOUT,
    )
    code = _result_code(conn)
    response = getattr(conn, "response", None) or []
    entries = [item for item in response if isinstance(item, dict) and item.get("type") == "searchResEntry"]
    return entries, code


def _check_search_code(code):
    """Codes d'une recherche du compte de service (annexe B). 0 et 4 (limite de taille) sont traités par l'appelant."""
    if code in SEARCH_MISCONFIGURED_CODES:
        raise _Refusal(MISCONFIGURED, _code_detail("search", code), BREAKER_SERVICE_SECONDS)
    if code in SEARCH_REJECTED_CODES:
        raise _Refusal(SERVICE_REJECTED, _code_detail("search", code))
    if code not in (CODE_SUCCESS, CODE_SIZE_LIMIT):
        raise _Refusal(UNAVAILABLE, _code_detail("search", code))


def _search_pinned(ldap3, conn, config, pinned, budget):
    """Retrouve l'entrée PAR SON IDENTIFIANT ÉPINGLÉ (jamais par l'e-mail) et renvoie son DN, tel que renvoyé."""
    attribute, identifier = pinned
    search_filter = "(&" + config.user_filter + "(" + attribute + "=" + _filter_value(attribute, identifier) + "))"
    entries, code = _search(
        ldap3, conn, budget, config.base_dn, search_filter, ldap3.SUBTREE, [attribute], ID_SEARCH_SIZE_LIMIT
    )
    _check_search_code(code)
    if code == CODE_SIZE_LIMIT or len(entries) > 1:
        raise _Refusal(MISCONFIGURED, "duplicate")  # un identifiant est unique : jamais de choix arbitraire
    if not entries:
        raise _Refusal(NOT_FOUND)
    dn = entries[0].get("dn")
    # Le DN servira tel quel à la liaison de l'agent (jamais un DN construit à partir d'une saisie : P10).
    if not isinstance(dn, str) or not dn.strip() or "\x00" in dn:
        raise _Refusal(MISCONFIGURED, "no_identifier")
    if _identifier_of(entries[0], attribute) != identifier:
        raise _Refusal(MISCONFIGURED, "no_identifier")
    return dn


def _reread_status(ldap3, conn, dn, pinned, budget):
    """Relecture de sa propre entrée par l'agent (D16) : prouve que la liaison est authentifiée.

    Relecture impossible (code, aucune entrée, attribut illisible) : indisponible, pas un détournement de compte.
    """
    attribute, identifier = pinned
    entries, code = _search(ldap3, conn, budget, dn, "(objectClass=*)", ldap3.BASE, [attribute], 1)
    if code != CODE_SUCCESS or len(entries) != 1:
        raise _Refusal(UNAVAILABLE, _code_detail("reread", code))
    found = _identifier_of(entries[0], attribute)
    if found is None:
        raise _Refusal(UNAVAILABLE, "reread_0")
    return OK if found == identifier else IDENTITY_MISMATCH


# ---------------------------------------------------------------------------
# Fonctions publiques
# ---------------------------------------------------------------------------


def _password_bytes(password):
    """Octets UTF-8 du mot de passe, SANS normalisation (P1) ; None s'il est vide, fait d'espaces ou contient NUL."""
    if not isinstance(password, str) or not password.strip() or "\x00" in password:
        return None
    try:
        return password.encode("utf-8")
    except UnicodeEncodeError:  # caractère impossible à transmettre (moitié de paire de substitution)
        return None


class _Attempt:
    """Où en est la liaison de l'agent : décide si un échec compte dans le budget d'échecs (section 8.3)."""

    def __init__(self):
        self.sent = False  # le mot de passe a peut-être quitté l'application
        self.accepted = False  # l'annuaire a accepté la liaison (code 0)

    def counts(self):
        return self.sent and not self.accepted


@sensitive_variables("password")
def authenticate(external_id, password):
    """Vérifie le mot de passe d'annuaire de l'entrée épinglée `external_id`. Ne lève JAMAIS (section 7.2).

    À n'appeler qu'après un code de double authentification valable ou un lien d'activation valable (4.1).
    `counts_as_failure` est vrai dès que le mot de passe est parti et que l'annuaire n'a pas dit qu'il était bon
    (refus, ou sort inconnu : délai, coupure, exception) ; faux pour toute erreur certainement antérieure à l'envoi.
    """
    attempt = _Attempt()
    try:
        return _authenticate(external_id, password, attempt)
    except Exception as exc:  # filet de sécurité : aucune exception ne sort de ce module
        return _result_from_exception(exc, counts_as_failure=attempt.counts())


@sensitive_variables()
def _authenticate(external_id, password, attempt):
    config = _usable_config()
    if config is None:
        return DirectoryResult(MISCONFIGURED, detail="config")
    # L'invariant « pas d'identifiant épinglé, pas de liaison » est porté ici, avant tout réseau.
    pinned = _parse_external_id(external_id)
    if pinned is None:
        return DirectoryResult(MISCONFIGURED, detail="external_id")
    secret = _password_bytes(password)
    if secret is None:
        return DirectoryResult(BAD_CREDENTIALS)  # rien n'est parti : ne compte pas
    if _breaker_open():
        return _breaker_result()
    service = agent = None
    try:
        ldap3 = _ldap3()
        budget = _Budget()
        service = _service_connection(ldap3, config, budget)
        dn = _search_pinned(ldap3, service, config, pinned, budget)
        _close(service)  # une seule connexion ouverte à la fois
        service = None
        _resolve_within(config, budget)  # DNS tombé entre les deux connexions : refus borné, avant tout envoi
        agent = _new_connection(ldap3, config, dn, secret, budget)
        _establish(agent, config, budget)
        budget.check()
        attempt.sent = True  # à partir d'ici, tout échec compte (le mot de passe a pu partir)
        agent.bind(read_server_info=False)
        code = _result_code(agent)
        if code == CODE_INVALID_CREDENTIALS:
            category = _ad_category(agent.result.get("message"))
            return DirectoryResult(BAD_CREDENTIALS, counts_as_failure=True, detail=category)
        if code != CODE_SUCCESS:
            return DirectoryResult(UNAVAILABLE, counts_as_failure=True, detail=_code_detail("agent_bind", code))
        attempt.accepted = True
        status = _reread_status(ldap3, agent, dn, pinned, budget)
        if status == OK:
            return DirectoryResult(OK, external_id=_format_external_id(*pinned))
        return DirectoryResult(IDENTITY_MISMATCH)
    except Exception as exc:
        return _result_from_exception(exc, counts_as_failure=attempt.counts())
    finally:
        _close(service)
        _close(agent)


def lookup(address):
    """Rattachement par l'administrateur : cherche l'entrée dont RESCO_LDAP_LOGIN_ATTRIBUTE vaut `address`.

    Renvoie found (identifiant préféré objectGUID puis entryUUID, et nom affiché), not_found, ambiguous (jamais
    de choix arbitraire), ou un statut d'erreur. Aucune liaison de l'agent. Ne lève JAMAIS.
    """
    try:
        return _lookup(address)
    except Exception as exc:  # filet de sécurité
        return _result_from_exception(exc)


@sensitive_variables()
def _lookup(address):
    config = _usable_config()
    if config is None:
        return DirectoryResult(MISCONFIGURED, detail="config")
    address = address.strip() if isinstance(address, str) else ""
    if not address or len(address) > 254 or _has_control_characters(address):
        return DirectoryResult(NOT_FOUND)
    if _breaker_open():
        return _breaker_result()
    service = None
    try:
        ldap3 = _ldap3()
        budget = _Budget()
        service = _service_connection(ldap3, config, budget)
        value = ldap3.utils.conv.escape_filter_chars(address)  # * ( ) \ et NUL échappés
        search_filter = "(&" + config.user_filter + "(" + config.login_attribute + "=" + value + "))"
        entries, code = _search(
            ldap3, service, budget, config.base_dn, search_filter, ldap3.SUBTREE, LOOKUP_ATTRIBUTES, LOOKUP_SIZE_LIMIT
        )
        _check_search_code(code)
        if code == CODE_SIZE_LIMIT or len(entries) > 1:
            return DirectoryResult(AMBIGUOUS)
        if not entries:
            return DirectoryResult(NOT_FOUND)
        for attribute in ID_ATTRIBUTES:
            identifier = _identifier_of(entries[0], attribute)
            if identifier is not None:
                return DirectoryResult(
                    FOUND,
                    external_id=_format_external_id(attribute, identifier),
                    display_name=_display_name(entries[0]),
                )
        return DirectoryResult(MISCONFIGURED, detail="no_identifier")
    except Exception as exc:
        return _result_from_exception(exc)
    finally:
        _close(service)


def find_entry(external_id):
    """L'entrée épinglée existe-t-elle encore (et satisfait-elle le filtre) ? Lecture seule, sans liaison de
    l'agent : sert à la revue des départs (`ldap_check --comptes`). Ne lève JAMAIS."""
    try:
        return _find_entry(external_id)
    except Exception as exc:  # filet de sécurité
        return _result_from_exception(exc)


@sensitive_variables()
def _find_entry(external_id):
    config = _usable_config()
    if config is None:
        return DirectoryResult(MISCONFIGURED, detail="config")
    pinned = _parse_external_id(external_id)
    if pinned is None:
        return DirectoryResult(MISCONFIGURED, detail="external_id")
    if _breaker_open():
        return _breaker_result()
    service = None
    try:
        ldap3 = _ldap3()
        budget = _Budget()
        service = _service_connection(ldap3, config, budget)
        _search_pinned(ldap3, service, config, pinned, budget)
        return DirectoryResult(FOUND, external_id=_format_external_id(*pinned))
    except Exception as exc:
        return _result_from_exception(exc)
    finally:
        _close(service)


# ---------------------------------------------------------------------------
# Diagnostic pour `ldap_check` (section 14)
# ---------------------------------------------------------------------------

# Explication, pour le terminal de `ldap_check` SEULEMENT, de chaque valeur de `detail` (jamais affichée à
# l'agent sur le site). Textes fixes : jamais le message brut de l'annuaire ou de la bibliothèque.
CAUSE_ADVICE = {
    "tls_expired": "certificat du contrôleur (ou d'une autorité de la chaîne) expiré\u00a0: la DSI doit le renouveler.",
    "tls_unknown_ca": (
        "autorité inconnue\u00a0: RESCO_LDAP_CA_FILE doit contenir l'autorité racine ET les intermédiaires qui "
        "ont signé le certificat du contrôleur."
    ),
    "tls_hostname": (
        "nom d'hôte absent du SAN du certificat, ou certificat sans SAN (CN seul)\u00a0: le certificat doit porter le "
        "nom de RESCO_LDAP_URI dans ses noms alternatifs DNS\u00a0; à régénérer par la DSI."
    ),
    "tls_weak_digest": "signature SHA-1 trop faible\u00a0: la DSI doit réémettre le certificat signé en SHA-256.",
    "tls_weak_key": "clé RSA trop courte (1024 bits)\u00a0: il faut une clé d'au moins 2048 bits.",
    "tls_strict": (
        "certificat ou autorité non conforme (par exemple autorité sans identifiant de clé, AKI)\u00a0: à régénérer."
    ),
    "tls_other": "échec de la négociation TLS (StartTLS refusé, version trop ancienne, service non chiffré\u00a0?).",
    "tls_config": "fichier d'autorité inutilisable (RESCO_LDAP_CA_FILE).",
    "timeout": "délai dépassé\u00a0: contrôleur muet ou pare-feu qui ignore les paquets.",
    "network": "connexion impossible\u00a0: port fermé, pare-feu ou contrôleur éteint.",
    "dns": "le nom ne se résout en aucune adresse IPv4\u00a0: vérifiez /etc/hosts ou le DNS.",
    "breaker": "disjoncteur ouvert après une panne récente\u00a0: réessayez dans un moment.",
    "config": "configuration fautive (voir l'étape « configuration »).",
    "external_id": "identifiant d'annuaire épinglé absent ou mal formé\u00a0: reliez de nouveau le compte.",
    "filter": "filtre refusé (RESCO_LDAP_USER_FILTER)\u00a0: erreur de syntaxe détectée avant tout envoi.",
    "duplicate": "plusieurs entrées portent le même identifiant\u00a0: à corriger par la DSI.",
    "no_identifier": "entrée sans identifiant lisible (objectGUID ou entryUUID)\u00a0: droits de lecture\u00a0?",
    "search_10": "référence reçue\u00a0: la base désigne une autre partition ou un autre serveur.",
    "search_32": "base introuvable (RESCO_LDAP_BASE_DN), ou invisible pour le compte de service.",
    "search_50": "droits de lecture insuffisants pour le compte de service.",
    "search_53": "le serveur refuse la recherche (compte de service non authentifié\u00a0?).",
    "password": "mot de passe incorrect (ou compte inconnu de l'annuaire).",
    "ad_expired": "mot de passe ou compte expiré dans l'annuaire.",
    "ad_must_change": "mot de passe à changer à la prochaine ouverture de session Windows.",
    "ad_locked": "compte verrouillé dans l'annuaire (déblocage par la DSI).",
    "ad_disabled": "compte désactivé dans l'annuaire.",
    "ad_logon_hours": "connexion hors des heures autorisées par l'annuaire.",
    "ad_workstation": "poste non autorisé (restriction « Se connecter à » du compte).",
    "ad_other": "restriction de compte dans l'annuaire.",
}


def _advice(detail):
    """Explication en français d'une valeur de `detail` (terminal de `ldap_check` seulement)."""
    if detail in CAUSE_ADVICE:
        return CAUSE_ADVICE[detail]
    step, _, code = detail.rpartition("_")
    if step == "bind" and code in ("8", "49", "50", "53"):
        return f"compte de service refusé (code {code})\u00a0: mot de passe changé, compte verrouillé ou expiré\u00a0?"
    if step == "bind":
        return f"réponse inattendue du contrôleur à la liaison du compte de service (code {code})."
    if step == "search":
        return f"code de résultat inattendu à la recherche ({code}), voir l'annexe B de la conception."
    if step == "agent_bind":
        return f"code de résultat inattendu à la liaison de l'agent ({code})."
    if step == "reread":
        return f"l'agent ne peut pas relire sa propre entrée (code {code})\u00a0: droits de lecture à corriger (DSI)."
    return "refus de l'annuaire."


def _short_id(external_id):
    """« objectGUID:f31915d1… » : jamais l'identifiant entier à l'écran."""
    attribute, _, text = external_id.partition(":")
    return f"{attribute}:{text[:8]}…" if text else ""


def _resolve(host, port):
    """Adresses IPv4 du contrôleur (étape « résolution » ; remplacée par les tests)."""
    return socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)


def diagnose(address=None, password=None, accounts=None):
    """Contrôles pas à pas pour `ldap_check`. Renvoie une liste de Step ; ne lève JAMAIS.

    Ferme d'abord les disjoncteurs de CE processus (ceux du service ne sont pas touchés). S'arrête à la première
    étape en échec parmi configuration, résolution, transport, compte de service et recherche d'essai.
    `address` : rattachement d'essai (lookup) ; avec `password` : liaison réelle d'essai (authenticate) — les
    garde-fous (confirmation, limite, journal) sont ceux de la commande. `accounts` : identifiants épinglés des
    comptes annuaire de l'application, vérifiés un par un par find_entry (revue des départs).
    """
    steps = []
    try:
        _diagnose(steps, address, password, accounts)
    except Exception as exc:  # filet de sécurité : l'erreur imprévue devient une étape en échec
        steps.append(Step("erreur", STEP_ERROR, f"Erreur imprévue pendant le diagnostic ({type(exc).__name__})."))
    return steps


def _diagnose(steps, address, password, accounts):
    reset_state()
    if not is_enabled():
        message = "Connexion par l'annuaire désactivée (RESCO_LDAP_URI vide)\u00a0: rien à vérifier."
        steps.append(Step("configuration", STEP_INFO, message))
        return
    problems = config_problems()
    if problems:
        steps.extend(Step("configuration", STEP_ERROR, problem) for problem in problems)
        return
    config = _usable_config()
    failures, minutes = lock_policy()
    mode = _mode(config)
    steps.append(
        Step(
            "configuration",
            STEP_OK,
            f"Configuration complète\u00a0: {config.host}, port {config.port}, {mode}. Suspension de l'accès par "
            f"l'annuaire après {failures} mot(s) de passe refusé(s), pendant {minutes} minutes.",
        )
    )
    if _parse_number(_setting("RESCO_LDAP_AD_LOCKOUT_THRESHOLD")) == 3:
        steps.append(
            Step(
                "configuration",
                STEP_WARNING,
                "Seuil de l'annuaire à 3\u00a0: une seule erreur de mot de passe suspend l'agent. Demandez à la DSI "
                "un seuil d'au moins 5.",
            )
        )
    if config.encrypted:
        _authority_step(steps, config)
    else:
        steps.append(Step("autorite", STEP_WARNING, PLAINTEXT_WARNING))
    if not _resolution_step(steps, config):
        return
    try:
        ldap3 = _ldap3()
    except _Refusal:
        steps.append(Step("transport", STEP_ERROR, "Bibliothèque ldap3 absente, ou son journal interne est activé."))
        return
    if not _server_steps(steps, ldap3, config):
        return
    if "memberof" in config.user_filter.lower():
        steps.append(Step("recette", STEP_OK, "Le filtre exige l'appartenance à un groupe (memberOf)."))
    else:
        steps.append(
            Step(
                "recette",
                STEP_WARNING,
                "Le filtre ne contient aucun critère de groupe (memberOf)\u00a0: toute entrée de la base peut être "
                "rattachée. Un groupe d'admission est recommandé en production.",
            )
        )
    if address:
        _address_steps(steps, address, password)
    if accounts is not None:
        for external_id in accounts:
            _account_step(steps, external_id)


def _authority_step(steps, config):
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=config.ca_file)
        certificates = context.get_ca_certs()
    except (OSError, ValueError):  # ssl.SSLError est un OSError
        steps.append(Step("autorite", STEP_ERROR, "Fichier d'autorité illisible (RESCO_LDAP_CA_FILE)."))
        return
    expiries = [ssl.cert_time_to_seconds(cert["notAfter"]) for cert in certificates if cert.get("notAfter")]
    if not certificates or not expiries:
        steps.append(Step("autorite", STEP_ERROR, "Le fichier d'autorité ne contient aucune autorité."))
        return
    days = int((min(expiries) - _wall_clock()) // 86400)
    count = len(certificates)
    summary = f"Fichier d'autorité\u00a0: {count} autorité(s), expiration la plus proche dans {days} jour(s)."
    if days < 0:
        steps.append(Step("autorite", STEP_ERROR, summary + " Une autorité a expiré\u00a0: à remplacer."))
    elif days < 30:
        steps.append(Step("autorite", STEP_WARNING, summary + " À renouveler avant l'expiration."))
    else:
        steps.append(Step("autorite", STEP_OK, summary))


def _resolution_step(steps, config):
    started = _clock()
    try:
        addresses = sorted({info[4][0] for info in _resolve(config.host, config.port)})
    except OSError:
        addresses = []
    elapsed = int((_clock() - started) * 1000)
    if not addresses:
        steps.append(Step("resolution", STEP_ERROR, f"{config.host}\u00a0: {CAUSE_ADVICE['dns']}"))
        return False
    summary = f"Résolution de {config.host}\u00a0: {len(addresses)} adresse(s) IPv4 en {elapsed} ms."
    warnings_found = []
    if elapsed > 200:
        warnings_found.append("résolution lente\u00a0: inscrivez le contrôleur dans /etc/hosts")
    if len(addresses) > 2:
        warnings_found.append("plus de 2 adresses\u00a0: chaque adresse injoignable coûte 3 secondes")
    if warnings_found:
        steps.append(Step("resolution", STEP_WARNING, summary + " Attention, " + "\u00a0; ".join(warnings_found) + "."))
    else:
        steps.append(Step("resolution", STEP_OK, summary))
    return True


def _mode(config):
    if not config.encrypted:
        return "sans chiffrement (RESCO_LDAP_TLS=non)"
    return "LDAPS" if config.use_ssl else "StartTLS"


PLAINTEXT_WARNING = (
    "Connexion SANS chiffrement (RESCO_LDAP_TLS=non, décision de la DSI)\u00a0: le mot de passe du compte de service "
    "et celui de chaque agent qui se connecte circulent en clair entre ce serveur et le contrôleur. Dès que le "
    "contrôleur a un certificat valable, passez en ldaps:// et videz RESCO_LDAP_TLS."
)


def _transport_summary(conn, config):
    """(niveau, message) décrivant la connexion chiffrée : version TLS, noms du certificat, expiration."""
    if not config.encrypted:
        return STEP_WARNING, f"Connexion ouverte vers {config.host}, port {config.port}, sans chiffrement."
    sock = conn.socket
    certificate = sock.getpeercert() or {}
    names = [value for kind, value in certificate.get("subjectAltName", ()) if kind == "DNS"]
    version = sock.version() if callable(getattr(sock, "version", None)) else None
    days = int((ssl.cert_time_to_seconds(certificate["notAfter"]) - _wall_clock()) // 86400)
    mode = "StartTLS" if not config.use_ssl else "LDAPS"
    message = (
        f"Connexion {mode} vérifiée ({version or 'TLS'})\u00a0: certificat pour {', '.join(names)} (SAN DNS présent), "
        f"expire dans {days} jour(s)."
    )
    if days < 30:
        return STEP_WARNING, message + " À renouveler par la DSI avant l'expiration."
    return STEP_OK, message


@sensitive_variables()
def _server_steps(steps, ldap3, config):
    """Étapes transport, compte de service et recherche d'essai, sur une même connexion de service."""
    budget = _Budget()
    conn = None
    try:
        try:
            conn = _new_connection(ldap3, config, config.bind_dn, _service_secret(), budget)
            _establish(conn, config, budget)
        except Exception as exc:
            result = _result_from_exception(exc)
            steps.append(Step("transport", STEP_ERROR, "Transport\u00a0: " + _advice(result.detail), result=result))
            return False
        try:
            level, message = _transport_summary(conn, config)
        except Exception:  # informations facultatives : la connexion elle-même est vérifiée
            level, message = STEP_OK, "Connexion chiffrée vérifiée (SAN DNS présent)."
        steps.append(Step("transport", level, message))
        started = _clock()
        try:
            _bind_service(conn, budget)
        except Exception as exc:
            result = _result_from_exception(exc)
            message = "Compte de service\u00a0: " + _advice(result.detail)
            if result.detail == "bind_8" and not config.encrypted:
                message += (
                    " Le code 8 répond ici à une liaison en clair\u00a0: le contrôleur exige une connexion signée ou "
                    "chiffrée (stratégie « exigences de signature du serveur LDAP » de la DSI). Il faut alors un "
                    "certificat valable sur le contrôleur et une adresse ldaps://."
                )
            steps.append(Step("compte_service", STEP_ERROR, message, result=result))
            return False
        elapsed = int((_clock() - started) * 1000)
        steps.append(Step("compte_service", STEP_OK, f"Liaison du compte de service acceptée en {elapsed} ms."))
        return _test_search_step(steps, ldap3, conn, config, budget)
    finally:
        _close(conn)


def _test_search_step(steps, ldap3, conn, config, budget):
    """Recherche d'essai avec le VRAI filtre (une entrée au plus, aucun attribut lu)."""
    started = _clock()
    try:
        entries, code = _search(ldap3, conn, budget, config.base_dn, config.user_filter, ldap3.SUBTREE, ["1.1"], 1)
    except Exception as exc:
        result = _result_from_exception(exc)
        steps.append(Step("recherche", STEP_ERROR, "Recherche d'essai\u00a0: " + _advice(result.detail), result=result))
        return False
    elapsed = int((_clock() - started) * 1000)
    if code == CODE_SIZE_LIMIT or (code == CODE_SUCCESS and entries):
        message = f"Recherche d'essai\u00a0: base trouvée, filtre accepté, en {elapsed} ms."
        steps.append(Step("recherche", STEP_OK, message))
        return True
    if code == CODE_SUCCESS:
        # Code 0 mais AUCUNE entrée : groupe d'admission encore vide (cas le plus probable à la mise en service : la
        # DSI vient de le créer), renommé ou mal écrit, base vide, filtre mal formé que la bibliothèque laisse partir
        # (« (=x) »), ou entrées illisibles pour le compte de service. Tous les agents seraient refusés (« plus
        # reconnu »), sans aucun événement d'alerte : c'est un échec, pas un avertissement.
        message = (
            "Recherche d'essai\u00a0: base trouvée, mais le filtre ne retient AUCUNE entrée (groupe d'admission "
            "vide ou mal nommé, base, ou droits de lecture du compte de service à vérifier)\u00a0: tous les agents "
            "seraient refusés."
        )
        steps.append(Step("recherche", STEP_ERROR, message))
        return False
    steps.append(Step("recherche", STEP_ERROR, "Recherche d'essai\u00a0: " + _advice(_code_detail("search", code))))
    return False


_STATUS_TEXT = {
    NOT_FOUND: "aucune entrée ne correspond (ou l'agent n'est pas dans le groupe d'accès).",
    AMBIGUOUS: "plusieurs entrées correspondent\u00a0: le rattachement sera refusé.",
    UNAVAILABLE: "annuaire indisponible",
    SERVICE_REJECTED: "compte de service refusé",
    MISCONFIGURED: "configuration fautive",
    IDENTITY_MISMATCH: "identifiant relu différent de l'identifiant épinglé.",
}


@sensitive_variables("password")
def _address_steps(steps, address, password):
    result = lookup(address)
    if result.status == FOUND:
        steps.append(
            Step(
                "email",
                STEP_OK,
                f"Entrée trouvée\u00a0: « {result.display_name} », identifiant {_short_id(result.external_id)}",
                result=result,
            )
        )
    else:
        level = STEP_WARNING if result.status in (NOT_FOUND, AMBIGUOUS) else STEP_ERROR
        steps.append(Step("email", level, "Recherche de l'adresse\u00a0: " + _status_message(result), result=result))
        return
    if not password:
        return
    checked = authenticate(result.external_id, password)
    if checked.status == OK:
        message = "Mot de passe accepté par l'annuaire, identité relue."
        steps.append(Step("mot_de_passe", STEP_OK, message, result=checked))
    elif checked.status == BAD_CREDENTIALS:
        reason = f"{_advice(checked.detail)} (catégorie {checked.detail})" if checked.detail else "mot de passe vide."
        message = f"Mot de passe refusé par l'annuaire\u00a0: {reason}"
        steps.append(Step("mot_de_passe", STEP_ERROR, message, result=checked))
    else:
        message = "Essai de liaison\u00a0: " + _status_message(checked)
        steps.append(Step("mot_de_passe", STEP_ERROR, message, result=checked))


def _status_message(result):
    text = _STATUS_TEXT.get(result.status, result.status)
    if result.detail:
        return f"{text} ({result.detail})\u00a0: {_advice(result.detail)}"
    return text


def _account_step(steps, external_id):
    result = find_entry(external_id)
    if result.status == FOUND:
        steps.append(Step("compte", STEP_OK, "Entrée présente dans l'annuaire.", result=result, subject=external_id))
    elif result.status == NOT_FOUND:
        steps.append(
            Step(
                "compte",
                STEP_WARNING,
                "Entrée introuvable\u00a0: départ, retrait du groupe d'accès ou entrée recréée\u00a0?",
                result=result,
                subject=external_id,
            )
        )
    else:
        message = "Vérification impossible\u00a0: " + _status_message(result)
        steps.append(Step("compte", STEP_ERROR, message, result=result, subject=external_id))
