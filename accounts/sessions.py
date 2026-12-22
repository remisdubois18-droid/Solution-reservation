"""Sessions simultanées des agents : limite, liste et fermeture (page « Mes sessions »).

Règles (docs/securite/mesures.md, §3.1) :
- chaque connexion COMPLÈTE (double authentification faite, quel que soit le mode : compte local, annuaire, compte
  Microsoft) est enregistrée par register(), appelée par accounts.authentication.complete_login ;
- au-delà de N sessions ouvertes pour le même agent (réglage « sessions simultanées par agent », 3 par défaut, de 1
  à 10), la PLUS ANCIENNE est fermée, et non la nouvelle connexion refusée : l'agent légitime qui se connecte n'est
  jamais bloqué ; le poste dont la session est fermée revient simplement à la page de connexion (sans motif affiché :
  la page de connexion ne sait pas pourquoi la session a disparu). Chaque fermeture est inscrite au journal de
  sécurité (« session_limit_closed ») ;
- une session est « ouverte » tant que sa session Django existe, appartient encore à l'agent avec la même empreinte
  de mot de passe (un changement de mot de passe invalide les autres sessions), et n'a dépassé ni le délai
  d'inactivité ni la durée maximale (mêmes règles que core.middleware.StaffIdleTimeoutMiddleware) ;
- fermer une session = supprimer sa session Django (le navigateur concerné se retrouve déconnecté à sa requête
  suivante) et sa ligne StaffSession.

Données gardées (core.models.StaffSession) : date de connexion, appareil approximatif (navigateur et système, tirés
de l'en-tête User-Agent, jamais l'en-tête lui-même), adresse IP masquée (dernier octet en IPv4, au-delà des trois
premiers groupes en IPv6). Aucune requête de plus par page : seuls la connexion et la page « Mes sessions » lisent
cette table.
"""

import datetime as dt
import ipaddress

from django.conf import settings
from django.contrib.auth import HASH_SESSION_KEY
from django.contrib.auth.signals import user_logged_out
from django.contrib.sessions.models import Session
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.dispatch import receiver
from django.utils import timezone
from django.utils.crypto import constant_time_compare

from core import security
from core.middleware import SESSION_ACTIVITY, SESSION_LOGIN_AT, idle_limit_seconds
from core.models import SiteSettings, StaffSession, StaffUser

MAX_SESSIONS_DEFAULT = 3
MAX_SESSIONS_MIN = 1
MAX_SESSIONS_MAX = 10

# Navigateurs et systèmes reconnus dans l'en-tête User-Agent, dans l'ordre de recherche (le premier qui correspond
# l'emporte : Edge et Opera se présentent aussi comme Chrome, Chrome comme Safari, Android comme Linux).
BROWSERS = (
    ("Edg/", "Edge"),
    ("OPR/", "Opera"),
    ("Firefox/", "Firefox"),
    ("FxiOS/", "Firefox"),
    ("CriOS/", "Chrome"),
    ("Chrome/", "Chrome"),
    ("Safari/", "Safari"),
)
SYSTEMS = (
    ("Windows", "Windows"),
    ("Android", "Android"),
    ("iPhone", "iPhone"),
    ("iPad", "iPad"),
    ("Mac OS X", "macOS"),
    ("CrOS", "ChromeOS"),
    ("Linux", "Linux"),
)


def max_sessions():
    """Limite réglée par l'administrateur, bornée entre 1 et 10 quoi qu'il y ait en base."""
    value = SiteSettings.load().staff_max_sessions or MAX_SESSIONS_DEFAULT
    return min(max(value, MAX_SESSIONS_MIN), MAX_SESSIONS_MAX)


def describe_device(user_agent):
    """« Firefox · Windows » : navigateur et système, sans version ni autre détail de l'en-tête."""
    text = str(user_agent or "")[:512]
    browser = next((name for marker, name in BROWSERS if marker in text), "Navigateur inconnu")
    system = next((name for marker, name in SYSTEMS if marker in text), "système inconnu")
    return f"{browser} · {system}"


def mask_address(ip):
    """Adresse IP masquée : « 192.0.2.x » (IPv4) ou « 2001:db8:85a3:… » (IPv6, trois premiers groupes)."""
    try:
        address = ipaddress.ip_address(str(ip or ""))
    except ValueError:
        return ""
    if address.version == 4:
        return ".".join(str(address).split(".")[:3]) + ".x"
    groups = address.exploded.split(":")[:3]
    return ":".join(group.lstrip("0") or "0" for group in groups) + ":…"


def register(request, user):
    """Enregistre la session qui vient d'être ouverte, puis ferme les plus anciennes au-delà de la limite.

    Appelée par complete_login, après le renouvellement de la clé de session. Le verrou sur la ligne de l'agent
    range les connexions simultanées d'un même agent l'une après l'autre : deux connexions au même instant ne
    peuvent pas dépasser ensemble la limite.
    """
    session = request.session
    if session.session_key is None:
        session.save()
    key = session.session_key
    now = timezone.now()
    with transaction.atomic():
        StaffUser.objects.select_for_update().filter(pk=user.pk).first()
        StaffSession.objects.update_or_create(
            session_key=key,
            defaults={
                "user": user,
                "created_at": now,
                "device": describe_device(request.headers.get("User-Agent")),
                "network": mask_address(getattr(request, "client_ip", None)),
            },
        )
        limit = max_sessions()
        others = [entry for entry in open_sessions(user) if entry.session_key != key]
        excess = others[: max(0, len(others) + 1 - limit)]  # les plus anciennes d'abord
        if excess:
            _close(excess)
            security.log_event(
                "session_limit_closed",
                request,
                user=user,
                limit=limit,
                closed=len(excess),
            )
    return len(excess)


