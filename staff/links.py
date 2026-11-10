"""Construction des adresses de l'espace agents et validation de l'adresse de retour (« next »).

Après une action (annuler, déplacer…), l'agent revient là où il était, par exemple
sur la même semaine de l'agenda. L'adresse de retour voyage dans le paramètre
« next » : elle vient donc de l'extérieur et doit être validée, sinon un lien piégé
pourrait renvoyer l'agent vers un site malveillant (redirection ouverte).
"""

import re
from urllib.parse import urlencode, urlsplit

from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

# Les adresses de retour sont toutes dans l'espace agents.
STAFF_PREFIX = "/gestion/"
MAX_NEXT_LENGTH = 600
# Dans le chemin : « .. » (même encodé), « // » et les séparateurs encodés servent à sortir de l'espace agents.
_SUSPICIOUS_PATH = re.compile(r"(?i)(^|/)\.\.?(/|$)|//|%2e|%2f|%5c")


def url_with_query(name, *args, **params):
    """reverse() suivi des paramètres non vides : url_with_query("staff:agenda", prof=3) → /gestion/agenda?prof=3."""
    url = reverse(name, args=args)
    query = urlencode({key: value for key, value in params.items() if value not in (None, "", False)})
    return f"{url}?{query}" if query else url


def safe_next_url(request, value):
    """Renvoie `value` si c'est une adresse sûre de l'espace agents, sinon une chaîne vide."""
    if not value or len(value) > MAX_NEXT_LENGTH:
        return ""
    # Ni caractère de contrôle (retour à la ligne, tabulation, NUL…) ni antislash.
    if "\\" in value or any(ord(char) < 32 or ord(char) == 127 for char in value):
        return ""
    allowed = url_has_allowed_host_and_scheme(
        value, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    # Uniquement un chemin interne à l'espace agents (pas d'adresse complète, pas de « // » ni de « .. »).
    if not allowed or not value.startswith(STAFF_PREFIX):
        return ""
    if _SUSPICIOUS_PATH.search(urlsplit(value).path):
        return ""
    return value


def booking_links(pk, next_url=""):
    """Adresses des pages liées à un rendez-vous, avec le retour mémorisé."""
    return {
        "detail": url_with_query("staff:booking_detail", pk, next=next_url),
        "edit": url_with_query("staff:booking_edit", pk, next=next_url),
        "move": url_with_query("staff:booking_move", pk, next=next_url),
        # Changer la durée (version 0.6.1).
        "duration": url_with_query("staff:agenda_duration", "rendez-vous", pk, next=next_url),
        "cancel": url_with_query("staff:booking_cancel", pk, next=next_url),
        "link": url_with_query("staff:booking_link", pk, next=next_url),
        # Catégorie, couleur propre et rappel dans l'agenda (version 0.6.0).
        "look": url_with_query("staff:item_look", "rendez-vous", pk, next=next_url),
        "attendance": reverse("staff:booking_attendance", args=[pk]),
    }


# Sortes d'éléments dans les adresses « Déplacer » et « Dupliquer » de l'agenda (staff/agenda_moves.py).
ITEM_SLUGS = {"booking": "rendez-vous", "personal": "personnel", "opening": "ouverture", "closure": "fermeture"}


def item_move_url(kind, pk, next_url=""):
    """« Déplacer » un élément de l'agenda (rendez-vous, créneau personnel, ouverture, fermeture)."""
    return url_with_query("staff:agenda_move", ITEM_SLUGS[kind], pk, next=next_url)


def item_copy_url(kind, pk, next_url=""):
    """« Dupliquer » un créneau personnel, une ouverture ou une fermeture."""
    return url_with_query("staff:agenda_copy", ITEM_SLUGS[kind], pk, next=next_url)
