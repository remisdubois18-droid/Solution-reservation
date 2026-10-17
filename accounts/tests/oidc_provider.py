"""Faux fournisseur OpenID Connect pour les tests (Microsoft Entra ID imité) : un VRAI serveur HTTPS local.

Il sert la découverte, la page d'autorisation (qui renvoie aussitôt un code, sans rien demander), le point de jeton
(qui vérifie le secret client, le code à usage unique, l'adresse de retour et le code_verifier PKCE) et les clés de
signature (JWKS). Le certificat du serveur est signé par une autorité de test (accounts/tests/oidc_data/ca.pem,
valable 100 ans, sans aucune valeur hors des tests) pour les noms login.microsoftonline.com, op.resco.test,
localhost et 127.0.0.1. Les tests redirigent la résolution du nom vers 127.0.0.1 (accounts.oidc._resolve).

Chaque réponse peut être altérée par le test : revendications et en-tête du jeton, clé de signature, statut ou
corps brut d'une adresse, délai, document de découverte. Les clés RSA de test (oidc_data/keys.json) ont été
générées une fois par openssl ; la signature RS256 est calculée ici avec la bibliothèque standard.
"""

import base64
import hashlib
import json
import secrets
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

DATA = Path(__file__).resolve().parent / "oidc_data"
CA_FILE = str(DATA / "ca.pem")
KEYS = {name: {k: int(v) for k, v in key.items()} for name, key in json.loads((DATA / "keys.json").read_text()).items()}

TENANT_ID = "11111111-2222-4333-8444-555555555555"
CLIENT_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
CLIENT_SECRET = "SENTINELLE-SECRET-CLIENT-9Q~x"
ENTRA_HOST = "login.microsoftonline.com"