def open_sessions(user):
    """Sessions ouvertes de l'agent, de la plus ancienne à la plus récente, avec `last_activity` (date ou None).

    Les lignes des sessions déjà terminées (déconnexion, inactivité, durée maximale, fermeture par un
    administrateur) sont effacées au passage."""
    entries = list(StaffSession.objects.filter(user=user).order_by("created_at", "pk"))
    if not entries:
        return []
    now = timezone.now()
    idle_limit = idle_limit_seconds()
    stored = {
        session.session_key: session
        for session in Session.objects.filter(session_key__in=[e.session_key for e in entries], expire_date__gt=now)
    }
    alive, ended = [], []
    for entry in entries:
        session = stored.get(entry.session_key)
        last_activity = _still_open(session, user, entry, now, idle_limit) if session is not None else False
        if last_activity is False:
            ended.append(entry.pk)
        else:
            entry.last_activity = last_activity
            alive.append(entry)
    if ended:
        # Effacées seulement si leur session n'existe TOUJOURS pas sous la clé relue : une ligne dont la clé vient
        # d'être renouvelée (core.session_store, dans une autre requête) n'est pas perdue.
        alive_key = Session.objects.filter(session_key=OuterRef("session_key"), expire_date__gt=now)
        stale = StaffSession.objects.filter(pk__in=ended)
        # Session présente mais terminée (inactivité, durée, mot de passe changé) : effacée sans condition.
        finished = [entry.pk for entry in entries if entry.pk in ended and entry.session_key in stored]
        stale.filter(Q(pk__in=finished) | ~Exists(alive_key)).delete()
    return alive


def _still_open(session, user, entry, now, idle_limit):
    """False si la session est terminée ; sinon la date de dernière activité connue (ou None).

    Une session dont la date de connexion n'est pas encore enregistrée (connexion en cours dans une autre requête)
    reste comptée : la compter à tort ne ferme qu'une session de plus, l'oublier laisserait dépasser la limite."""
    try:
        data = session.get_decoded()
    except Exception:  # noqa: BLE001 — session illisible : elle ne permet plus aucun accès
        return False
    if str(data.get("_auth_user_id")) != str(user.pk):
        return False
    # Session invalidée par un changement de mot de passe (django.contrib.auth la refusera à sa prochaine requête).
    # Comme django.contrib.auth (get_user), une empreinte faite avec une ancienne clé de SECRET_KEY_FALLBACKS reste
    # valable : sans cela, pendant un changement de clé par prudence, la session serait oubliée ici (ni comptée dans
    # la limite, ni visible dans « Mes sessions ») alors que Django l'accepte encore.
    stored = str(data.get(HASH_SESSION_KEY, ""))
    if not any(
        constant_time_compare(stored, expected)
        for expected in (user.get_session_auth_hash(), *user.get_session_auth_fallback_hash())
    ):
        return False
    seconds = int(now.timestamp())
    login_at, last = data.get(SESSION_LOGIN_AT), data.get(SESSION_ACTIVITY)
    if isinstance(login_at, int) and isinstance(last, int):
        if seconds - last > idle_limit or seconds - login_at > settings.SESSION_COOKIE_AGE:
            return False
        return dt.datetime.fromtimestamp(last, tz=dt.UTC)
    if now - entry.created_at > dt.timedelta(seconds=settings.SESSION_COOKIE_AGE):
        return False
    return None


def close_session(request, user, entry_id):
    """Ferme une autre session de l'agent (page « Mes sessions »). Renvoie True si une session a été fermée.
    La session en cours n'est jamais fermée ici : l'agent utilise le bouton « Se déconnecter »."""
    with transaction.atomic():
        entries = list(
            StaffSession.objects.select_for_update()
            .filter(pk=entry_id, user=user)
            .exclude(session_key=request.session.session_key)
        )
        if not entries:
            return False
        _close(entries)
    security.log_event("session_closed", request, user=user, closed=1)
    return True


def close_other_sessions(request, user):
    """Ferme toutes les autres sessions de l'agent. Renvoie leur nombre."""
    with transaction.atomic():
        entries = list(
            StaffSession.objects.select_for_update().filter(user=user).exclude(session_key=request.session.session_key)
        )
        _close(entries)
    if entries:
        security.log_event("session_closed", request, user=user, closed=len(entries))
    return len(entries)


def _close(entries):
    keys = [entry.session_key for entry in entries]
    Session.objects.filter(session_key__in=keys).delete()
    StaffSession.objects.filter(pk__in=[entry.pk for entry in entries]).delete()


@receiver(user_logged_out)
def forget_on_logout(sender, request=None, **kwargs):
    """Déconnexion (bouton, inactivité, durée maximale) : la ligne de la session disparaît avec elle."""
    key = getattr(getattr(request, "session", None), "session_key", None)
    if key:
        StaffSession.objects.filter(session_key=key).delete()
