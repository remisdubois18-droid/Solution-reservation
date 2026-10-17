"""Fournisseur d'identité de la collectivité (OpenID Connect, Microsoft Entra ID) : le SEUL fichier qui lui parle.

Référence : docs/cadrage/06-connexion-oidc.md.

Ce que fait ce fichier :
- `new_flow()` et `authorization_url(flow, reauthenticate)` : départ vers la page de connexion du fournisseur ;
- `redeem(code, flow, reauthenticate)` : au retour, échange du code contre le jeton d'identité, puis validation
  complète du jeton (signature RS256, émetteur, audience, dates, nonce, locataire) ; renvoie l'identifiant épinglé de
  l'agent. `reauthenticate` (activation par le lien reçu par e-mail) : authentification Microsoft faite pendant CETTE
  tentative, exigée et vérifiée (`auth_time`) ;
- `external_id_from_input(texte)` : identifiant épinglé à partir de l'« ID d'objet » saisi par l'administrateur ;
- `diagnose()` : contrôles pas à pas pour la commande `oidc_check` ;
- `is_enabled()`, `config_problems()`, `trust_mfa_problem()`, `redirect_uri()`, `reset_state()`.

Règles de ce fichier (chacune est couverte par un test, accounts/tests/test_oidc*.py) :
- uniquement la bibliothèque standard de Python : aucune dépendance de plus (décision O1) ;
- aucune lecture ni écriture en base, aucun journal : on reçoit des chaînes, on renvoie un OidcResult. Retrouver le
  compte, journaliser et connecter est le travail de accounts/views_oidc.py ;
- authorization_url, redeem et diagnose ne lèvent JAMAIS d'exception ; tout ce qui n'est pas prévu est un refus ;
- `detail` ne contient qu'une valeur des listes blanches ci-dessous : jamais un jeton, un code, le secret client,
  une adresse ni le texte d'une exception ;
- HTTPS seulement, certificat vérifié, aucune redirection suivie, tous les échanges avec l'hôte de l'émetteur, délais
  et tailles bornés, résolution du nom comprise.
"""

import base64
import binascii
import contextlib
import hashlib
import hmac
import http.client
import json
import os
import re
import secrets
import socket
import ssl
import threading
import time
import unicodedata
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.urls import reverse
from django.views.decorators.debug import sensitive_variables

# ---------------------------------------------------------------------------
# Constantes (fixées dans le code, jamais en réglage)
# ---------------------------------------------------------------------------

TIMEOUT = 5  # secondes : ouverture d'une connexion, puis chaque lecture
ATTEMPT_BUDGET_SECONDS = 10  # durée totale d'un départ ou d'un retour, vérifiée avant chaque échange
BREAKER_SECONDS = 30  # disjoncteur après une panne réseau, TLS ou un délai dépassé
DISCOVERY_TTL_SECONDS = 3600  # document de découverte et clés gardés une heure en mémoire
JWKS_REFRESH_MIN_SECONDS = 60  # clé inconnue : les clés sont rechargées, au plus une fois par minute
MAX_DOCUMENT_BYTES = 1_000_000  # découverte, clés, réponse du point de jeton
MAX_TOKEN_CHARS = 16_000  # un jeton d'identité d'Entra ID fait 1 à 3 ko
MAX_CODE_CHARS = 8_000  # code d'autorisation reçu dans l'adresse de retour
MAX_CA_FILE_BYTES = 1_000_000
CLOCK_SKEW_SECONDS = 120  # tolérance d'horloge entre ce serveur et le fournisseur
MAX_TOKEN_AGE_SECONDS = 600  # un jeton d'identité est utilisé aussitôt émis
FLOW_SECONDS = 600  # durée de vie d'une tentative (départ → retour)
MIN_RSA_BITS = 2048
MAX_RSA_BITS = 8192
SCOPES = "openid profile"  # « profile » : nécessaire pour recevoir « oid » (Entra ID)
RSA_EXPONENT = 65537  # exposant public de toutes les clés de signature d'Entra ID (« AQAB »)
MAX_PROXY_REPLY_BYTES = 8192  # réponse du proxy sortant à la demande de tunnel (CONNECT)
SECRET_WARNING_DAYS = 30  # avertissement avant l'expiration du secret client

ENTRA_HOST = "login.microsoftonline.com"
# Locataire « comptes Microsoft personnels » d'Entra ID : jamais accepté.
ENTRA_CONSUMERS_TENANT = "9188040d-6c67-4c5b-b112-36a304b66dad"

# Préfixe DigestInfo de SHA-256 (RFC 8017, section 9.2, note 1).
_SHA256_DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")

# ---------------------------------------------------------------------------
# Statuts et listes blanches de `detail`
# ---------------------------------------------------------------------------

OK = "ok"
UNAVAILABLE = "unavailable"  # réseau, DNS, TLS, délai, disjoncteur, réponse inattendue du fournisseur
MISCONFIGURED = "misconfigured"  # réglages fautifs, découverte incohérente, secret client refusé
PROVIDER_REFUSED = "provider_refused"  # le point de jeton refuse le code (expiré, déjà utilisé…)
INVALID_TOKEN = "invalid_token"  # jeton d'identité refusé par une vérification : possible attaque
STATUSES = (OK, UNAVAILABLE, MISCONFIGURED, PROVIDER_REFUSED, INVALID_TOKEN)

NETWORK_CAUSES = (
    "timeout",
    "network",
    "dns",
    "tls",
    "breaker",
    "http_status",
    "redirect",
    "too_large",
    "bad_json",
)
CONFIG_CAUSES = (
    "config",
    "issuer_mismatch",
    "endpoint",
    "jwks",
    "invalid_client",
    "unauthorized_client",
)
TOKEN_CHECKS = (
    "format",
    "alg",
    "header",
    "kid",
    "key",
    "signature",
    "iss",
    "aud",
    "azp",
    "exp",
    "nbf",
    "iat",
    "nonce",
    "tid",
    "oid",
    "sub",
    "guest",
    "ver",
    "acct",
    "auth_time",
)
# Erreurs normalisées d'OAuth 2.0 (RFC 6749, sections 4.1.2.1 et 5.2) et d'OpenID Connect Core (section 3.1.2.6).
PROVIDER_ERRORS = (
    "access_denied",
    "invalid_request",
    "invalid_grant",
    "invalid_scope",
    "unauthorized_client",
    "unsupported_response_type",
    "server_error",
    "temporarily_unavailable",
    "interaction_required",
    "login_required",
    "account_selection_required",
    "consent_required",
    "other",
)