_SHA256_DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def int_b64url(value):
    return b64url(value.to_bytes((value.bit_length() + 7) // 8, "big"))


def rs256_sign(key, message):
    """Signature RSASSA-PKCS1-v1_5 / SHA-256 avec la clé privée de test `key` ({n, e, d})."""
    size = (key["n"].bit_length() + 7) // 8
    digest_info = _SHA256_DIGEST_INFO + hashlib.sha256(message).digest()
    encoded = b"\x00\x01" + b"\xff" * (size - len(digest_info) - 3) + b"\x00" + digest_info
    return pow(int.from_bytes(encoded, "big"), key["d"], key["n"]).to_bytes(size, "big")


def make_jwt(header, claims, key, signature=None):
    """Jeton compact « en-tête.revendications.signature », signé par `key` (ou avec la signature imposée)."""
    signing_input = f"{b64url(json.dumps(header).encode())}.{b64url(json.dumps(claims).encode())}"
    sig = signature if signature is not None else rs256_sign(key, signing_input.encode("ascii"))
    return f"{signing_input}.{b64url(sig)}"


def jwk(name, kid=None, **extra):
    key = KEYS[name]
    return {
        "kty": "RSA",
        "use": "sig",
        "kid": kid or name,
        "n": int_b64url(key["n"]),
        "e": int_b64url(key["e"]),
        **extra,
    }


class FakeProvider:
    """Le fournisseur et son état. `start()` lance le serveur dans un fil ; `stop()` l'arrête."""

    def __init__(self, host=ENTRA_HOST, tenant_id=TENANT_ID, certificate="server"):
        self.host = host
        self.tenant_id = tenant_id
        self.certificate = certificate
        self.port = None
        self.lock = threading.Lock()
        self.reset()

    # --- réglages des tests -----------------------------------------------------------------------------

    def reset(self):
        # Méthodes remplacées par un test (self.provider.id_token = …) : on revient aux originales.
        for name in ("id_token", "token", "claims_for"):
            self.__dict__.pop(name, None)
        self.codes = {}  # code → paramètres de la demande d'autorisation
        self.requests = []  # (méthode, chemin) de chaque requête reçue
        self.token_requests = []  # corps décodés des demandes de jeton
        self.signing_key = "principale"
        self.kid = "principale"
        self.jwks_keys = [jwk("principale")]
        self.claims_override = {}  # revendications ajoutées ou remplacées (valeur None = retirée)
        self.header_override = {}
        self.signature_override = None  # octets imposés comme signature
        self.token_override = None  # jeton d'identité brut
        self.status_override = {}  # suffixe de chemin → statut HTTP
        self.body_override = {}  # suffixe de chemin → corps brut (octets)
        self.headers_override = {}  # suffixe de chemin → en-têtes supplémentaires
        self.discovery_override = {}
        self.delay = 0.0
        self.drip = 0.0  # > 0 : chaque réponse est envoyée octet par octet, avec ce délai entre deux octets
        self.oid = "99999999-8888-4777-8666-555555555555"
        self.sub = "sujet-par-paire-0001"
        self.now_offset = 0

    @property
    def issuer(self):
        if self.tenant_id:
            return f"https://{self.host}:{self.port}/{self.tenant_id}/v2.0"
        return f"https://{self.host}:{self.port}"

    @property
    def base(self):
        return (
            f"https://{self.host}:{self.port}/{self.tenant_id}"
            if self.tenant_id
            else f"https://{self.host}:{self.port}"
        )

    def discovery(self):
        document = {
            "issuer": self.issuer,
            "authorization_endpoint": f"{self.base}/oauth2/v2.0/authorize",
            "token_endpoint": f"{self.base}/oauth2/v2.0/token",
            "jwks_uri": f"{self.base}/discovery/v2.0/keys",
            # Comme Entra ID : un point d'accès sur un autre hôte, non utilisé par l'application.
            "userinfo_endpoint": "https://graph.microsoft.com/oidc/userinfo",
            "response_types_supported": ["code", "id_token", "code id_token"],
            "code_challenge_methods_supported": ["plain", "S256"],
        }
        document.update(self.discovery_override)
        return document

    def settings(self, **overrides):
        """Réglages RESCO_OIDC_* qui pointent vers ce fournisseur."""
        values = {
            "RESCO_OIDC_ISSUER": self.issuer,
            "RESCO_OIDC_CLIENT_ID": CLIENT_ID,
            "RESCO_OIDC_CLIENT_SECRET": CLIENT_SECRET,
            "RESCO_OIDC_TENANT_ID": self.tenant_id,
            "RESCO_OIDC_TRUST_MFA": "",
            "RESCO_OIDC_CA_FILE": CA_FILE,
            "RESCO_OIDC_PROXY": "",
            "RESCO_OIDC_SECRET_EXPIRES": "",
            "RESCO_SITE_URL": "http://testserver",
        }
        values.update(overrides)
        return values

    def external_id(self):
        """Identifiant épinglé que l'application calcule pour l'agent de ce fournisseur."""
        if self.tenant_id:
            return f"oid:{self.oid}@{self.tenant_id}"
        return "sub:" + hashlib.sha256(f"{self.issuer}\n{self.sub}".encode()).hexdigest()

    # --- autorisation (appelée par le serveur, ou directement par les tests) ---------------------------

    def authorize(self, params):
        """Comme la page d'autorisation : enregistre la demande et renvoie l'adresse de retour (code + state)."""
        code = secrets.token_urlsafe(24)
        with self.lock:
            self.codes[code] = dict(params)
        query = {"code": code, "state": params.get("state", "")}
        return f"{params.get('redirect_uri', '')}?{urlencode(query)}"

    def claims_for(self, request):
        now = int(time.time()) + self.now_offset
        claims = {
            "iss": self.issuer,
            "aud": CLIENT_ID,
            "iat": now,
            "nbf": now,
            "exp": now + 3600,
            "nonce": request.get("nonce"),
            # Heure de l'authentification chez Microsoft (revendication facultative exigée pour une activation :
            # accounts.oidc._check_fresh_authentication) : la page d'autorisation de ce faux fournisseur
            # « authentifie » à chaque demande, comme Entra ID avec prompt=login.
            "auth_time": now,
            "sub": self.sub,
            "name": "Agent de test",
            "preferred_username": "agent@ville.example",
        }
        if self.tenant_id:
            # « acct » : revendication facultative exigée par l'application (0 = membre du locataire).
            claims.update({"tid": self.tenant_id, "oid": self.oid, "ver": "2.0", "acct": 0})
        for name, value in self.claims_override.items():
            if value is None:
                claims.pop(name, None)
            else:
                claims[name] = value
        return claims

    def id_token(self, request):
        if self.token_override is not None:
            return self.token_override
        header = {"alg": "RS256", "typ": "JWT", "kid": self.kid}
        header.update(self.header_override)
        header = {name: value for name, value in header.items() if value is not None}
        return make_jwt(header, self.claims_for(request), KEYS[self.signing_key], self.signature_override)

    def token(self, form):
        """Point de jeton : vérifie la demande comme Entra ID et renvoie (statut, objet JSON)."""
        with self.lock:
            self.token_requests.append(form)
            request = self.codes.pop(form.get("code", ""), None)  # code à usage unique
        if form.get("client_id") != CLIENT_ID or form.get("client_secret") != CLIENT_SECRET:
            return 401, {"error": "invalid_client"}
        if form.get("grant_type") != "authorization_code" or request is None:
            return 400, {"error": "invalid_grant"}
        if form.get("redirect_uri") != request.get("redirect_uri"):
            return 400, {"error": "invalid_grant"}
        verifier = form.get("code_verifier", "")
        if b64url(hashlib.sha256(verifier.encode()).digest()) != request.get("code_challenge"):
            return 400, {"error": "invalid_grant"}
        return 200, {
            "token_type": "Bearer",
            "access_token": "jeton-acces-non-utilise",
            "id_token": self.id_token(request),
        }

    # --- serveur --------------------------------------------------------------------------------------

    def start(self):
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # silencieux
                pass

            def _send(self, status, payload, extra_headers=None):
                body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                if provider.drip:
                    # Serveur « au compte-gouttes » : chaque octet arrive bien avant le délai d'une lecture.
                    for byte in b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body:
                        try:
                            self.wfile.write(bytes([byte]))
                            self.wfile.flush()
                        except OSError:
                            return
                        time.sleep(provider.drip)
                    return
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                for name, value in (extra_headers or {}).items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def _override(self, path):
                for suffix, status in provider.status_override.items():
                    if path.endswith(suffix):
                        body = provider.body_override.get(suffix, b"{}")
                        self._send(status, body, provider.headers_override.get(suffix))
                        return True
                for suffix, body in provider.body_override.items():
                    if path.endswith(suffix):
                        self._send(200, body)
                        return True
                return False

            def do_GET(self):
                path = urlsplit(self.path).path
                provider.requests.append(("GET", path))
                if provider.delay:
                    time.sleep(provider.delay)
                if self._override(path):
                    return
                if path.endswith("/.well-known/openid-configuration"):
                    self._send(200, provider.discovery())
                elif path.endswith("/discovery/v2.0/keys"):
                    self._send(200, {"keys": provider.jwks_keys})
                elif path.endswith("/oauth2/v2.0/authorize"):
                    params = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
                    self.send_response(302)
                    self.send_header("Location", provider.authorize(params))
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                else:
                    self._send(404, {"error": "not_found"})

            def do_POST(self):
                path = urlsplit(self.path).path
                provider.requests.append(("POST", path))
                length = int(self.headers.get("Content-Length") or 0)
                form = {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode()).items()}
                if provider.delay:
                    time.sleep(provider.delay)
                if self._override(path):
                    return
                if path.endswith("/oauth2/v2.0/token"):
                    status, payload = provider.token(form)
                    self._send(status, payload)
                else:
                    self._send(404, {"error": "not_found"})

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(DATA / f"{self.certificate}.pem"), str(DATA / f"{self.certificate}.key"))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, name="faux-fournisseur-oidc", daemon=True)
        self.thread.start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
