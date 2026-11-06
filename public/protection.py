"""Protections du parcours public : limitation de débit, jetons signés, contrôle d'origine.

Pourquoi des jetons signés et pas seulement la session ?
Dans la version intégrable (/integre/), la page est affichée dans une iframe
d'un autre site. Les navigateurs (Safari, Firefox, Chrome en navigation
privée…) refusent alors les cookies : ni la session, ni le cookie CSRF ne
sont utilisables. Le parcours « intégré » ne dépend donc d'aucun cookie : il
s'appuie sur des jetons signés par le serveur (django.core.signing), qui
n'ont besoin d'aucun stockage côté navigateur.
"""

import secrets
import time
from urllib.parse import urlsplit

from django.conf import settings
from django.core import signing
from django.urls import reverse

from core import security
from core.models import Booking

# --- Limitation de débit (par adresse IP réelle) ------------------------------
# Chaque valeur est une constante nommée pour être facile à ajuster.
# Une école, une mairie ou un opérateur mobile peut mettre beaucoup de familles derrière UNE adresse (NAT) :
# les seuils restent donc larges ; ils ne visent que les robots (la vraie protection est l'anti-robot).
CONSULT_LIMIT = 300  # consultations (disponibilités, formulaire) …
CONSULT_WINDOW = 10 * 60  # … par fenêtre de 10 minutes
BOOKING_LIMIT = 20  # tentatives de réservation …
BOOKING_WINDOW = 60 * 60  # … par heure
LOG_LIMIT = 3  # lignes de journal de sécurité par adresse, par type et par fenêtre de 10 minutes
LOG_WINDOW = 10 * 60

# --- Jetons signés -------------------------------------------------------------
FORM_TOKEN_SALT = "public.formulaire"
FORM_TOKEN_MAX_AGE = 3 * 60 * 60  # un formulaire reste utilisable 3 heures
SUCCESS_TOKEN_SALT = "public.confirmation"
SUCCESS_TOKEN_MAX_AGE = 10 * 60  # le lien de confirmation (version intégrée) vit 10 minutes
TOKEN_MAX_LENGTH = 200  # on refuse tout de suite un jeton plus long : ce n'est pas le nôtre

# --- Mémoire de la dernière réservation (page « merci ») ---------------------
SESSION_KEY = "public_derniere_reservation"
SESSION_MAX_AGE = 30 * 60  # la page de confirmation n'est consultable que 30 minutes
# Réservation à confirmer par e-mail : la page « Vérifiez votre boîte e-mail » reste consultable jusqu'à l'échéance
# de confirmation (jusqu'à 24 heures selon le réglage), plus cette marge pour lire « délai dépassé ». Sans cela, elle
# disparaissait au bout de 30 minutes (10 dans la version intégrée) alors que la réservation attendait encore.
AFTER_DEADLINE = 30 * 60
# Plafond absolu d'un jeton de la version intégrée (et du cookie ci-dessous), quel que soit le réglage du délai.
SUCCESS_TOKEN_HARD_MAX_AGE = 25 * 60 * 60

# --- Page « Vérifiez votre boîte e-mail » de la page autonome, après la fin de la session ----------------------
# La session des familles dure 8 heures au plus (SESSION_COOKIE_AGE), alors que le délai de confirmation peut aller
# jusqu'à 24 heures : passé 8 heures, la page et « Renvoyer l'e-mail » menaient sans un mot à l'accueil alors que la
# réservation attendait encore. Pour une réservation EN ATTENTE seulement, un cookie signé, envoyé aux seules
# adresses /merci/…, garde l'identifiant et l'heure de la réservation, comme le jeton de la version intégrée : il
# disparaît à la fermeture du navigateur (aucune date d'expiration), n'est jamais prolongé, 25 heures au plus, et la
# vue décide avec page_open (seulement tant que la réservation attend). La session n'est pas prolongée : elle sert
# aussi au lien personnel, qui garde ses 8 heures.
PAGE_COOKIE_NAME = "resco_merci"
PAGE_COOKIE_SALT = "public.merci"

# Préfixe des clés d'idempotence : les réservations faites par un agent n'utilisent pas le même.
IDEMPOTENCY_PREFIX = "web-"


# ---------------------------------------------------------------------------
# Limitation de débit et journal
# ---------------------------------------------------------------------------


def _ip(request):
    return getattr(request, "client_ip", None) or "inconnue"


