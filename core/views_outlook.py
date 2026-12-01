"""Abonnement d'agenda d'un professeur pour Outlook : /calendrier/<jeton>.ics (core/services/outlook.py).

Adresse publique (Outlook la lit sans se connecter) : le jeton secret est la seule protection.
- Réponse « introuvable » (404, même texte) pour un jeton inconnu, une adresse désactivée, un abonnement désactivé
  dans les Paramètres ou un professeur parti : rien ne dit lequel.
- Limitation de débit par adresse IP (tous les professeurs d'un même établissement passent souvent par la même) et par
  adresse d'abonnement ; dépassée : 429 avec Retry-After, noté une fois au journal de sécurité (sans le jeton).
- Jamais le jeton dans un journal : core/logging.py et la table $resco_uri_masque de deploy/nginx/resco-http.inc le
  masquent, et l'emplacement nginx de /calendrier/ n'écrit au journal d'erreurs que le niveau « crit ».
- Cache : « private » (aucun cache partagé ne garde la réponse) et 15 minutes ; ETag pour une relecture sans
  contenu quand rien n'a changé (le texte est identique d'une lecture à l'autre, outlook.feed_text).
"""

import hashlib

from django.http import HttpResponse, HttpResponseNotModified
from django.views.decorators.http import require_safe

from core import security
from core.models import SiteSettings
from core.services import mail, outlook

# Lectures par heure : par adresse IP (un établissement entier derrière une seule adresse), par abonnement (Outlook
# relit toutes les heures environ ; un poste et un téléphone abonnés en plus restent loin de la limite).
IP_LIMIT = 600
FEED_LIMIT = 120
WINDOW_SECONDS = 3600

NOT_FOUND_TEXT = "Adresse d'agenda introuvable, ou lien avec Outlook coupé.\n"


def _not_found():
    response = HttpResponse(NOT_FOUND_TEXT, status=404, content_type="text/plain; charset=utf-8")
    response["Cache-Control"] = "no-store"
    return response


def _too_many():
    response = HttpResponse(
        "Trop de demandes. Réessayez dans une heure.\n", status=429, content_type="text/plain; charset=utf-8"
    )
    response["Retry-After"] = str(WINDOW_SECONDS)
    response["Cache-Control"] = "no-store"
    return response


def _allowed(request, key, limit, scope, **detail):
    """Vrai tant que la limite n'est pas dépassée ; le premier refus de la fenêtre est noté au journal."""
    count = security.hit(key, WINDOW_SECONDS)
    if count == limit + 1:
        security.log_event("calendar_feed_rate_limited", request, scope=scope, **detail)
    return count <= limit


@require_safe
def calendar_feed(request, token):
    ip = getattr(request, "client_ip", None) or "inconnue"
    if not _allowed(request, f"calendrier-ip:{ip}", IP_LIMIT, "ip"):
        return _too_many()
    site = SiteSettings.load()
    if not outlook.feed_enabled(site):
        return _not_found()
    feed = outlook.resolve(token)
    if feed is None or mail.teacher_has_left(feed.teacher):
        return _not_found()
    # Compté par adresse (début de l'empreinte du jeton), pas par professeur : après « Changer d'adresse » (adresse
    # qui a fui et qu'on martèle), la nouvelle adresse a son propre compteur et répond aussitôt.
    if not _allowed(
        request, f"calendrier:{feed.token_hash[:16]}", FEED_LIMIT, "abonnement", teacher=feed.teacher_id
    ):
        return _too_many()
    outlook.note_use(feed)
    text = outlook.feed_text(feed, site=site)
    etag = '"' + hashlib.sha256(text.encode("utf-8")).hexdigest()[:32] + '"'
    if etag in request.headers.get("If-None-Match", ""):
        response = HttpResponseNotModified()
    else:
        response = HttpResponse(text, content_type="text/calendar; charset=utf-8")
        response["Content-Disposition"] = 'inline; filename="agenda.ics"'
    response["ETag"] = etag
    response["Cache-Control"] = f"private, max-age={outlook.FEED_CACHE_SECONDS}"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response
