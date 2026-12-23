"""Outils de sécurité partagés : adresse IP réelle, limitation de débit, journal de sécurité."""

import contextvars
import datetime as dt
import ipaddress
import logging

from django.conf import settings
from django.db import connection, models, transaction
from django.utils import timezone

logger = logging.getLogger("resco.security")

# Événements du journal qui signalent un incident de l'annuaire LDAP (facultatif). /sante en affiche le
# nombre des 15 dernières minutes, sans changer son état ; le module accounts les enregistre.
LDAP_INCIDENT_EVENTS = ("ldap_unavailable", "ldap_service_rejected", "ldap_config_error")
# Même chose pour la connexion par le fournisseur d'identité (OIDC, facultative).
OIDC_INCIDENT_EVENTS = ("oidc_unavailable", "oidc_config_error", "oidc_token_invalid")


def _parse_ip(value):
    try:
        return ipaddress.ip_address(value.strip())
    except (ValueError, AttributeError):
        return None


def _normalize(ip):
    """Adresse retenue pour les limites de débit et les journaux.

    IPv4 : telle quelle. IPv6 : le préfixe /64 (une connexion domestique ou d'entreprise reçoit au minimum
    un /64 et peut changer d'adresse à chaque requête : sans regroupement, aucune limite ne s'appliquerait).
    Une IPv4 encapsulée en IPv6 (::ffff:a.b.c.d) redevient une IPv4. Le journal ne garde donc que le /64.
    """
    if ip.version == 6:
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False).network_address)
    return str(ip)


def normalize_ip(value):
    """Adresse telle que le journal l'enregistre (IPv6 : préfixe /64), pour la retrouver dans le journal. "" si la
    valeur n'est pas une adresse IP."""
    try:
        return _normalize(ipaddress.ip_address(str(value).strip()))
    except ValueError:
        return ""


def client_ip(request):
    """Adresse IP du visiteur.

    L'en-tête X-Forwarded-For n'est pris en compte que si la connexion vient
    d'un frontal de confiance (RESCO_TRUSTED_PROXIES). On prend alors l'adresse
    la plus à droite qui n'est pas elle-même un frontal de confiance.
    """
    remote = request.META.get("REMOTE_ADDR", "")
    trusted = {str(ip) for ip in (_parse_ip(p) for p in settings.RESCO_TRUSTED_PROXIES) if ip}
    remote_ip = _parse_ip(remote)
    if remote_ip is None:
        if remote:
            return None
        # Gunicorn derrière nginx sur un socket Unix : REMOTE_ADDR est vide. La connexion vient donc
        # forcément du frontal local, qui est de confiance : on lit l'adresse qu'il a transmise.
        remote_ip = ipaddress.ip_address("127.0.0.1")
        trusted = trusted | {"127.0.0.1"}
    if str(remote_ip) not in trusted:
        return _normalize(remote_ip)
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    for candidate in reversed([part for part in forwarded.split(",") if part.strip()]):
        ip = _parse_ip(candidate)
        if ip is None:
            break
        if str(ip) not in trusted:
            return _normalize(ip)
    return _normalize(remote_ip)


# Aperçu « Voir comme » en cours pendant la requête (core/preview.py) : {"real_user", "target", "label"}. Tout ce
# qui est noté pendant l'aperçu l'est au nom de l'administrateur, avec la mention du compte ou du profil vu.
PREVIEW = contextvars.ContextVar("resco_preview", default=None)


def _preview_key(key):
    """Compteur de l'administrateur pendant un aperçu « Voir comme » : jamais celui du collègue vu."""
    preview = PREVIEW.get()
    return key if preview is None else f"apercu:{preview['real_user'].pk}:{key}"


def _window_start(window_seconds):
    epoch = int(timezone.now().timestamp())
    return dt.datetime.fromtimestamp(epoch - epoch % window_seconds, tz=dt.timezone.utc)


def count(key, window_seconds):
    """Valeur actuelle du compteur `key` pour la fenêtre courante, SANS l'incrémenter (0 s'il n'existe pas)."""
    return count_raw(_preview_key(key), window_seconds)


def count_raw(key, window_seconds):
    """Comme `count`, sans le compteur d'un aperçu « Voir comme » (compteurs du site, core/security_alerts.py)."""
    from core.models import RateLimitBucket

    row = RateLimitBucket.objects.filter(key=key[:200], window_start=_window_start(window_seconds)).first()
    return row.count if row is not None else 0


def hit(key, window_seconds, start=None):
    """Incrémente le compteur `key` pour la fenêtre courante et renvoie sa valeur. Pendant un aperçu « Voir comme »
    (core/preview.py), les compteurs sont ceux de l'administrateur : l'aperçu n'épuise jamais les limites du
    collègue vu."""
    return hit_raw(_preview_key(key), window_seconds, start=start)