# Diagnostic (oidc_check)
STEP_OK = "ok"
STEP_INFO = "info"
STEP_WARNING = "warning"
STEP_ERROR = "error"

_GUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_B64URL_RE = re.compile(r"[A-Za-z0-9_-]*")
_HOST_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*")
_CLIENT_ID_RE = re.compile(r"[\x21-\x7e]{1,200}")
_ACRS_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
_SHA256_HEX_RE = re.compile(r"[0-9a-f]{64}")
# Hôtes acceptés en http pour l'adresse de retour (développement, tests) : partout ailleurs, https.
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "testserver")


@dataclass(frozen=True)
class OidcResult:
    """Résultat d'un échange avec le fournisseur.

    - `status` : une valeur de STATUSES ; `detail` : une valeur des listes blanches (journal seulement) ;
    - `url` : adresse du fournisseur où envoyer le navigateur (authorization_url) ;
    - `external_id` : identifiant épinglé de l'agent (redeem, statut « ok ») ;
    - `mfa_trusted` : vrai seulement si RESCO_OIDC_TRUST_MFA est réglé ET que le jeton prouve une authentification
      multifacteur (redeem, statut « ok »). Faux par défaut : le code de l'application est alors demandé.
    """

    status: str
    detail: str = ""
    url: str = ""
    external_id: str = ""
    mfa_trusted: bool = False


@dataclass(frozen=True)
class DiagnosticStep:
    """Une ligne du diagnostic de `oidc_check` : `name`, `level` (ok, info, warning, error), `message` en français."""

    name: str
    level: str
    message: str


class _Refusal(Exception):
    """Arrêt anticipé d'un échange, avec le statut à renvoyer. Usage interne : jamais propagé hors du module."""

    def __init__(self, status, detail="", breaker=False):
        super().__init__(status)
        self.status = status
        self.detail = detail
        self.breaker = breaker


def is_known_detail(value):
    """Vrai si `value` appartient à une liste blanche de `detail` (chaîne vide comprise)."""
    return value == "" or value in NETWORK_CAUSES + CONFIG_CAUSES + TOKEN_CHECKS + PROVIDER_ERRORS


# ---------------------------------------------------------------------------
# État en mémoire, par processus : disjoncteur et caches (remis à zéro par un redémarrage)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_blocked_until = 0.0
_discovery = None  # (instant de lecture, émetteur, document)
_jwks = None  # (instant de lecture, adresse des clés, {kid: (n, e)})
_pending_resolution = None  # fil de résolution DNS encore en cours (un seul à la fois)


def _clock():
    """Horloge monotone (les tests la remplacent pour simuler le temps qui passe)."""
    return time.monotonic()


def _now():
    """Heure réelle en secondes, comparée aux dates du jeton (remplacée par les tests)."""
    return time.time()


def reset_state():
    """Ferme le disjoncteur et vide les caches de ce processus (tests, commande oidc_check)."""
    global _blocked_until, _discovery, _jwks, _pending_resolution
    with _lock:
        _blocked_until = 0.0
        _discovery = None
        _jwks = None
        _pending_resolution = None


def _trip():
    global _blocked_until
    with _lock:
        _blocked_until = max(_blocked_until, _clock() + BREAKER_SECONDS)


class _Budget:
    """Budget de temps d'un départ ou d'un retour (10 s), vérifié avant chaque échange."""

    def __init__(self):
        self.deadline = _clock() + ATTEMPT_BUDGET_SECONDS

    def timeout(self):
        remaining = self.deadline - _clock()
        if remaining <= 0:
            raise _Refusal(UNAVAILABLE, "timeout", breaker=True)
        return min(TIMEOUT, remaining)


# ---------------------------------------------------------------------------
# Configuration (réglages RESCO_OIDC_* bruts, convertis ici)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Config:
    """Réglages convertis. Le secret client n'y figure pas (il est lu au moment de l'échange du code)."""

    issuer: str
    host: str
    port: int
    client_id: str
    tenant_id: str  # vide pour un fournisseur autre qu'Entra ID
    ca_file: str
    proxy: tuple  # (hôte, port) du proxy sortant, ou () pour une connexion directe


def is_enabled():
    """La fonction existe-t-elle ? Même expression que core.context_processors (oidc_enabled) : émetteur non vide."""
    return bool(getattr(settings, "RESCO_OIDC_ISSUER", ""))


def _setting(name):
    value = getattr(settings, name, "")
    return value if isinstance(value, str) else ""


def _has_control_characters(text):
    return any(unicodedata.category(char) == "Cc" for char in text)


def _https_parts(url):
    """(hôte en minuscules, port) d'une adresse https sans identifiants, paramètres ni fragment ; None sinon."""
    if not isinstance(url, str) or len(url) > 2000 or _has_control_characters(url) or " " in url:
        return None
    try:
        parts = urlsplit(url)
        port = parts.port or 443
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or parts.username is not None or parts.password is not None:
        return None
    if parts.fragment or not _HOST_RE.fullmatch(host) or "{" in url or "}" in url:
        return None
    return host, port


