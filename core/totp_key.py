"""Clé du serveur pour la double authentification : chiffrement du secret TOTP en base.

Pourquoi : le secret TOTP permet de calculer les codes de l'agent. Stocké en clair, une copie de la base ou
d'une sauvegarde suffisait pour fabriquer les codes de TOUS les agents (limite n° 2 de
docs/securite/mesures.md). Il est désormais chiffré avec une clé qui n'est PAS dans la base :
RESCO_TOTP_KEY, dans /etc/resco/resco.env (générée par deploy/install.sh et deploy/upgrade.sh).
La même clé sert aussi à hacher les codes de secours (accounts/recovery.py).

Pourquoi la seule bibliothèque standard (et pas la bibliothèque « cryptography ») : le besoin est minuscule
(une vingtaine de secrets de 32 caractères) et la construction ci-dessous n'utilise qu'HMAC-SHA256, primitive
normalisée (RFC 2104, FIPS 198-1) et déjà employée partout dans le projet (TOTP, liens personnels). Ajouter une
dépendance compilée, mise à jour souvent pour des failles qui ne nous concernent pas, irait contre la politique
de dépendances (ENF-01, ENF-08). Justification complète : docs/securite/mesures.md, §3.1.

Construction (version « t1 ») : « chiffrer puis authentifier », clés séparées, nonce aléatoire.
- Trois sous-clés sont dérivées de la clé du serveur K par HMAC-SHA256 avec des étiquettes distinctes :
  chiffrement (Kc), intégrité (Km), identifiant de clé (8 caractères, pour savoir quelle clé a servi).
- Chiffrement : nonce de 16 octets tiré au hasard (module secrets) ; flux = HMAC(Kc, nonce ‖ compteur sur
  4 octets) pour compteur = 0, 1, … (HMAC utilisé comme fonction pseudo-aléatoire en mode compteur, comme la
  dérivation de clés de NIST SP 800-108) ; chiffré = texte ⊕ flux.
- Intégrité : étiquette = HMAC(Km, contexte ‖ identifiant de clé ‖ nonce ‖ chiffré), 32 octets, comparée à
  temps constant AVANT tout déchiffrement. Le contexte (« core.StaffUser.totp_secret ») empêche de réutiliser
  ce chiffré pour un autre usage de la même clé.
- Format stocké : « t1:<identifiant de clé>:<base64url(nonce ‖ chiffré ‖ étiquette)> ».
Le nonce de 128 bits rend une collision (même nonce, même clé) négligeable pour les quelques centaines de
chiffrements de toute la vie de l'application.

Ce que cela ne protège PAS : quelqu'un qui lit à la fois la base ET /etc/resco/resco.env (compromission du
serveur lui-même) ; quelqu'un qui peut ÉCRIRE dans la base (il peut de toute façon remplacer un compte entier).

Rotation de la clé : nouvelle clé dans RESCO_TOTP_KEY, ancienne(s) dans RESCO_TOTP_OLD_KEYS (séparées par
des virgules), redémarrage, puis « resco-manage totp_key --rechiffrer ». Procédure :
docs/exploitation/configuration.md. Perte de la clé : chaque agent doit réactiver son téléphone.
"""

import base64
import binascii
import functools
import hashlib
import hmac
import logging
import secrets

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import models

logger = logging.getLogger("resco.security")

VERSION = "t1"
NONCE_BYTES = 16
TAG_BYTES = 32
KEY_ID_LENGTH = 8
# Longueur minimale de la clé (texte) : install.sh en génère 86 caractères (64 octets aléatoires).
MIN_KEY_LENGTH = 32
# Taille maximale d'un texte chiffré par ce module (le secret TOTP fait 32 caractères ; les codes de secours
# gardés un instant dans la session, environ 140).
MAX_PLAINTEXT_BYTES = 512
# Contexte lié au chiffré du secret TOTP (voir plus haut).
TOTP_CONTEXT = b"core.StaffUser.totp_secret"