def hit_raw(key, window_seconds, start=None):
    """Comme `hit`, sans le compteur d'un aperçu « Voir comme » (compteurs du site, core/security_alerts.py)."""
    window_start = start or _window_start(window_seconds)  # `start` : fenêtre fixée par l'appelant (ip_limits)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO core_ratelimitbucket (key, window_start, count) VALUES (%s, %s, 1)
            ON CONFLICT (key, window_start)
            DO UPDATE SET count = core_ratelimitbucket.count + 1
            RETURNING count
            """,
            [key[:200], window_start],
        )
        return cursor.fetchone()[0]


def window_start(window_seconds):
    """Début de la fenêtre courante (à garder pour rendre un essai dans la même fenêtre : unhit)."""
    return _window_start(window_seconds)


def unhit(key, window_seconds, start=None):
    """Rend un essai compté par hit() (jamais sous zéro) : un essai réservé d'avance qui a réussi ne compte pas dans
    une limite des échecs (accounts/ip_limits.py). `start` : début de la fenêtre où l'essai a été compté (par défaut,
    la fenêtre courante) ; une requête à cheval sur deux fenêtres ne retire rien à la suivante."""
    from core.models import RateLimitBucket

    key = _preview_key(key)
    start = start or _window_start(window_seconds)
    RateLimitBucket.objects.filter(key=key[:200], window_start=start, count__gt=0).update(
        count=models.F("count") - 1
    )


def allow(key, limit, window_seconds):
    """Vrai tant que la limite n'est pas dépassée sur la fenêtre."""
    return hit(key, window_seconds) <= limit


def log_event(kind, request=None, user=None, **detail):
    from core.models import SecurityEvent

    preview = PREVIEW.get()
    if preview is not None:
        if user is None or user is preview["target"] or getattr(user, "pk", None) in (0, preview["target"].pk):
            user = preview["real_user"]
        detail.setdefault("seen_as", preview["label"])
    ip = getattr(request, "client_ip", None) if request is not None else None
    if user is not None and not getattr(user, "pk", None):
        user = None
    event = SecurityEvent.objects.create(kind=kind[:40], user=user, ip=ip, detail=detail)
    logger.info("security %s user=%s ip=%s %s", kind, getattr(user, "pk", None), ip, system_log_detail(user, detail))
    # Événement « à signaler » (audit EXP-04) : e-mail aux administrateurs et à l'adresse de sécurité. Ne lève jamais
    # d'exception (point de sauvegarde) et n'appelle jamais log_event.
    from core import security_alerts

    security_alerts.consider(event)
    from core import login_alerts  # import ici : login_alerts importe core.models

    if kind in login_alerts.FAILURE_KINDS and preview is None:
        # Échecs de connexion inhabituels : alerte de l'onglet « À traiter » (constat d'audit EXP-10). Le journal compte
        # plus que l'alerte : une erreur ici ne doit jamais faire échouer la page de connexion (point de sauvegarde,
        # pour ne pas gâcher la transaction de l'appelant).
        try:
            with transaction.atomic():
                login_alerts.check()
        except Exception:
            logger.exception("Contrôle des échecs de connexion inhabituels impossible.")


# Clés du détail d'un événement qui portent un numéro de rendez-vous : « booking » (le rendez-vous concerné),
# « previous » (l'ancien rendez-vous d'une réservation refaite, personal/views_confirmation.py) et « replaced » (le
# rendez-vous « Non » remplacé par un élève prioritaire, core/services/priority.py). Toute nouvelle clé
# qui désigne un rendez-vous dans un événement sans compte d'agent doit être ajoutée ici (le test
# administration/tests/test_donnees_personnelles_conformite.py relit les appels des espaces publics et familles).
FAMILY_BOOKING_KEYS = frozenset({"booking", "previous", "replaced"})


def system_log_detail(user, detail):
    """Détails recopiés dans le journal du système (journald), qui n'est touché ni par la purge ni par l'effacement.

    Pour une action de famille (aucun compte d'agent), tout numéro de rendez-vous est retiré (FAMILY_BOOKING_KEYS :
    le rendez-vous concerné et, pour une réservation refaite, l'ancien) : l'adresse IP qui reste dans ce journal
    (6 mois au plus, durée posée par l'installation) n'est plus reliée à un rendez-vous ni donc à la famille, même
    après un effacement à la demande (audit rgpd-donnees#3, relecture 1). Le journal de sécurité en base garde le
    détail complet (consultation par l'administrateur, extrait remis à la famille, effacement de l'adresse IP).
    Les actions des agents gardent tout leur détail.
    """
    if user is None and not FAMILY_BOOKING_KEYS.isdisjoint(detail):
        return {key: value for key, value in detail.items() if key not in FAMILY_BOOKING_KEYS}
    return detail