def _read_config():
    """Renvoie (configuration, problèmes). Les problèmes sont des phrases pour l'exploitant (jamais de secret)."""
    problems = []
    issuer = _setting("RESCO_OIDC_ISSUER").strip()
    parts = _https_parts(issuer)
    if parts is None or urlsplit(issuer).query:
        problems.append(
            "RESCO_OIDC_ISSUER doit être une adresse https sans paramètre, par exemple "
            "https://login.microsoftonline.com/<ID du locataire>/v2.0."
        )
        parts = ("", 443)
    host, port = parts
    client_id = _setting("RESCO_OIDC_CLIENT_ID").strip()
    if not _CLIENT_ID_RE.fullmatch(client_id):
        problems.append("RESCO_OIDC_CLIENT_ID est vide ou contient des caractères interdits.")
    secret = _setting("RESCO_OIDC_CLIENT_SECRET")
    if not secret or _has_control_characters(secret) or secret != secret.strip():
        problems.append("RESCO_OIDC_CLIENT_SECRET est vide ou contient des espaces ou des caractères de contrôle.")
    tenant_id = _setting("RESCO_OIDC_TENANT_ID").strip().lower()
    if tenant_id and not _GUID_RE.fullmatch(tenant_id):
        problems.append(
            "RESCO_OIDC_TENANT_ID doit être un identifiant de la forme 00000000-0000-0000-0000-000000000000."
        )
    if host == ENTRA_HOST:
        # Entra ID : l'émetteur propre au locataire, et ce locataire vérifié dans « tid » (comptes d'un autre
        # locataire, comptes personnels et adresses communes « common », « organizations » refusés).
        path = urlsplit(issuer).path.rstrip("/")
        if not tenant_id:
            problems.append("RESCO_OIDC_TENANT_ID est obligatoire pour Microsoft Entra ID.")
        elif path != f"/{tenant_id}/v2.0":
            problems.append(
                "Pour Microsoft Entra ID, RESCO_OIDC_ISSUER doit être "
                "https://login.microsoftonline.com/<RESCO_OIDC_TENANT_ID>/v2.0 (adresse propre au locataire)."
            )
        if tenant_id == ENTRA_CONSUMERS_TENANT:
            problems.append("Le locataire des comptes Microsoft personnels ne peut pas être utilisé.")
    ca_file = _setting("RESCO_OIDC_CA_FILE").strip()
    if ca_file:
        problem = _ca_file_problem(ca_file)
        if problem:
            problems.append(problem)
    proxy = ()
    proxy_text = _setting("RESCO_OIDC_PROXY").strip()
    if proxy_text:
        proxy = _proxy_parts(proxy_text)
        if not proxy:
            problems.append("RESCO_OIDC_PROXY doit être de la forme http://proxy.exemple.fr:3128 (sans identifiants).")
    if _secret_expiry_problem() == "format":
        problems.append("RESCO_OIDC_SECRET_EXPIRES doit être une date de la forme 2027-10-16.")
    site = urlsplit(_setting("RESCO_SITE_URL"))
    if site.scheme != "https" and not (site.scheme == "http" and (site.hostname or "") in _LOCAL_HOSTS):
        problems.append("RESCO_SITE_URL doit commencer par https:// : c'est la base de l'adresse de retour.")
    config = _Config(issuer, host, port, client_id, tenant_id, ca_file, proxy)
    return config, problems


def _proxy_parts(text):
    """(hôte, port) d'un proxy « http://hôte:port » sans identifiants ni chemin ; () sinon."""
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return ()
    host = (parts.hostname or "").lower()
    if parts.scheme != "http" or not port or parts.username is not None or parts.path not in ("", "/"):
        return ()
    if parts.query or parts.fragment or not _HOST_RE.fullmatch(host):
        return ()
    return host, port


def secret_days_left():
    """Jours calendaires avant l'expiration du secret client (RESCO_OIDC_SECRET_EXPIRES), ou None si la date n'est pas
    donnée. 0 : il expire aujourd'hui ; négatif : il a expiré. Même calcul que /sante (core/views.py, au fuseau du
    site) : oidc_check, le contrôle Django et la supervision donnent le même nombre.

    Entra ID impose une durée de validité (24 mois au plus) : à l'échéance, plus aucune connexion n'aboutit."""
    text = _setting("RESCO_OIDC_SECRET_EXPIRES").strip()
    if not text or _secret_expiry_problem():
        return None
    expires = time.strptime(text, "%Y-%m-%d")  # même analyseur que _secret_expiry_problem : ne lève jamais ici
    today = time.localtime(_now())  # fuseau du site : Django règle TZ sur TIME_ZONE au démarrage
    return round((_local_noon(expires) - _local_noon(today)) / 86400)


def _local_noon(moment):
    """Heure Unix de midi, heure locale, le jour de `moment` : l'écart entre deux midis, divisé par 86 400 et arrondi,
    donne des jours calendaires (un changement d'heure, d'une heure, ne fait pas changer de jour)."""
    return time.mktime((moment.tm_year, moment.tm_mon, moment.tm_mday, 12, 0, 0, 0, 0, -1))


def _secret_expiry_problem():
    text = _setting("RESCO_OIDC_SECRET_EXPIRES").strip()
    if not text:
        return ""
    try:
        time.strptime(text, "%Y-%m-%d")
    except ValueError:
        return "format"
    return ""


def secret_warning():
    """Avertissement si le secret client expire dans SECRET_WARNING_DAYS jours ou moins (ou a expiré)."""
    days = secret_days_left() if is_enabled() else None
    if days is None or days > SECRET_WARNING_DAYS:
        return ""
    if days < 0:
        return "Le secret client (RESCO_OIDC_SECRET_EXPIRES) a expiré : plus aucune connexion par Microsoft n'aboutit."
    if days == 0:
        return (
            "Le secret client expire aujourd'hui : créez-en un nouveau sans attendre "
            "(docs/exploitation/connexion-oidc.md)."
        )
    return f"Le secret client expire dans {days} jour(s) : créez-en un nouveau (docs/exploitation/connexion-oidc.md)."

def _ca_file_problem(path):
    try:
        size = os.path.getsize(path)
        if not 0 < size <= MAX_CA_FILE_BYTES:
            return "RESCO_OIDC_CA_FILE est vide ou trop gros."
        ssl.create_default_context(cafile=path)
    except (OSError, ssl.SSLError, ValueError):
        return "RESCO_OIDC_CA_FILE est illisible ou ne contient pas de certificat d'autorité au format PEM."
    return ""


def config_problems():
    """Problèmes de configuration (phrases pour l'exploitant). Une liste non vide FERME la fonction."""
    if not is_enabled():
        return []
    return _read_config()[1]


def _trust_mfa():
    """Politique de dispense du code : None (code toujours demandé), ("amr", "") ou ("acrs", identifiant)."""
    value = _setting("RESCO_OIDC_TRUST_MFA").strip()
    if value == "amr":
        return "amr", ""
    if value.startswith("acrs:") and _ACRS_RE.fullmatch(value[5:]):
        return "acrs", value[5:]
    return None


def trust_mfa_problem():
    """Avertissement si RESCO_OIDC_TRUST_MFA a une valeur inconnue (elle est alors ignorée : code demandé)."""
    value = _setting("RESCO_OIDC_TRUST_MFA").strip()
    if value and _trust_mfa() is None:
        return (
            "RESCO_OIDC_TRUST_MFA a une valeur inconnue : elle est ignorée et le code de double authentification "
            "de l'application est toujours demandé. Valeurs possibles : vide, « amr » ou « acrs:<identifiant> »."
        )
    return ""


def _usable_config():
    config, problems = _read_config()
    if problems:
        raise _Refusal(MISCONFIGURED, "config")
    return config


def configured_issuer():
    """Émetteur configuré, tel que comparé au paramètre « iss » du retour (RFC 9207) et au jeton."""
    return _setting("RESCO_OIDC_ISSUER").strip()


def redirect_uri():
    """Adresse de retour, à déclarer à l'identique dans l'inscription de l'application chez le fournisseur."""
    return _setting("RESCO_SITE_URL").rstrip("/") + reverse("accounts:oidc_callback")


