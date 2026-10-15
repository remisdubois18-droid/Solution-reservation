"""Liens personnels des familles.

Le jeton (256 bits) est dérivé par HMAC-SHA256 d'une clé du serveur et d'un
sel aléatoire propre au lien. En base, on ne stocke que le sel et l'empreinte
SHA-256 du jeton : une lecture de la base seule ne donne pas les liens. Le
jeton peut être recalculé pour être remis dans chaque e-mail. Révoquer un lien
en crée un nouveau : les anciens e-mails ne fonctionnent plus.
"""

import base64
import hashlib
import hmac
import secrets

from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from core.models import PersonalLink


def _key():
    secret = settings.RESCO_LINK_KEY or settings.SECRET_KEY
    return hashlib.sha256(("resco-personal-link:" + secret).encode("utf-8")).digest()


def hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _token_for(link_salt):
    digest = hmac.new(_key(), link_salt.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def issue_link(booking):
    """Révoque les liens actifs du rendez-vous, en crée un nouveau et renvoie le jeton."""
    PersonalLink.objects.filter(booking=booking, revoked_at__isnull=True).update(revoked_at=timezone.now())
    salt = secrets.token_hex(16)
    token = _token_for(salt)
    PersonalLink.objects.create(booking=booking, salt=salt, token_hash=hash_token(token))
    return token


def current_token(booking):
    """Jeton du lien actif (en crée un s'il n'y en a pas)."""
    link = PersonalLink.objects.filter(booking=booking, revoked_at__isnull=True).order_by("-created_at").first()
    if link is None:
        return issue_link(booking)
    return _token_for(link.salt)


def revoke_links(booking):
    return PersonalLink.objects.filter(booking=booking, revoked_at__isnull=True).update(revoked_at=timezone.now())


def resolve(token):
    """Renvoie le lien actif correspondant au jeton, ou None."""
    if not token or len(token) > 100:
        return None
    return (
        PersonalLink.objects.select_related("booking", "booking__teacher")
        .filter(token_hash=hash_token(token), revoked_at__isnull=True)
        .first()
    )


def link_url(token):
    return settings.RESCO_SITE_URL + reverse("personal:open", kwargs={"token": token})