def log_throttled(request, kind, **detail):
    """Écrit dans le journal de sécurité, mais pas plus de quelques lignes par adresse.

    Sans cette précaution, un robot pourrait remplir le journal (et la base)
    en envoyant des milliers de requêtes refusées.
    """
    if security.allow(f"public:log:{kind}:{_ip(request)}", LOG_LIMIT, LOG_WINDOW):
        security.log_event(kind, request, **detail)


def consult_allowed(request):
    """Vrai si cette adresse n'a pas dépassé son quota de consultations."""
    if security.allow(f"public:consult:{_ip(request)}", CONSULT_LIMIT, CONSULT_WINDOW):
        return True
    log_throttled(request, "public_rate_limited", scope="consultation")
    return False


def booking_allowed(request):
    """Vrai si cette adresse n'a pas dépassé son quota de tentatives de réservation."""
    if security.allow(f"public:book:{_ip(request)}", BOOKING_LIMIT, BOOKING_WINDOW):
        return True
    log_throttled(request, "public_rate_limited", scope="reservation")
    return False


# ---------------------------------------------------------------------------
# Jeton du formulaire (clé d'idempotence)
# ---------------------------------------------------------------------------


def _signer(salt):
    return signing.TimestampSigner(salt=salt)


def new_form_token():
    """Jeton à placer dans le champ caché du formulaire.

    Il contient une clé aléatoire (la « clé d'idempotence ») signée par le
    serveur : une famille ne peut pas inventer sa propre clé, et deux envois
    du même formulaire (double clic, renvoi) portent la même clé, donc ne
    créent qu'une seule réservation.
    """
    return _signer(FORM_TOKEN_SALT).sign(secrets.token_hex(16))


def read_form_token(token):
    """Renvoie la clé contenue dans le jeton, ou None s'il est absent, falsifié ou périmé."""
    if not token or len(token) > TOKEN_MAX_LENGTH:
        return None
    try:
        return _signer(FORM_TOKEN_SALT).unsign(token, max_age=FORM_TOKEN_MAX_AGE)
    except signing.BadSignature:  # SignatureExpired en est une sous-classe
        return None


def idempotency_key(form_key):
    """Clé enregistrée avec la réservation (champ Booking.idempotency_key, 64 caractères au plus)."""
    return IDEMPOTENCY_PREFIX + form_key


# ---------------------------------------------------------------------------
# Retrouver la réservation sur la page « merci »
# ---------------------------------------------------------------------------


def new_success_token(booking_id):
    """Jeton court pour la version intégrée (sans cookie) : il contient seulement l'identifiant."""
    return _signer(SUCCESS_TOKEN_SALT).sign(str(booking_id))


def read_success_token(token):
    """Identifiant de réservation contenu dans le jeton, ou None s'il est invalide ou périmé."""
    if not token or len(token) > TOKEN_MAX_LENGTH:
        return None
    try:
        value = _signer(SUCCESS_TOKEN_SALT).unsign(token, max_age=SUCCESS_TOKEN_MAX_AGE)
        return int(value)
    except (signing.BadSignature, ValueError):
        return None


def _signed_entry(token, salt):
    """(identifiant, instant d'émission) d'une valeur signée authentique de moins de 25 heures, sinon None."""
    if not token or len(token) > TOKEN_MAX_LENGTH:
        return None
    signer = _signer(salt)
    try:
        value = signer.unsign(token, max_age=SUCCESS_TOKEN_HARD_MAX_AGE)
        issued_at = signing.b62_decode(token.rsplit(signer.sep, 2)[1])
        return int(value), int(issued_at)
    except (signing.BadSignature, ValueError, IndexError):
        return None


def success_token_entry(token):
    """(identifiant, instant d'émission) d'un jeton authentique de moins de 25 heures, sinon None.

    La vue décide ensuite, avec `page_open`, si la page est encore consultable : 10 minutes en général, jusqu'à
    l'échéance de confirmation (plus une marge) pour une réservation à confirmer par e-mail.
    """
    return _signed_entry(token, SUCCESS_TOKEN_SALT)


def _page_cookie_path():
    return reverse("public:success")