def is_entra():
    """Vrai si l'émetteur est Microsoft Entra ID (textes de l'interface, forme de l'identifiant épinglé)."""
    return is_enabled() and (_https_parts(_setting("RESCO_OIDC_ISSUER").strip()) or ("",))[0] == ENTRA_HOST


# ---------------------------------------------------------------------------
# Identifiant épinglé (external_id)
# ---------------------------------------------------------------------------


def _sub_external_id(issuer, subject):
    """« sub:<empreinte> » : empreinte SHA-256 de l'émetteur et du « sub » (taille fixe, émetteur inclus)."""
    return "sub:" + hashlib.sha256(f"{issuer}\n{subject}".encode()).hexdigest()


def external_id_from_input(text):
    """Identifiant épinglé à partir de ce que l'administrateur a saisi, ou "" si la saisie n'est pas valable.

    Entra ID : l'« ID d'objet » de l'agent (un GUID), combiné au locataire configuré : « oid:<oid>@<tid> ».
    Autre fournisseur : le « sub » de l'agent, tel que le fournisseur le communique.
    """
    if not isinstance(text, str):
        return ""
    value = text.strip()
    config, problems = _read_config()
    if problems or not value or len(value) > 255 or _has_control_characters(value):
        return ""
    if config.tenant_id:
        oid = value.lower()
        return f"oid:{oid}@{config.tenant_id}" if _GUID_RE.fullmatch(oid) else ""
    return _sub_external_id(config.issuer, value)


def is_external_id(value):
    """Vrai pour un identifiant de la forme écrite par ce fichier (« oid:<guid>@<guid> » ou « sub:<64 hex> »)."""
    if not isinstance(value, str):
        return False
    kind, _, text = value.partition(":")
    if kind == "oid":
        oid, _, tid = text.partition("@")
        return bool(_GUID_RE.fullmatch(oid) and _GUID_RE.fullmatch(tid))
    return kind == "sub" and bool(_SHA256_HEX_RE.fullmatch(text))


# ---------------------------------------------------------------------------
# Départ : tentative et adresse d'autorisation
# ---------------------------------------------------------------------------


def new_flow():
    """Valeurs secrètes d'une tentative, à garder dans la session (côté serveur) jusqu'au retour.

    state (lie le retour à cette session), nonce (lie le jeton à cette tentative) et code_verifier (PKCE : seul ce
    serveur peut échanger le code) : 256 bits aléatoires chacun.
    """
    return {
        "state": secrets.token_urlsafe(32),
        "nonce": secrets.token_urlsafe(32),
        "verifier": secrets.token_urlsafe(48),  # 64 caractères (RFC 7636 : de 43 à 128)
    }


def _code_challenge(verifier):
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def authorization_url(flow, reauthenticate=False):
    """Adresse de la page de connexion du fournisseur pour cette tentative. Renvoie un OidcResult (ne lève jamais).

    `reauthenticate` : activation par le lien reçu par e-mail (seul chemin vers l'enregistrement d'un téléphone).
    Microsoft doit redemander le mot de passe et sa double authentification au lieu de reprendre une session déjà
    ouverte (prompt=login, max_age) ; redeem le vérifie ensuite dans le jeton (même valeur de `reauthenticate`).
    """
    try:
        config = _usable_config()
        document = _discover(config, _Budget())
        params = {
            "client_id": config.client_id,
            "response_type": "code",
            "response_mode": "query",
            "redirect_uri": redirect_uri(),
            "scope": SCOPES,
            "state": flow["state"],
            "nonce": flow["nonce"],
            "code_challenge": _code_challenge(flow["verifier"]),
            "code_challenge_method": "S256",
            # Poste partagé : Microsoft demande quel compte utiliser au lieu de reprendre en silence la session du
            # précédent agent. Avec la dispense de code, et pour une activation, une authentification complète est
            # exigée (prompt=login, max_age, ci-dessous).
            "prompt": "select_account",
        }
        policy = _trust_mfa()
        if policy is not None or reauthenticate:
            params["prompt"] = "login"
            params["max_age"] = str(MAX_TOKEN_AGE_SECONDS)
        if policy is not None and policy[0] == "acrs":
            # Contexte d'authentification de l'accès conditionnel : Entra ID impose la méthode correspondante et le
            # signale dans « acrs ».
            params["claims"] = json.dumps({"id_token": {"acrs": {"essential": True, "value": policy[1]}}})
        endpoint = document["authorization_endpoint"]
        separator = "&" if urlsplit(endpoint).query else "?"
        return OidcResult(OK, url=endpoint + separator + urlencode(params))
    except _Refusal as refusal:
        return _refusal_result(refusal)
    except Exception:  # noqa: BLE001 — refus fermé, jamais d'erreur 500
        return OidcResult(UNAVAILABLE, "network")


def authorization_origin():
    """« https://hôte[:port] » du fournisseur, pour la directive CSP form-action de la page de départ : Chrome
    applique form-action aussi à la redirection qui suit l'envoi d'un formulaire. Chaîne vide si la configuration
    est fautive."""
    config, problems = _read_config()
    if problems:
        return ""
    return f"https://{config.host}" + ("" if config.port == 443 else f":{config.port}")


def provider_error(value):
    """Code d'erreur renvoyé par le fournisseur dans l'adresse de retour, ramené à la liste blanche."""
    return value if isinstance(value, str) and value in PROVIDER_ERRORS else "other"


def _refusal_result(refusal):
    if refusal.breaker:
        _trip()
    detail = refusal.detail if is_known_detail(refusal.detail) else ""
    return OidcResult(refusal.status, detail)


# ---------------------------------------------------------------------------
# Retour : échange du code et validation du jeton d'identité
# ---------------------------------------------------------------------------


@sensitive_variables("code", "secret", "body")
def redeem(code, flow, reauthenticate=False):
    """Échange le code contre un jeton d'identité et le valide. Renvoie un OidcResult (ne lève jamais).

    `flow` : la tentative gardée dans la session (new_flow, plus « at » : heure du départ en secondes). Statut « ok » :
    `external_id` est l'identifiant épinglé de l'agent, à chercher en base tel quel ; `mfa_trusted` dit si le code de
    l'application peut être dispensé. `reauthenticate` : comme pour authorization_url (activation) ; le jeton doit
    alors prouver une authentification faite pendant cette tentative (_check_fresh_authentication).
    """
    try:
        if not isinstance(code, str) or not 0 < len(code) <= MAX_CODE_CHARS or _has_control_characters(code):
            raise _Refusal(PROVIDER_REFUSED, "invalid_request")
        config = _usable_config()
        budget = _Budget()
        document = _discover(config, budget)
        secret = _setting("RESCO_OIDC_CLIENT_SECRET")
        body = urlencode(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri(),
                "client_id": config.client_id,
                "client_secret": secret,
                "code_verifier": flow["verifier"],
            }
        ).encode("ascii")
        status, payload = _request(config, document["token_endpoint"], budget, body=body)
        if status != 200:
            raise _token_endpoint_refusal(status, payload)
        id_token = payload.get("id_token")
        if not isinstance(id_token, str):
            raise _Refusal(INVALID_TOKEN, "format")
        claims = _verify_id_token(config, document, budget, id_token, flow["nonce"])
        if reauthenticate:
            _check_fresh_authentication(claims, flow)
        return OidcResult(OK, external_id=_identity(config, claims), mfa_trusted=_proves_mfa(claims))
    except _Refusal as refusal:
        return _refusal_result(refusal)
    except Exception:  # noqa: BLE001 — refus fermé, jamais d'erreur 500
        return OidcResult(UNAVAILABLE, "network")