MISSING_KEY_MESSAGE = (
    "RESCO_TOTP_KEY est absente ou trop courte (au moins 32 caractères) dans /etc/resco/resco.env. "
    "Elle chiffre les secrets de double authentification : deploy/upgrade.sh la génère si elle manque."
)


class UnreadableSecret(str):
    """Secret présent en base mais illisible (clé perdue ou changée, valeur altérée, valeur en clair).

    Son texte, « !illisible », n'est pas du base 32 : aucun code n'est accepté (échec fermé), mais `has_mfa`
    reste vrai : l'activation d'un nouveau téléphone reste fermée tant qu'un administrateur n'a pas réinitialisé
    la double authentification. La valeur brute (`raw`) est réenregistrée telle quelle
    (EncryptedTotpSecretField.get_prep_value) : remettre la bonne clé suffit à tout retrouver.
    """

    TEXT = "!illisible"

    def __new__(cls, raw):
        obj = super().__new__(cls, cls.TEXT)
        obj.raw = raw
        return obj


class KeyUnavailable(ImproperlyConfigured):
    """La clé du serveur manque (production ou recette) : rien ne peut être chiffré."""


@functools.lru_cache(maxsize=16)
def _derive(master, label):
    return hmac.new(master.encode("utf-8"), label, hashlib.sha256).digest()


def key_id(master):
    """Identifiant court (8 caractères hexadécimaux) d'une clé : ne révèle rien de la clé elle-même."""
    return _derive(master, b"resco-totp-id-v1").hex()[:KEY_ID_LENGTH]


def current_key():
    """Clé du serveur en service (texte). Lève KeyUnavailable si elle manque en production ou en recette.

    En développement et en test seulement, une clé est dérivée de SECRET_KEY si RESCO_TOTP_KEY est vide.
    """
    configured = (getattr(settings, "RESCO_TOTP_KEY", "") or "").strip()
    if configured:
        if len(configured) < MIN_KEY_LENGTH:
            raise KeyUnavailable(MISSING_KEY_MESSAGE)
        return configured
    if settings.IS_PRODUCTION_LIKE:
        raise KeyUnavailable(MISSING_KEY_MESSAGE)
    return "dev-uniquement:" + settings.SECRET_KEY


def known_keys():
    """Clé en service puis anciennes clés (RESCO_TOTP_OLD_KEYS), pour relire les valeurs d'avant une rotation."""
    keys = [current_key()]
    for old in getattr(settings, "RESCO_TOTP_OLD_KEYS", []) or []:
        old = old.strip()
        if len(old) >= MIN_KEY_LENGTH and old not in keys:
            keys.append(old)
    return keys


