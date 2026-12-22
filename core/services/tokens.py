"""Liens personnels des familles.

Le jeton (256 bits) est dérivé par HMAC-SHA256 d'une clé du serveur et d'un
sel aléatoire propre au lien. En base, on ne stocke que le sel et l'empreinte
SHA-256 du jeton : une lecture de la table seule ne donne pas les liens (mais
la base ET la clé du serveur, RESCO_LINK_KEY ou SECRET_KEY, permettent de les
refabriquer). Le jeton peut être recalculé pour être remis dans chaque e-mail ;
le texte des e-mails est effacé après envoi. Révoquer un lien en crée un
nouveau : les anciens e-mails ne fonctionnent plus.
"""

import base64
import datetime as dt
import hashlib
import hmac
import secrets

from django.conf import settings
from django.db.models import F
from django.urls import reverse
from django.utils import timezone

from core.models import PersonalLink, SiteSettings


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
    """Jeton du lien actif (en crée un s'il n'y en a pas, même si un agent a révoqué les précédents).

    Pour un e-mail à la famille, utilisez email_token, qui respecte la révocation.
    """
    link = PersonalLink.objects.filter(booking=booking, revoked_at__isnull=True).order_by("-created_at").first()
    if link is None:
        return issue_link(booking)
    return _token_for(link.salt)


def active_token(booking):
    """Jeton du lien actif, ou None s'il n'y en a pas (par exemple lien révoqué par un agent). Ne crée rien."""
    link = PersonalLink.objects.filter(booking=booking, revoked_at__isnull=True).order_by("-created_at").first()
    return _token_for(link.salt) if link else None


def links_revoked(booking):
    """Vrai si le rendez-vous a eu des liens personnels et qu'ils sont tous révoqués (choix d'un agent)."""
    links = PersonalLink.objects.filter(booking=booking)
    return links.exists() and not links.filter(revoked_at__isnull=True).exists()


def email_token(booking):
    """Jeton à mettre dans un e-mail à la famille (rappel, confirmation, déplacement, demande de confirmation…).

    - lien actif : on le reprend ;
    - jamais eu de lien : on en crée un ;
    - liens existants mais tous révoqués : un agent l'a voulu (lien transmis à une mauvaise personne, conflit
      familial…) : on n'en recrée PAS, l'e-mail renvoie alors vers le conservatoire. La révocation reste durable
      jusqu'à ce qu'un agent envoie lui-même un nouveau lien (audit bugs-fonctionnels#6 : un déplacement par un
      agent recréait le lien et l'envoyait).
    """
    # Une seule requête : le lien actif le plus récent s'il y en a un, sinon le plus récent des liens révoqués.
    latest = (
        PersonalLink.objects.filter(booking=booking)
        .order_by(F("revoked_at").asc(nulls_first=True), "-created_at")
        .values_list("salt", "revoked_at")
        .first()
    )
    if latest is None:
        return issue_link(booking)
    salt, revoked_at = latest
    return _token_for(salt) if revoked_at is None else None


def reminder_token(booking):
    """Jeton à mettre dans un e-mail de rappel : même règle que email_token (nom gardé pour les appels existants)."""
    return email_token(booking)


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


def link_expired(booking, now=None, site=None):
    """Vrai si le lien personnel de ce rendez-vous ne doit plus s'ouvrir (audit RGP-15) : plus de
    SiteSettings.personal_link_days jours après la fin du rendez-vous. Réglage vide : jamais (le lien vaut jusqu'à
    l'anonymisation, comme avant ce réglage)."""
    days = (site or SiteSettings.load()).personal_link_days
    if not days:
        return False
    return (now or timezone.now()) > booking.ends_at + dt.timedelta(days=days)


def link_url(token):
    return settings.RESCO_SITE_URL + reverse("personal:open", kwargs={"token": token})