def _token_endpoint_refusal(status, payload):
    """Réponse d'erreur du point de jeton. Un secret client refusé ou expiré est une configuration fautive."""
    error = payload.get("error") if isinstance(payload, dict) else None
    if status in (400, 401) and isinstance(error, str):
        if error in ("invalid_client", "unauthorized_client"):
            return _Refusal(MISCONFIGURED, error)
        return _Refusal(PROVIDER_REFUSED, provider_error(error))
    return _Refusal(UNAVAILABLE, "http_status", breaker=status >= 500)


def _identity(config, claims):
    """Identifiant épinglé tiré du jeton validé (jamais l'adresse e-mail : elle est modifiable)."""
    if config.tenant_id:
        oid = claims.get("oid")
        if not isinstance(oid, str) or not _GUID_RE.fullmatch(oid.lower()):
            raise _Refusal(INVALID_TOKEN, "oid")
        return f"oid:{oid.lower()}@{config.tenant_id}"
    subject = claims.get("sub")
    if not isinstance(subject, str) or not 0 < len(subject) <= 255:
        raise _Refusal(INVALID_TOKEN, "sub")
    return _sub_external_id(config.issuer, subject)


def _check_fresh_authentication(claims, flow):
    """Activation : l'authentification Microsoft doit dater de CETTE tentative, une session déjà ouverte ne suffit pas.

    Sinon, qui détient une session Microsoft de l'agent (téléphone volé déverrouillé, session dérobée par
    hameçonnage) et sa boîte e-mail Microsoft 365 (où arrive le lien) enregistrerait SON téléphone : c'est justement
    après « Réinitialiser la double authentification » que le lien est envoyé. « auth_time » (heure de
    l'authentification chez Microsoft, revendication facultative à ajouter dans l'inscription, comme « acct ») doit
    être postérieur au départ de la tentative (flow["at"]) : c'est cette borne qui prouve que prompt=login a été
    suivi, Microsoft ne s'engageant pas sur max_age. Absent, ancien ou dans le futur : refus (« auth_time »).
    """
    auth_time = claims.get("auth_time")
    started = flow.get("at")
    now = _now()
    if (
        not _is_number(auth_time)
        or not _is_number(started)
        or auth_time < started - CLOCK_SKEW_SECONDS
        or auth_time - CLOCK_SKEW_SECONDS > now
        or auth_time + MAX_TOKEN_AGE_SECONDS < now
    ):
        raise _Refusal(INVALID_TOKEN, "auth_time")


def _proves_mfa(claims):
    """Le jeton prouve-t-il une authentification multifacteur, selon RESCO_OIDC_TRUST_MFA ?

    Faux si l'option est absente : le code de l'application est alors demandé."""
    policy = _trust_mfa()
    if policy is None:
        return False
    kind, expected = policy
    # La preuve doit dater de CETTE connexion (prompt=login, max_age) : un MFA ancien de la session Microsoft ne
    # suffit pas. Sans « auth_time » récent, le code de l'application est demandé.
    auth_time = claims.get("auth_time")
    if not _is_number(auth_time) or auth_time + MAX_TOKEN_AGE_SECONDS < _now():
        return False
    def has(name, value):
        values = claims.get(name)
        return isinstance(values, list) and value in [item for item in values if isinstance(item, str)]

    # « acrs » seul ne suffit pas : Entra ID peut l'émettre même si la stratégie d'accès conditionnel qui devait
    # exiger un MFA pour ce contexte est désactivée ou en « rapport seulement ». « amr » doit aussi contenir « mfa ».
    if kind == "acrs":
        return has("acrs", expected) and has("amr", "mfa")
    return has("amr", "mfa")


def _verify_id_token(config, document, budget, token, nonce):
    """Vérifie le jeton d'identité (OpenID Connect Core, section 3.1.3.7, durcie) et renvoie ses revendications."""
    if len(token) > MAX_TOKEN_CHARS:
        raise _Refusal(INVALID_TOKEN, "format")
    pieces = token.split(".")
    if len(pieces) != 3:
        raise _Refusal(INVALID_TOKEN, "format")
    header = _json_part(pieces[0])
    claims = _json_part(pieces[1])
    signature = _b64url_decode(pieces[2])
    # Seul RS256 est accepté : ni « none », ni HS256 (qui utiliserait la clé publique comme secret partagé).
    if header.get("alg") != "RS256":
        raise _Refusal(INVALID_TOKEN, "alg")
    # Aucun en-tête qui désignerait une autre clé, ni extension critique inconnue.
    if any(name in header for name in ("crit", "jku", "jwk", "x5u", "x5c")):
        raise _Refusal(INVALID_TOKEN, "header")
    kid = header.get("kid")
    if not isinstance(kid, str) or not kid:
        raise _Refusal(INVALID_TOKEN, "kid")
    n, e = _signing_key(config, document, budget, kid)
    if not rsa_pkcs1_sha256_verify(n, e, f"{pieces[0]}.{pieces[1]}".encode("ascii"), signature):
        raise _Refusal(INVALID_TOKEN, "signature")
    _check_claims(config, claims, nonce)
    return claims


