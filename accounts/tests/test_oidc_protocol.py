"""accounts/oidc.py sans serveur : signature RS256 maison, clés du JWKS, configuration, identifiant épinglé.

Référence : docs/cadrage/06-connexion-oidc.md (O1, O2, O3, O6, O7).
"""

import ast
import hashlib
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase, override_settings

from accounts import oidc
from accounts.tests.oidc_provider import CA_FILE, KEYS, TENANT_ID, b64url, int_b64url, jwk, rs256_sign

ISSUER = f"https://login.microsoftonline.com/{TENANT_ID}/v2.0"
VALID = {
    "RESCO_OIDC_ISSUER": ISSUER,
    "RESCO_OIDC_CLIENT_ID": "client",
    "RESCO_OIDC_CLIENT_SECRET": "secret",
    "RESCO_OIDC_TENANT_ID": TENANT_ID,
    "RESCO_OIDC_TRUST_MFA": "",
    "RESCO_OIDC_CA_FILE": "",
    "RESCO_OIDC_PROXY": "",
    "RESCO_OIDC_SECRET_EXPIRES": "",
    "RESCO_SITE_URL": "https://rdv.ville.example",
}


def valid(**overrides):
    return override_settings(**{**VALID, **overrides})


class RsaVerifyTests(SimpleTestCase):
    """Vérification RSASSA-PKCS1-v1_5 / SHA-256 (RFC 8017, section 8.2.2) avec la seule bibliothèque standard."""

    key = KEYS["principale"]

    def verify(self, message, signature, key=None):
        key = key or self.key
        return oidc.rsa_pkcs1_sha256_verify(key["n"], key["e"], message, signature)

    def test_signature_valable(self):
        self.assertTrue(self.verify(b"bonjour", rs256_sign(self.key, b"bonjour")))

    def test_autre_message(self):
        self.assertFalse(self.verify(b"bonjour!", rs256_sign(self.key, b"bonjour")))

    def test_autre_cle(self):
        self.assertFalse(self.verify(b"bonjour", rs256_sign(KEYS["pirate"], b"bonjour")))

    def test_chaque_octet_compte(self):
        signature = bytearray(rs256_sign(self.key, b"bonjour"))
        for index in (0, len(signature) // 2, len(signature) - 1):
            altered = bytearray(signature)
            altered[index] ^= 1
            self.assertFalse(self.verify(b"bonjour", bytes(altered)))

    def test_longueur_differente(self):
        signature = rs256_sign(self.key, b"bonjour")
        self.assertFalse(self.verify(b"bonjour", signature[1:]))
        self.assertFalse(self.verify(b"bonjour", b"\x00" + signature))

    def test_signature_superieure_au_module(self):
        size = (self.key["n"].bit_length() + 7) // 8
        self.assertFalse(self.verify(b"bonjour", self.key["n"].to_bytes(size, "big")))

    def test_encodage_avec_autre_empreinte_refuse(self):
        # Encodage valable mais avec l'empreinte SHA-1 : refusé (seul SHA-256 est attendu).
        key = self.key
        size = (key["n"].bit_length() + 7) // 8
        digest_info = bytes.fromhex("3021300906052b0e03021a05000414") + hashlib.sha1(b"bonjour").digest()  # noqa: S324
        encoded = b"\x00\x01" + b"\xff" * (size - len(digest_info) - 3) + b"\x00" + digest_info
        signature = pow(int.from_bytes(encoded, "big"), key["d"], key["n"]).to_bytes(size, "big")
        self.assertFalse(self.verify(b"bonjour", signature))

    def test_encodage_laxiste_refuse(self):
        # Rembourrage raccourci et octets en fin d'encodage : une vérification qui ANALYSE l'encodage au lieu de le
        # comparer en entier accepterait cette forme (classe d'attaques de Bleichenbacher, 2006).
        key = self.key
        size = (key["n"].bit_length() + 7) // 8
        digest_info = oidc._SHA256_DIGEST_INFO + hashlib.sha256(b"bonjour").digest()
        encoded = b"\x00\x01\xff\xff\xff\xff\xff\xff\xff\xff\x00" + digest_info
        encoded += b"\x00" * (size - len(encoded))
        signature = pow(int.from_bytes(encoded, "big"), key["d"], key["n"]).to_bytes(size, "big")
        self.assertFalse(self.verify(b"bonjour", signature))

    def test_falsification_avec_exposant_3(self):
        # Avec e = 3, une racine cubique d'un encodage « 00 01 FF 00 DigestInfo empreinte <déchets> » se calcule
        # sans la clé privée. La comparaison de l'encodage complet la refuse, et un exposant 3 n'est de toute façon
        # jamais accepté dans le JWKS.
        n = self.key["n"]
        size = (n.bit_length() + 7) // 8
        prefix = b"\x00\x01\xff\x00" + oidc._SHA256_DIGEST_INFO + hashlib.sha256(b"bonjour").digest()
        target = int.from_bytes(prefix + b"\xff" * (size - len(prefix)), "big")
        root = round(target ** (1 / 3)) if target < 2**1000 else _icbrt(target)
        forged = root.to_bytes(size, "big")
        self.assertFalse(oidc.rsa_pkcs1_sha256_verify(n, 3, b"bonjour", forged))
        self.assertIsNone(oidc._rsa_key({"kty": "RSA", "kid": "x", "n": int_b64url(n), "e": int_b64url(3)}))

    def test_types_inattendus(self):
        self.assertFalse(oidc.rsa_pkcs1_sha256_verify(self.key["n"], self.key["e"], "texte", b"x"))
        self.assertFalse(oidc.rsa_pkcs1_sha256_verify("n", 65537, b"x", b"x"))


def _icbrt(value):
    """Racine cubique entière (par excès) d'un grand entier."""
    low, high = 0, 1 << (value.bit_length() // 3 + 2)
    while low < high:
        middle = (low + high) // 2
        if middle**3 < value:
            low = middle + 1
        else:
            high = middle
    return low


class JwkTests(SimpleTestCase):
    def test_cle_valable(self):
        n, e = oidc._rsa_key(jwk("principale"))
        self.assertEqual((n, e), (KEYS["principale"]["n"], 65537))

    def test_refus(self):
        cases = {
            "trop courte": jwk("courte"),
            "autre type": {**jwk("principale"), "kty": "EC"},
            "chiffrement": {**jwk("principale"), "use": "enc"},
            "autre algorithme": {**jwk("principale"), "alg": "RS512"},
            "opérations sans vérification": {**jwk("principale"), "key_ops": ["encrypt"]},
            "exposant 3": {**jwk("principale"), "e": int_b64url(3)},
            "module pair": {**jwk("principale"), "n": int_b64url(KEYS["principale"]["n"] + 1)},
            "base64 avec remplissage": {**jwk("principale"), "n": jwk("principale")["n"] + "="},
            "n absent": {key: value for key, value in jwk("principale").items() if key != "n"},
            "pas un objet": "clé",
        }
        for name, value in cases.items():
            with self.subTest(name):
                self.assertIsNone(oidc._rsa_key(value))

    def test_base64url_strict(self):
        for text in ("a+b", "a/b", "ab==", "a", "é"):
            with self.subTest(text=text), self.assertRaises(oidc._Refusal):
                oidc._b64url_decode(text)
        self.assertEqual(oidc._b64url_decode(b64url(b"\xfb\xff")), b"\xfb\xff")


class ConfigurationTests(SimpleTestCase):
    def test_configuration_valable(self):
        with valid():
            self.assertEqual(oidc.config_problems(), [])
            self.assertTrue(oidc.is_entra())
            self.assertEqual(oidc.authorization_origin(), "https://login.microsoftonline.com")

    def test_fonction_absente_sans_emetteur(self):
        with valid(RESCO_OIDC_ISSUER=""):
            self.assertFalse(oidc.is_enabled())
            self.assertEqual(oidc.config_problems(), [])
            self.assertEqual(oidc.diagnose()[0].level, oidc.STEP_INFO)

    def test_valeurs_fautives(self):
        cases = {
            "émetteur en http": {"RESCO_OIDC_ISSUER": ISSUER.replace("https", "http")},
            "émetteur avec paramètre": {"RESCO_OIDC_ISSUER": ISSUER + "?x=1"},
            "émetteur avec identifiants": {"RESCO_OIDC_ISSUER": ISSUER.replace("https://", "https://a:b@")},
            "émetteur commun": {"RESCO_OIDC_ISSUER": "https://login.microsoftonline.com/common/v2.0"},
            "émetteur modèle": {"RESCO_OIDC_ISSUER": "https://login.microsoftonline.com/{tenantid}/v2.0"},
            "émetteur v1": {"RESCO_OIDC_ISSUER": f"https://login.microsoftonline.com/{TENANT_ID}/"},
            "locataire absent": {"RESCO_OIDC_TENANT_ID": ""},
            "locataire mal formé": {"RESCO_OIDC_TENANT_ID": "ville.onmicrosoft.com"},
            "locataire différent de l'émetteur": {"RESCO_OIDC_TENANT_ID": "99999999-0000-4000-8000-000000000000"},
            "identifiant client absent": {"RESCO_OIDC_CLIENT_ID": ""},
            "identifiant client avec espace": {"RESCO_OIDC_CLIENT_ID": "a b"},
            "secret absent": {"RESCO_OIDC_CLIENT_SECRET": ""},
            "secret avec espace final": {"RESCO_OIDC_CLIENT_SECRET": "secret "},
            "secret avec retour à la ligne": {"RESCO_OIDC_CLIENT_SECRET": "sec\nret"},
            "autorité introuvable": {"RESCO_OIDC_CA_FILE": "/nexiste/pas.pem"},
            "autorité illisible": {"RESCO_OIDC_CA_FILE": str(Path(settings.BASE_DIR) / "manage.py")},
            "proxy mal écrit": {"RESCO_OIDC_PROXY": "proxy:3128"},
            "date du secret mal écrite": {"RESCO_OIDC_SECRET_EXPIRES": "16/10/2027"},
            "site en http": {"RESCO_SITE_URL": "http://rdv.ville.example"},
        }
        for name, overrides in cases.items():
            with self.subTest(name), valid(**overrides):
                self.assertTrue(oidc.config_problems())
                result = oidc.authorization_url(oidc.new_flow())
                self.assertEqual((result.status, result.detail), (oidc.MISCONFIGURED, "config"))

    def test_locataire_des_comptes_personnels_refuse(self):
        consumers = oidc.ENTRA_CONSUMERS_TENANT
        with valid(
            RESCO_OIDC_ISSUER=f"https://login.microsoftonline.com/{consumers}/v2.0", RESCO_OIDC_TENANT_ID=consumers
        ):
            self.assertTrue(oidc.config_problems())

    def test_autorite_de_test_acceptee(self):
        with valid(RESCO_OIDC_CA_FILE=CA_FILE):
            self.assertEqual(oidc.config_problems(), [])

    def test_site_local_accepte_en_http(self):
        with valid(RESCO_SITE_URL="http://localhost:8000"):
            self.assertEqual(oidc.config_problems(), [])
            self.assertEqual(oidc.redirect_uri(), "http://localhost:8000/gestion/connexion-oidc/retour")

    def test_trust_mfa(self):
        for value, expected in (("", None), ("amr", ("amr", "")), ("acrs:c1", ("acrs", "c1"))):
            with valid(RESCO_OIDC_TRUST_MFA=value):
                self.assertEqual(oidc._trust_mfa(), expected)
                self.assertEqual(oidc.trust_mfa_problem(), "")
        for value in ("oui", "AMR", "acrs:", "acrs:c 1", "mfa"):
            with self.subTest(value=value), valid(RESCO_OIDC_TRUST_MFA=value):
                self.assertIsNone(oidc._trust_mfa())
                self.assertTrue(oidc.trust_mfa_problem())
                self.assertEqual(oidc.config_problems(), [])  # avertissement seulement : le code reste demandé

    def test_expiration_du_secret(self):
        import datetime as dt

        soon = (dt.date.today() + dt.timedelta(days=10)).isoformat()
        later = (dt.date.today() + dt.timedelta(days=200)).isoformat()
        past = (dt.date.today() - dt.timedelta(days=2)).isoformat()
        with valid(RESCO_OIDC_SECRET_EXPIRES=soon):
            self.assertIn("expire dans", oidc.secret_warning())
        with valid(RESCO_OIDC_SECRET_EXPIRES=later):
            self.assertEqual(oidc.secret_warning(), "")
        with valid(RESCO_OIDC_SECRET_EXPIRES=past):
            self.assertIn("a expiré", oidc.secret_warning())
        with valid():
            self.assertIsNone(oidc.secret_days_left())


class ExternalIdTests(SimpleTestCase):
    def test_id_d_objet_entra(self):
        oid = "99999999-8888-4777-8666-555555555555"
        with valid():
            self.assertEqual(oidc.external_id_from_input(f"  {oid.upper()} "), f"oid:{oid}@{TENANT_ID}")
            for text in ("", "pas-un-guid", oid + "0", "agent@ville.example", None, oid.replace("-", "")):
                with self.subTest(text=text):
                    self.assertEqual(oidc.external_id_from_input(text), "")

    def test_rien_si_la_configuration_est_fautive(self):
        with valid(RESCO_OIDC_CLIENT_ID=""):
            self.assertEqual(oidc.external_id_from_input("99999999-8888-4777-8666-555555555555"), "")

    def test_forme(self):
        self.assertTrue(oidc.is_external_id(f"oid:99999999-8888-4777-8666-555555555555@{TENANT_ID}"))
        self.assertTrue(oidc.is_external_id("sub:" + "a" * 64))
        for value in ("", "oid:x@y", "sub:abc", "objectGUID:99999999-8888-4777-8666-555555555555", None, 3):
            with self.subTest(value=value):
                self.assertFalse(oidc.is_external_id(value))

    def test_tient_dans_la_colonne(self):
        from core.models import StaffUser

        limit = StaffUser._meta.get_field("external_id").max_length
        self.assertLessEqual(len(f"oid:{'a' * 36}@{'b' * 36}"), limit)
        self.assertLessEqual(len("sub:" + "a" * 64), limit)


class RedeemNeverRaisesTests(SimpleTestCase):
    def test_code_invalide_sans_reseau(self):
        with valid():
            for code in (None, "", "x" * (oidc.MAX_CODE_CHARS + 1), "a\nb"):
                with self.subTest(code=code):
                    result = oidc.redeem(code, oidc.new_flow())
                    self.assertEqual(result.status, oidc.PROVIDER_REFUSED)

    def test_tentative_incomplete(self):
        with valid():
            result = oidc.redeem("code", {})
        self.assertIn(result.status, oidc.STATUSES)

    def test_details_en_liste_blanche(self):
        for value in oidc.NETWORK_CAUSES + oidc.CONFIG_CAUSES + oidc.TOKEN_CHECKS + oidc.PROVIDER_ERRORS:
            self.assertTrue(oidc.is_known_detail(value))
        self.assertFalse(oidc.is_known_detail("Traceback: secret"))


class ConfinementTests(SimpleTestCase):
    """Seul accounts/oidc.py parle au fournisseur : aucun autre fichier de l'application n'ouvre de connexion
    HTTP, et accounts/oidc.py n'importe que la bibliothèque standard et Django (décision O1)."""

    ROOT = Path(settings.BASE_DIR)
    STDLIB_AND_DJANGO = {
        "base64", "binascii", "contextlib", "hashlib", "hmac", "http", "json", "os", "re", "secrets", "socket",
        "ssl", "threading", "time", "unicodedata", "dataclasses", "urllib", "django",
    }  # fmt: skip

    def test_oidc_n_importe_que_la_bibliotheque_standard(self):
        tree = ast.parse((self.ROOT / "accounts" / "oidc.py").read_text())
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                modules.add(node.module.split(".")[0])
        self.assertLessEqual(modules, self.STDLIB_AND_DJANGO)

    def test_aucun_autre_fichier_ne_fait_de_http_sortant(self):
        offenders = []
        for path in self.ROOT.rglob("*.py"):
            relative = path.relative_to(self.ROOT)
            if relative.parts[0] in (".venv", "e2e", "loadtest") or "tests" in relative.parts:
                continue
            if relative == Path("accounts/oidc.py"):
                continue
            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module]
                if any(name in ("http.client", "urllib.request") or name.startswith("requests") for name in names):
                    offenders.append(str(relative))
        self.assertEqual(offenders, [])

    def test_aucune_verification_tls_desactivee(self):
        text = (self.ROOT / "accounts" / "oidc.py").read_text()
        for forbidden in ("CERT_NONE", "check_hostname = False", "_create_unverified_context", "verify=False"):
            self.assertNotIn(forbidden, text)
