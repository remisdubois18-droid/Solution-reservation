"""Vérification anti-robot invisible par preuve de travail (format compatible ALTCHA).

Le serveur fournit un défi signé : trouver le nombre N (0 ≤ N ≤ maxnumber) tel
que SHA-256(sel + N) = défi. Le navigateur le calcule en arrière-plan pendant
que la famille remplit le formulaire (core/static/resco/js/antirobot.js), puis
envoie la solution avec le formulaire. Aucun service tiers, aucun cookie.
Chaque défi est valable 20 minutes et ne sert qu'une fois. Un formulaire resté ouvert plus longtemps redemande
un défi au moment de l'envoi (antirobot.js, REFRESH_AFTER_MS).

La signature couvre le sel ET le défi : la date d'expiration est écrite dans le sel, et comme
défi = SHA-256(sel + nombre), déplacer des chiffres du nombre vers la fin du sel ne change pas le calcul mais
multiplierait la date par 10, 100 ou 1000 (audit, securite-applicative#3). Une date plus lointaine que la durée de
validité est de toute façon refusée, et une date hors des bornes du calendrier ne provoque jamais d'erreur 500.
"""

import base64
import datetime as dt
import hashlib
import hmac
import json
import secrets
import time

from django.conf import settings
from django.db import IntegrityError, transaction

from core.models import UsedChallenge

ALGORITHM = "SHA-256"
VALIDITY_SECONDS = 20 * 60

def default_max_number():
    """Difficulté : le navigateur cherche un nombre entre 0 et ce maximum (environ la moitié en moyenne).

    250 000 essais : de l'ordre de la seconde pour un navigateur (fait pendant que la famille remplit le
    formulaire), mais un coût réel pour un script qui en demanderait des milliers. C'est un ralentisseur,
    pas une barrière : la limitation de débit et le champ piège complètent. Réglable : RESCO_ANTIROBOT_MAX.
    """
    return int(settings.RESCO_ANTIROBOT_MAX)


def _key():
    return hashlib.sha256(("resco-antirobot:" + settings.SECRET_KEY).encode("utf-8")).digest()


def _sign(salt, challenge):
    """Signature du sel et du défi ensemble (le séparateur « | » n'apparaît ni dans l'un ni dans l'autre)."""
    return hmac.new(_key(), f"{salt}|{challenge}".encode(), hashlib.sha256).hexdigest()


def create_challenge(max_number=None):
    maximum = max_number or default_max_number()
    expires = int(time.time()) + VALIDITY_SECONDS
    salt = f"{secrets.token_hex(12)}?expires={expires}"
    number = secrets.randbelow(maximum + 1)
    challenge = hashlib.sha256(f"{salt}{number}".encode()).hexdigest()
    return {
        "algorithm": ALGORITHM,
        "challenge": challenge,
        "maxnumber": maximum,
        "salt": salt,
        "signature": _sign(salt, challenge),
    }


def verify(payload_b64):
    """Vrai si la solution est correcte, signée par nous, non expirée et jamais utilisée."""
    if not payload_b64 or len(payload_b64) > 2000:
        return False
    try:
        payload = json.loads(base64.b64decode(payload_b64, validate=True).decode("utf-8"))
        algorithm = payload["algorithm"]
        challenge = str(payload["challenge"])
        number = int(payload["number"])
        salt = str(payload["salt"])
        signature = str(payload["signature"])
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError, UnicodeDecodeError, AttributeError):
        # Toute charge mal formée est simplement refusée (jamais d'erreur 500 pour un visiteur anonyme).
        return False
    if algorithm != ALGORITHM or number < 0 or number > 10 * default_max_number():
        return False
    if not hmac.compare_digest(_sign(salt, challenge), signature):
        return False
    if hashlib.sha256(f"{salt}{number}".encode()).hexdigest() != challenge:
        return False
    try:
        expires = int(salt.split("expires=", 1)[1])
    except (IndexError, ValueError):
        return False
    now = time.time()
    # Jamais plus loin que la durée de validité : un défi émis par ce serveur ne peut pas dépasser cette borne.
    if expires < now or expires > now + VALIDITY_SECONDS:
        return False
    try:
        expires_at = dt.datetime.fromtimestamp(expires, tz=dt.timezone.utc)
    except (ValueError, OverflowError, OSError):
        return False
    try:
        with transaction.atomic():
            UsedChallenge.objects.create(signature=signature, expires_at=expires_at)
    except IntegrityError:
        return False
    return True


def solve(challenge):
    """Résout un défi (utilisé par les tests automatiques)."""
    for number in range(challenge["maxnumber"] + 1):
        if hashlib.sha256(f"{challenge['salt']}{number}".encode()).hexdigest() == challenge["challenge"]:
            payload = {
                "algorithm": challenge["algorithm"],
                "challenge": challenge["challenge"],
                "number": number,
                "salt": challenge["salt"],
                "signature": challenge["signature"],
            }
            return base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
    raise ValueError("Défi sans solution")