def _check_claims(config, claims, nonce):
    if claims.get("iss") != config.issuer:
        raise _Refusal(INVALID_TOKEN, "iss")
    audience = claims.get("aud")
    audiences = audience if isinstance(audience, list) else [audience]
    if config.client_id not in audiences or not all(isinstance(value, str) for value in audiences):
        raise _Refusal(INVALID_TOKEN, "aud")
    azp = claims.get("azp")
    if (len(audiences) > 1 and azp is None) or (azp is not None and azp != config.client_id):
        raise _Refusal(INVALID_TOKEN, "azp")
    now = _now()
    exp, iat, nbf = claims.get("exp"), claims.get("iat"), claims.get("nbf", 0)
    if not _is_number(exp) or exp + CLOCK_SKEW_SECONDS <= now:
        raise _Refusal(INVALID_TOKEN, "exp")
    if not _is_number(nbf) or nbf - CLOCK_SKEW_SECONDS > now:
        raise _Refusal(INVALID_TOKEN, "nbf")
    if not _is_number(iat) or iat - CLOCK_SKEW_SECONDS > now or iat + MAX_TOKEN_AGE_SECONDS < now:
        raise _Refusal(INVALID_TOKEN, "iat")
    received = claims.get("nonce")
    if not isinstance(received, str) or not hmac.compare_digest(received.encode(), nonce.encode()):
        raise _Refusal(INVALID_TOKEN, "nonce")
    if config.tenant_id:
        if claims.get("tid") != config.tenant_id:
            raise _Refusal(INVALID_TOKEN, "tid")
        if claims.get("ver") != "2.0":
            raise _Refusal(INVALID_TOKEN, "ver")
        # Compte invité (authentifié par un autre locataire) ou compte personnel : « idp » désigne un autre
        # fournisseur. Pour un membre, il est absent ou désigne le locataire lui-même (forme v2 ou v1). La
        # revendication facultative « acct » vaut 0 pour un membre et 1 pour un invité.
        idp = claims.get("idp")
        own = (config.issuer, f"https://sts.windows.net/{config.tenant_id}/")
        if idp is not None and idp not in own:
            raise _Refusal(INVALID_TOKEN, "guest")
        # « acct » est exigée (revendication facultative à ajouter dans l'inscription) : sans elle, rien ne
        # prouve qu'un compte n'est pas invité, « idp » n'étant pas garanti dans un jeton v2. Refus fermé.
        if "acct" not in claims:
            raise _Refusal(INVALID_TOKEN, "acct")
        if claims.get("acct") != 0:
            raise _Refusal(INVALID_TOKEN, "guest")


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _b64url_decode(text):
    """base64 « url » sans remplissage (RFC 7515) ; tout autre caractère est un refus."""
    if not isinstance(text, str) or not _B64URL_RE.fullmatch(text) or len(text) % 4 == 1:
        raise _Refusal(INVALID_TOKEN, "format")
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError) as error:
        raise _Refusal(INVALID_TOKEN, "format") from error


def _json_part(text):
    try:
        value = json.loads(_b64url_decode(text))
    except (ValueError, UnicodeDecodeError) as error:
        raise _Refusal(INVALID_TOKEN, "format") from error
    if not isinstance(value, dict):
        raise _Refusal(INVALID_TOKEN, "format")
    return value


# ---------------------------------------------------------------------------
# Signature RS256 (RSASSA-PKCS1-v1_5 avec SHA-256, RFC 8017 section 8.2.2), bibliothèque standard seule
# ---------------------------------------------------------------------------


def rsa_pkcs1_sha256_verify(n, e, message, signature):
    """Vrai si `signature` (octets) est une signature RS256 valable de `message` (octets) pour la clé (n, e).

    Méthode de la RFC 8017 (section 8.2.2) : on « déchiffre » la signature avec la clé publique (s^e mod n), puis on
    compare le résultat, octet pour octet, à l'encodage COMPLET attendu (00 01 FF…FF 00 DigestInfo empreinte). On
    n'analyse jamais la structure du résultat : c'est ce qui ferme les falsifications de Bleichenbacher (2006) contre
    les vérifications laxistes. Seules des données publiques sont manipulées : pas de secret à protéger ici.
    """
    if not (isinstance(n, int) and isinstance(e, int) and isinstance(message, bytes) and isinstance(signature, bytes)):
        return False
    size = (n.bit_length() + 7) // 8
    if len(signature) != size:
        return False
    value = int.from_bytes(signature, "big")
    if value >= n:
        return False
    encoded = pow(value, e, n).to_bytes(size, "big")
    digest_info = _SHA256_DIGEST_INFO + hashlib.sha256(message).digest()
    padding = size - len(digest_info) - 3
    if padding < 8:
        return False
    expected = b"\x00\x01" + b"\xff" * padding + b"\x00" + digest_info
    return hmac.compare_digest(encoded, expected)


def _rsa_key(jwk):
    """(n, e) d'une clé du JWKS utilisable pour vérifier une signature RS256, ou None."""
    if not isinstance(jwk, dict) or jwk.get("kty") != "RSA":
        return None
    if jwk.get("use", "sig") != "sig" or jwk.get("alg", "RS256") != "RS256":
        return None
    operations = jwk.get("key_ops")
    if operations is not None and (not isinstance(operations, list) or "verify" not in operations):
        return None
    try:
        n = int.from_bytes(_b64url_decode(jwk.get("n")), "big")
        e = int.from_bytes(_b64url_decode(jwk.get("e")), "big")
    except _Refusal:
        return None
    if not MIN_RSA_BITS <= n.bit_length() <= MAX_RSA_BITS or n % 2 == 0:
        return None
    if e != RSA_EXPONENT:
        return None
    return n, e


# ---------------------------------------------------------------------------
# Découverte et clés (caches en mémoire)
# ---------------------------------------------------------------------------


def _discover(config, budget):
    """Document de découverte, vérifié : émetteur identique, points d'accès https sur l'hôte de l'émetteur."""
    global _discovery
    with _lock:
        cached = _discovery
    if cached is not None and cached[1] == config.issuer and _clock() - cached[0] < DISCOVERY_TTL_SECONDS:
        return cached[2]
    status, document = _request(config, config.issuer.rstrip("/") + "/.well-known/openid-configuration", budget)
    if status != 200:
        raise _Refusal(UNAVAILABLE, "http_status", breaker=True)
    if document.get("issuer") != config.issuer:
        raise _Refusal(MISCONFIGURED, "issuer_mismatch")
    for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if _https_parts(document.get(name)) != (config.host, config.port):
            raise _Refusal(MISCONFIGURED, "endpoint")
    methods = document.get("code_challenge_methods_supported")
    if isinstance(methods, list) and "S256" not in methods:
        raise _Refusal(MISCONFIGURED, "endpoint")
    with _lock:
        _discovery = (_clock(), config.issuer, document)
    return document


