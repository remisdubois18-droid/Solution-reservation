"""Codes à usage unique basés sur le temps (TOTP, RFC 6238), avec la seule bibliothèque standard.

Pourquoi ne pas utiliser une bibliothèque : l'algorithme tient en quelques
lignes, il est normalisé (RFC 4226 pour HOTP, RFC 6238 pour TOTP) et la
politique du projet est de limiter les dépendances (ENF-01, ENF-04).

Paramètres retenus, ceux que lisent toutes les applications d'authentification
(FreeOTP, Aegis, Google Authenticator, Microsoft Authenticator…) :
SHA-1, 6 chiffres, un code nouveau toutes les 30 secondes.

Le principe en deux phrases : le serveur et le téléphone partagent un secret ;
chacun calcule, à partir de ce secret et de l'heure, un code à 6 chiffres. Si
les deux codes sont identiques, la personne possède bien le téléphone.
"""

import base64
import binascii
import hashlib
import hmac
import re
import secrets
import struct
import time
from urllib.parse import quote, urlencode

STEP_SECONDS = 30
DIGITS = 6
# Tolérance d'horloge : on accepte le pas précédent et le pas suivant (±30 s).
WINDOW = 1
# 160 bits, la taille recommandée par la RFC 4226. 20 octets donnent exactement
# 32 lettres en base 32, sans caractère de remplissage « = ».
SECRET_BYTES = 20

_CODE_FORMAT = re.compile(r"[0-9]{%d}" % DIGITS)


def generate_secret():
    """Nouveau secret aléatoire, au format texte (base 32) lu par les applications."""
    return base64.b32encode(secrets.token_bytes(SECRET_BYTES)).decode("ascii")


def decode_secret(secret):
    """Secret en base 32 → octets. Lève ValueError si le texte n'est pas du base 32 valide."""
    cleaned = re.sub(r"[\s-]", "", secret or "").upper()
    cleaned += "=" * (-len(cleaned) % 8)
    try:
        return base64.b32decode(cleaned)
    except (binascii.Error, ValueError) as error:
        raise ValueError("Secret TOTP invalide") from error


def format_secret(secret):
    """« ABCDEFGH… » → « ABCD EFGH … » : des groupes de 4 sont plus faciles à recopier."""
    return " ".join(secret[i : i + 4] for i in range(0, len(secret), 4))


def hotp(key, counter, digits=DIGITS, algorithm="sha1"):
    """Code HOTP (RFC 4226) : `key` est en octets, `counter` est un entier."""
    message = struct.pack(">Q", counter)
    digest = hmac.new(key, message, getattr(hashlib, algorithm)).digest()
    # « Troncature dynamique » : les 4 derniers bits du condensé donnent la position
    # des 4 octets à lire ; on retire le bit de poids fort pour obtenir un entier positif.
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % (10**digits)).zfill(digits)


def time_step(at=None, step_seconds=STEP_SECONDS):
    """Numéro du pas de temps (nombre de pas de 30 s depuis le 1er janvier 1970)."""
    return int((time.time() if at is None else at) // step_seconds)


def totp(key, at=None, digits=DIGITS, algorithm="sha1", step_seconds=STEP_SECONDS):
    """Code TOTP (RFC 6238) à l'instant `at` (secondes Unix ; maintenant par défaut)."""
    return hotp(key, time_step(at, step_seconds), digits, algorithm)


def current_code(secret, at=None):
    """Code actuel pour un secret en base 32 (utilisé par les tests et le diagnostic)."""
    return totp(decode_secret(secret), at)


def verify(secret, code, at=None, last_step=0, window=WINDOW):
    """Vérifie un code saisi. Renvoie le numéro de pas accepté, ou None.

    - Le pas doit être strictement supérieur à `last_step` (dernier pas déjà
      utilisé par ce compte) : un même code ne sert jamais deux fois (anti-rejeu).
    - La comparaison est à temps constant et on examine toujours tous les pas
      de la fenêtre, pour ne rien révéler par la durée du calcul.
    """
    code = re.sub(r"[\s-]", "", code or "")
    if not _CODE_FORMAT.fullmatch(code):
        return None
    try:
        key = decode_secret(secret)
    except ValueError:
        return None
    center = time_step(at)
    accepted = None
    for step in range(center - window, center + window + 1):
        expected = hotp(key, step)
        same = hmac.compare_digest(expected.encode("ascii"), code.encode("ascii"))
        if same and step > last_step:
            accepted = step
    return accepted


def provisioning_uri(secret, account, issuer):
    """Adresse « otpauth:// » que les applications lisent dans un code QR.

    Format : https://github.com/google/google-authenticator/wiki/Key-Uri-Format
    """
    label = quote(f"{issuer}:{account}", safe="@:")
    query = urlencode(
        {"secret": secret, "issuer": issuer, "algorithm": "SHA1", "digits": DIGITS, "period": STEP_SECONDS},
        quote_via=quote,
    )
    return f"otpauth://totp/{label}?{query}"