def remember_in_cookie(request, response, booking):
    """Page autonome : cookie de secours pour une réservation en attente (voir PAGE_COOKIE_NAME), retiré sinon."""
    # Demande prioritaire à confirmer (Booking.CLAIM) comprise : elle attend la confirmation de la même façon.
    if booking.status in Booking.AWAITING_STATUSES and booking.confirm_by is not None:
        response.set_cookie(
            PAGE_COOKIE_NAME,
            _signer(PAGE_COOKIE_SALT).sign(str(booking.pk)),
            path=_page_cookie_path(),
            secure=settings.SESSION_COOKIE_SECURE,
            httponly=True,
            samesite="Lax",
        )
    else:
        forget_cookie(request, response)


def forget_cookie(request, response):
    """Retire le cookie de secours s'il est présent (autre réservation, page plus consultable)."""
    if PAGE_COOKIE_NAME in request.COOKIES:
        response.delete_cookie(PAGE_COOKIE_NAME, path=_page_cookie_path(), samesite="Lax")
    return response


def cookie_entry(request):
    """(identifiant, instant de la réservation) du cookie de secours, s'il est authentique, sinon None."""
    return _signed_entry(request.COOKIES.get(PAGE_COOKIE_NAME), PAGE_COOKIE_SALT)


def remember_in_session(request, booking_id):
    """Mémorise la réservation dans la session (parcours en page autonome)."""
    request.session[SESSION_KEY] = {"id": booking_id, "at": int(time.time())}


def session_entry(request):
    """(identifiant, instant de la réservation) mémorisés dans la session, quel que soit leur âge, sinon None."""
    saved = request.session.get(SESSION_KEY)
    if not isinstance(saved, dict):
        return None
    try:
        return int(saved["id"]), int(saved["at"])
    except (KeyError, TypeError, ValueError):
        return None


def recall_from_session(request):
    """Identifiant mémorisé dans la session, s'il existe et s'il est récent, sinon None."""
    entry = session_entry(request)
    if entry is None or time.time() - entry[1] > SESSION_MAX_AGE:
        return None
    return entry[0]


def page_open(since, window, booking, now=None):
    """Vrai si la page « merci » de cette réservation est encore consultable.

    `since` : instant de la réservation (session) ou d'émission du jeton (version intégrée) ; `window` : durée
    ordinaire (SESSION_MAX_AGE ou SUCCESS_TOKEN_MAX_AGE). Une réservation soumise à la confirmation par e-mail reste
    consultable jusqu'à son échéance plus AFTER_DEADLINE, pour que la famille sache où elle en est, mais SEULEMENT tant
    qu'elle n'est pas confirmée : en attente, ou annulée sans avoir été confirmée (page « délai dépassé »). Une fois
    confirmée, la fenêtre ordinaire s'applique de nouveau (relecture du correctif ux-familles#2 : la page restée
    ouverte sur un ordinateur partagé permettait, jusqu'à 24 h 30 plus tard, de changer l'adresse déjà prouvée).
    """
    now = time.time() if now is None else now
    if now - since <= window:
        return True
    return awaiting_confirmation(booking) and now <= booking.confirm_by.timestamp() + AFTER_DEADLINE


def awaiting_confirmation(booking):
    """Vrai si la réservation attend (ou attendait, avant l'échéance) la confirmation de la famille, sans l'avoir eue.

    Confirmée par la famille ou par un agent : faux.
    """
    return booking.never_confirmed and booking.status in (*Booking.AWAITING_STATUSES, Booking.Status.CANCELLED)


# ---------------------------------------------------------------------------
# Contrôle d'origine (version intégrée)
# ---------------------------------------------------------------------------


def same_origin_post(request):
    """Vrai si l'envoi du formulaire vient bien d'une page de ce service.

    Dans la version intégrée on ne peut pas utiliser le cookie CSRF de Django
    (voir l'en-tête de ce fichier). On vérifie donc l'en-tête « Origin » que
    le navigateur ajoute à tout envoi de formulaire : une page d'un autre site
    qui tenterait d'envoyer un formulaire à la place d'une famille serait
    refusée. À défaut d'« Origin » (très vieux navigateurs), on se rabat sur
    « Sec-Fetch-Site » ; sans aucun des deux, on laisse passer car le jeton
    signé du formulaire et la preuve anti-robot restent exigés.
    """
    origin = request.META.get("HTTP_ORIGIN")
    if origin is not None:
        # On compare l'hôte (et le port) seulement : derrière un frontal, le
        # schéma vu par Django peut différer de celui du navigateur.
        return urlsplit(origin).netloc.lower() == request.get_host().lower()
    fetch_site = request.META.get("HTTP_SEC_FETCH_SITE")
    if fetch_site is not None:
        return fetch_site == "same-origin"
    return True