def _signing_key(config, document, budget, kid):
    """Clé (n, e) du JWKS pour ce `kid`. Clé inconnue : les clés sont rechargées (rotation), au plus une fois par
    minute ; toujours inconnue ensuite = refus."""
    global _jwks
    uri = document["jwks_uri"]
    with _lock:
        cached = _jwks
    fresh = cached is not None and cached[1] == uri and _clock() - cached[0] < DISCOVERY_TTL_SECONDS
    if fresh and kid in cached[2]:
        return cached[2][kid]
    if fresh and _clock() - cached[0] < JWKS_REFRESH_MIN_SECONDS:
        raise _Refusal(INVALID_TOKEN, "kid")
    status, payload = _request(config, uri, budget)
    keys = payload.get("keys") if status == 200 else None
    if not isinstance(keys, list):
        raise _Refusal(UNAVAILABLE, "http_status" if status != 200 else "bad_json", breaker=status != 200)
    found = {}
    for jwk in keys[:100]:
        key = _rsa_key(jwk)
        if key is not None and isinstance(jwk.get("kid"), str):
            found[jwk["kid"]] = key
    with _lock:
        _jwks = (_clock(), uri, found)
    if kid not in found:
        raise _Refusal(INVALID_TOKEN, "kid")
    return found[kid]


# ---------------------------------------------------------------------------
# Échanges HTTPS (bibliothèque standard)
# ---------------------------------------------------------------------------


def _ssl_context(config):
    """TLS 1.2 au moins, certificat et nom d'hôte vérifiés (magasin du système, ou RESCO_OIDC_CA_FILE)."""
    context = ssl.create_default_context(cafile=config.ca_file or None)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.check_hostname = True
    context.verify_mode = ssl.CERT_REQUIRED
    return context


class _Connection(http.client.HTTPSConnection):
    """Connexion HTTPS vers une adresse IP déjà résolue (résolution bornée), en vérifiant le nom d'hôte attendu.

    Avec un proxy sortant (`tunnel` : True), l'adresse est celle du proxy : on lui demande d'abord un tunnel vers
    l'hôte du fournisseur (CONNECT), puis le TLS est établi DANS le tunnel, de bout en bout avec le fournisseur
    (le proxy ne voit ni le code, ni le secret, ni le jeton).
    """

    def __init__(self, host, port, addresses, context, budget, tunnel=False):
        super().__init__(host, port, timeout=budget.timeout(), context=context)
        self._resco_addresses = addresses
        self._resco_context = context
        self._resco_budget = budget
        self._resco_tunnel = tunnel
        self._resco_socket = None  # socket brute en cours d'ouverture : abort() peut la fermer depuis un autre fil

    def abort(self):
        """Coupe la connexion depuis un autre fil (budget dépassé) : toute lecture en cours échoue aussitôt."""
        for sock in (self.sock, self._resco_socket):
            if sock is not None:
                with contextlib.suppress(OSError):
                    sock.shutdown(socket.SHUT_RDWR)
                with contextlib.suppress(OSError):
                    sock.close()

    def connect(self):
        # Chaque adresse du nom est essayée à son tour (IPv6 puis IPv4, par exemple, si la VM n'a pas de route IPv6),
        # tant que le budget de temps le permet. La dernière erreur est remontée.
        error = OSError("aucune adresse")
        for address in self._resco_addresses:
            try:
                sock = socket.create_connection(address, self._resco_budget.timeout())
                self._resco_socket = sock
                break
            except OSError as exc:
                error = exc
        else:
            raise error
        try:
            if self._resco_tunnel:
                _open_tunnel(sock, self.host, self.port)
            self.sock = self._resco_context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


def _open_tunnel(sock, host, port):
    """Demande de tunnel au proxy sortant (RFC 9110, section 9.3.6). Toute réponse autre que 2xx est une panne."""
    target = f"{host}:{port}"
    sock.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode("ascii"))
    reply = b""
    while b"\r\n\r\n" not in reply:
        chunk = sock.recv(1024)
        if not chunk or len(reply) + len(chunk) > MAX_PROXY_REPLY_BYTES:
            raise OSError("réponse du proxy incomplète")
        reply += chunk
    status_line = reply.split(b"\r\n", 1)[0].split()
    if len(status_line) < 2 or not status_line[0].startswith(b"HTTP/") or not status_line[1].startswith(b"2"):
        raise OSError("tunnel refusé par le proxy")


def _resolve(host, port):
    """Adresses (ip, port) du nom, dans l'ordre du système (remplacé par les tests)."""
    return [info[4][:2] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]


def _resolve_within(host, port, budget):
    """Résout le nom en temps borné, dans un fil abandonné au délai (la bibliothèque standard ne borne pas la
    résolution DNS). Un seul fil à la fois par processus, comme pour l'annuaire."""
    global _pending_resolution
    with _lock:
        if _pending_resolution is not None and _pending_resolution.is_alive():
            raise _Refusal(UNAVAILABLE, "dns", breaker=True)
    found = []

    def resolve():
        with contextlib.suppress(Exception):  # aucune exception ne doit sortir du fil
            found.extend(_resolve(host, port))

    timeout = budget.timeout()
    worker = threading.Thread(target=resolve, name="resco-oidc-dns", daemon=True)
    with _lock:
        _pending_resolution = worker
    worker.start()
    worker.join(timeout)
    if not found:
        raise _Refusal(UNAVAILABLE, "dns", breaker=True)
    return list(found[:4])  # quatre adresses au plus : chacune peut coûter un délai d'ouverture


@sensitive_variables("body")
def _exchange(connection, budget, method, target, body, headers):
    """Connexion, poignée de main TLS, requête et lecture de la réponse (1 Mo au plus). Renvoie (statut, octets)."""
    connection.request(method, target, body=body, headers=headers)
    response = connection.getresponse()
    raw = b""
    while len(raw) <= MAX_DOCUMENT_BYTES:
        chunk = response.read(65536)
        if not chunk:
            break
        raw += chunk
    return response.status, raw


@sensitive_variables("body")
def _exchange_within(connection, budget, method, target, body, headers):
    """Fait l'échange dans un fil attendu au plus le reste du budget : le délai de chaque opération du réseau ne
    borne pas l'échange entier (un serveur, un proxy ou un réseau qui envoie au compte-gouttes, un octet toutes les
    quatre secondes, tiendrait sinon le processus bien au-delà, jusqu'à ce que gunicorn le tue avant que le
    disjoncteur ne s'ouvre). Budget dépassé : la connexion est coupée (le fil s'arrête aussitôt), refus « timeout »."""
    outcome = {}

    def run():
        try:
            outcome["value"] = _exchange(connection, budget, method, target, body, headers)
        except BaseException as error:  # noqa: BLE001 — remonté au fil principal ci-dessous
            outcome["error"] = error

    worker = threading.Thread(target=run, name="resco-oidc-echange", daemon=True)
    worker.start()
    worker.join(max(budget.deadline - _clock(), 0))
    if worker.is_alive():
        connection.abort()
        raise _Refusal(UNAVAILABLE, "timeout", breaker=True)
    if "error" in outcome:
        raise outcome["error"]
    return outcome["value"]