def _stream(master, nonce, length):
    """Flux pseudo-aléatoire : HMAC(Kc, nonce ‖ compteur), blocs de 32 octets mis bout à bout."""
    enc_key = _derive(master, b"resco-totp-enc-v1")
    blocks = []
    for counter in range((length + 31) // 32):
        blocks.append(hmac.new(enc_key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest())
    return b"".join(blocks)[:length]


def _tag(master, context, kid, nonce, ciphertext):
    mac_key = _derive(master, b"resco-totp-mac-v1")
    message = VERSION.encode("ascii") + b"|" + context + b"|" + kid.encode("ascii") + b"|" + nonce + ciphertext
    return hmac.new(mac_key, message, hashlib.sha256).digest()


def encrypt(plaintext, context=TOTP_CONTEXT, master=None):
    """Chiffre un texte court (str) avec la clé en service. Renvoie « t1:<id>:<base64url> »."""
    master = master or current_key()
    data = plaintext.encode("utf-8")
    if len(data) > MAX_PLAINTEXT_BYTES:
        raise ValueError("Texte trop long pour ce chiffrement.")
    nonce = secrets.token_bytes(NONCE_BYTES)
    ciphertext = bytes(a ^ b for a, b in zip(data, _stream(master, nonce, len(data)), strict=True))
    kid = key_id(master)
    blob = nonce + ciphertext + _tag(master, context, kid, nonce, ciphertext)
    return f"{VERSION}:{kid}:{base64.urlsafe_b64encode(blob).rstrip(b'=').decode('ascii')}"


def is_encrypted(value):
    """Vrai si `value` a la forme d'une valeur chiffrée par ce module (sans rien vérifier d'autre)."""
    return isinstance(value, str) and value.startswith(VERSION + ":")


def key_id_of(value):
    """Identifiant de la clé qui a chiffré `value`, ou "" si ce n'est pas une valeur chiffrée."""
    if not is_encrypted(value):
        return ""
    return value.split(":", 2)[1] if value.count(":") >= 2 else ""


def decrypt(value, context=TOTP_CONTEXT, keys=None):
    """Déchiffre une valeur produite par encrypt(). Lève ValueError si elle est altérée, mal formée, ou si
    aucune clé connue ne correspond. L'étiquette d'intégrité est vérifiée AVANT le déchiffrement."""
    if not is_encrypted(value):
        raise ValueError("Valeur non chiffrée.")
    try:
        _version, kid, encoded = value.split(":", 2)
        blob = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
    except (ValueError, binascii.Error) as error:
        raise ValueError("Valeur chiffrée mal formée.") from error
    if len(blob) < NONCE_BYTES + TAG_BYTES:
        raise ValueError("Valeur chiffrée trop courte.")
    nonce, ciphertext, tag = blob[:NONCE_BYTES], blob[NONCE_BYTES:-TAG_BYTES], blob[-TAG_BYTES:]
    for master in keys if keys is not None else known_keys():
        if not hmac.compare_digest(key_id(master), kid):
            continue
        if not hmac.compare_digest(_tag(master, context, kid, nonce, ciphertext), tag):
            continue  # étiquette fausse (ou, très improbable, deux clés au même identifiant) : clé suivante
        plain = bytes(a ^ b for a, b in zip(ciphertext, _stream(master, nonce, len(ciphertext)), strict=True))
        try:
            return plain.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError("Texte déchiffré invalide.") from error
    raise ValueError("Aucune clé connue ne correspond à cette valeur, ou valeur altérée.")


def hash_key(master, label):
    """Sous-clé dérivée pour un autre usage (codes de secours : accounts/recovery.py). Préfixe distinct de celui
    des sous-clés internes : aucune étiquette ne peut redonner la clé de chiffrement ou d'intégrité."""
    return _derive(master, b"resco-hash-" + label.encode("ascii") + b"-v1")


class EncryptedTotpSecretField(models.CharField):
    """Champ texte chiffré de façon transparente : en Python, le secret en clair ; en base, « t1:… ».

    - Lecture : déchiffrement ; une valeur illisible devient un UnreadableSecret (aucun code accepté, journal).
    - Écriture : chiffrement avec la clé en service (nouveau nonce à chaque écriture). La chaîne vide reste
      vide (compte sans double authentification : les filtres `totp_secret=""` continuent de marcher).
    Seule l'égalité avec "" a un sens dans un filtre : deux chiffrements du même secret diffèrent.
    """

    def from_db_value(self, value, expression, connection):
        if not value:
            return value
        try:
            return decrypt(value)
        except ValueError:
            logger.error("Secret de double authentification illisible (clé %s inconnue ou valeur altérée).",
                         key_id_of(value) or "absente")
            return UnreadableSecret(value)
        except KeyUnavailable:
            logger.error("Secret de double authentification illisible : RESCO_TOTP_KEY absente.")
            return UnreadableSecret(value)

    def to_python(self, value):
        return value

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        if not value:
            return value
        if isinstance(value, UnreadableSecret):
            return value.raw
        return encrypt(str(value))