@sensitive_variables("body")
def _request(config, url, budget, body=None):
    """GET (ou POST de `body` en formulaire) vers l'hôte de l'émetteur ; renvoie (statut HTTP, objet JSON).

    Aucune redirection suivie, réponse de 1 Mo au plus, délais bornés. Toute panne lève _Refusal(UNAVAILABLE).
    """
    with _lock:
        blocked = _clock() < _blocked_until
    if blocked:
        raise _Refusal(UNAVAILABLE, "breaker")
    if _https_parts(url) != (config.host, config.port):
        raise _Refusal(MISCONFIGURED, "endpoint")
    parts = urlsplit(url)
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    # Avec un proxy sortant, c'est son nom qui est résolu ici ; celui du fournisseur l'est par le proxy.
    connect_host, connect_port = config.proxy or (config.host, config.port)
    addresses = [(ip, connect_port) for ip, _port in _resolve_within(connect_host, connect_port, budget)]
    try:
        context = _ssl_context(config)
    except (OSError, ssl.SSLError, ValueError) as error:
        raise _Refusal(MISCONFIGURED, "config") from error
    connection = _Connection(config.host, config.port, addresses, context, budget, tunnel=bool(config.proxy))
    headers = {"Accept": "application/json", "User-Agent": "resco"}
    if body is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    try:
        status, raw = _exchange_within(connection, budget, "POST" if body is not None else "GET", target, body, headers)
    except ssl.SSLError as error:
        raise _Refusal(UNAVAILABLE, "tls", breaker=True) from error
    except TimeoutError as error:
        raise _Refusal(UNAVAILABLE, "timeout", breaker=True) from error
    except (OSError, http.client.HTTPException) as error:
        raise _Refusal(UNAVAILABLE, "network", breaker=True) from error
    finally:
        connection.close()
    if 300 <= status < 400:
        raise _Refusal(UNAVAILABLE, "redirect", breaker=True)
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise _Refusal(UNAVAILABLE, "too_large", breaker=True)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as error:
        if status != 200:
            return status, {}
        raise _Refusal(UNAVAILABLE, "bad_json", breaker=True) from error
    if not isinstance(payload, dict):
        raise _Refusal(UNAVAILABLE, "bad_json", breaker=True)
    return status, payload


# ---------------------------------------------------------------------------
# Diagnostic (commande oidc_check)
# ---------------------------------------------------------------------------

CAUSE_ADVICE = {
    "dns": "le nom du fournisseur ne se résout pas : DNS de la VM ?",
    "network": "connexion impossible : pare-feu sortant (port 443), proxy imposé ?",
    "timeout": "délai dépassé : pare-feu qui ignore les paquets, réseau lent ?",
    "tls": "certificat refusé : inspection TLS de la DSI (RESCO_OIDC_CA_FILE) ou horloge de la VM fausse ?",
    "breaker": "pannes récentes : nouvel essai dans 30 secondes",
    "http_status": "réponse HTTP inattendue du fournisseur",
    "redirect": "le fournisseur répond par une redirection : adresse de l'émetteur inexacte ?",
    "too_large": "réponse trop grosse",
    "bad_json": "réponse illisible",
    "issuer_mismatch": "l'émetteur annoncé par le fournisseur diffère de RESCO_OIDC_ISSUER (caractère près)",
    "endpoint": "un point d'accès annoncé n'est pas en https sur l'hôte de l'émetteur",
    "config": "réglages fautifs",
}


def diagnose():
    """Contrôles pas à pas pour `oidc_check` : configuration, découverte, clés. Ne lève jamais.

    Le disjoncteur et les caches sont remis à zéro dans ce processus seulement (celui de la commande).
    """
    steps = []
    if not is_enabled():
        return [DiagnosticStep("configuration", STEP_INFO, "Fonction désactivée (RESCO_OIDC_ISSUER vide).")]
    config, problems = _read_config()
    for problem in problems:
        steps.append(DiagnosticStep("configuration", STEP_ERROR, problem))
    for warning in (trust_mfa_problem(), secret_warning()):
        if warning:
            steps.append(DiagnosticStep("configuration", STEP_WARNING, warning))
    if problems:
        return steps
    policy = _trust_mfa()
    if policy is None:
        mfa_text = "le code de l'application est toujours demandé"
    elif policy[0] == "amr":
        mfa_text = "dispense du code si le jeton contient amr = mfa (revendication facultative à ajouter)"
    else:
        mfa_text = f"dispense du code si le jeton contient acrs = {policy[1]} et amr = mfa"
    if policy is not None:
        steps.append(
            DiagnosticStep(
                "configuration",
                STEP_WARNING,
                "Dispense du code de l'application ACTIVE (RESCO_OIDC_TRUST_MFA) : à n'utiliser que sur décision "
                "écrite du RSSI ; vérifier en recette qu'un compte sans MFA Microsoft se voit bien demander le code.",
            )
        )
    text = f"Configuration lisible. Double authentification : {mfa_text}."
    steps.append(DiagnosticStep("configuration", STEP_OK, text))
    steps.append(DiagnosticStep("retour", STEP_INFO, f"Adresse de retour à déclarer : {redirect_uri()}"))
    reset_state()
    try:
        budget = _Budget()
        document = _discover(config, budget)
        steps.append(DiagnosticStep("decouverte", STEP_OK, "Document de découverte lu et cohérent."))
        status, payload = _request(config, document["jwks_uri"], budget)
        keys = payload.get("keys") if status == 200 else None
        usable = [jwk for jwk in keys or [] if _rsa_key(jwk) is not None and isinstance(jwk.get("kid"), str)]
        if usable:
            steps.append(DiagnosticStep("cles", STEP_OK, f"{len(usable)} clé(s) de signature RS256 utilisable(s)."))
        else:
            steps.append(DiagnosticStep("cles", STEP_ERROR, "Aucune clé de signature RS256 utilisable."))
    except _Refusal as refusal:
        advice = CAUSE_ADVICE.get(refusal.detail, "échec")
        steps.append(DiagnosticStep("decouverte", STEP_ERROR, f"Fournisseur injoignable ou incohérent : {advice}."))
    except Exception:  # noqa: BLE001 — le diagnostic ne doit jamais planter
        steps.append(DiagnosticStep("decouverte", STEP_ERROR, "Échec inattendu de l'échange avec le fournisseur."))
    finally:
        reset_state()
    return steps
