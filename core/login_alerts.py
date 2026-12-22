"""Échecs de connexion inhabituels (constat d'audit EXP-10) et échecs vus par l'agent à sa connexion.

1. Alerte de l'onglet « À traiter » (administration/todo.py), pour les administrateurs : quand le nombre d'échecs de
   connexion (FAILURE_KINDS, tous comptes confondus, adresses inconnues comprises) sur les dernières 24 heures atteint
   le seuil RESCO_LOGIN_ALERT_FAILURES, une alerte (core.models.LoginFailureAlert) est ouverte. Elle reste affichée,
   même une fois les 24 heures passées, jusqu'à ce qu'un administrateur la marque comme vue. Les échecs déjà comptés
   dans une alerte vue ne rouvrent pas d'alerte : le compte repart de ce moment-là.

   Le contrôle se fait à l'écriture de chaque échec (core.security.log_event) : l'alerte s'ouvre même si personne
   n'ouvre l'administration pendant l'attaque. Un échec coûte une requête de comptage (index sur la date) ; une
   alerte déjà ouverte n'en coûte qu'une, plus légère. Les limites de débit de la connexion bornent ce nombre.

2. À la connexion d'un agent (accounts.authentication.complete_login) : nombre d'échecs sur SON compte depuis sa
   dernière connexion, affiché dans un message.

Rien ici ne lit ni n'écrit de coordonnée : seulement des nombres et des dates.
"""

import datetime as dt

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Max, Q

from core import timeutils
from core.models import LoginFailureAlert, SecurityEvent

# Échecs de connexion : mot de passe (local, annuaire, compte Microsoft, lien d'activation) et code de double
# authentification (faux, déjà utilisé ; code de secours compris). « account_locked » n'est qu'une conséquence d'échecs
# déjà comptés.
FAILURE_KINDS = ("login_failed", "mfa_failed", "mfa_replay")
# Motifs de login_failed qui disent une panne ou un réglage fautif, pas un mot de passe ou un code refusé : annuaire ou
# compte Microsoft injoignable, mal réglé, étape expirée. Ils ne comptent ni pour l'alerte, ni dans le message à
# l'agent (une panne d'une matinée ne doit pas faire croire à une attaque). Ils restent dans le journal de sécurité.
SYSTEM_REASONS = (
    "ldap_unavailable",
    "ldap_misconfigured",
    "ldap_service_rejected",
    "oidc_unavailable",
    "oidc_misconfigured",
    "oidc_provider_error",
    "oidc_state",
    "oidc_no_flow",
)
# Code faux d'un compte d'annuaire : accounts/views.py écrit « mfa_failed » puis « login_failed » avec ce motif pour le
# même essai. Seul le premier est compté.
DOUBLED_REASONS = ("ldap_bad_code",)
WINDOW = dt.timedelta(hours=24)


def threshold():
    """Seuil d'échecs sur 24 heures ; 0 : alerte désactivée."""
    return settings.RESCO_LOGIN_ALERT_FAILURES


def failures():
    """Échecs de connexion du journal, sans SYSTEM_REASONS ni DOUBLED_REASONS. « @> » (contains) : jamais NULL, donc un
    événement sans motif n'est pas écarté par erreur."""
    ignored = Q()
    for reason in SYSTEM_REASONS + DOUBLED_REASONS:
        ignored |= Q(detail__contains={"reason": reason})
    return SecurityEvent.objects.filter(kind__in=FAILURE_KINDS).exclude(ignored)


def open_alert():
    """L'alerte ouverte (pas encore vue), ou None."""
    return LoginFailureAlert.objects.filter(seen_at__isnull=True).first()


def check(now=None):
    """Ouvre une alerte si les échecs des dernières 24 heures atteignent le seuil. Appelé après chaque échec."""
    limit = threshold()
    if not limit or LoginFailureAlert.objects.filter(seen_at__isnull=True).exists():
        return None
    now = now or timeutils.now()
    since = now - WINDOW
    last_seen = LoginFailureAlert.objects.aggregate(last=Max("seen_at"))["last"]
    if last_seen is not None and last_seen > since:
        since = last_seen  # échecs déjà vus par un administrateur : ils ne rouvrent pas d'alerte
    if failures().filter(at__gt=since, at__lte=now)[:limit].count() < limit:
        return None
    try:
        # Point de sauvegarde : deux échecs simultanés ne peuvent ouvrir qu'une alerte (contrainte loginalert_one_open),
        # et le refus de la seconde ne gâche pas la transaction de l'appelant.
        with transaction.atomic():
            return LoginFailureAlert.objects.create(opened_at=now, window_start=since)
    except IntegrityError:
        return None


def summary(alert, now=None):
    """Nombres affichés pour une alerte : échecs, comptes visés, adresses IP, essais sur des adresses inconnues.

    Comptés depuis le début de la fenêtre de l'alerte jusqu'à maintenant (une attaque qui continue se voit)."""
    now = now or timeutils.now()
    events = failures().filter(at__gt=alert.window_start, at__lte=now)
    return {
        "failures": events.count(),
        "accounts": events.exclude(user__isnull=True).values("user").distinct().count(),
        "addresses": events.exclude(ip__isnull=True).values("ip").distinct().count(),
        "unknown": events.filter(user__isnull=True, user_name="").count(),
    }


def mark_seen(alert, now=None):
    """Marque l'alerte comme vue. Renvoie False si un autre administrateur l'avait déjà fait."""
    now = now or timeutils.now()
    return bool(LoginFailureAlert.objects.filter(pk=alert.pk, seen_at__isnull=True).update(seen_at=now))


def failures_since_last_login(user, last_login):
    """Échecs sur le compte `user` depuis sa dernière connexion (`last_login`, None : depuis toujours).

    Sans les codes refusés sur la page « Codes de secours » (`context` « recovery_codes ») : l'agent était déjà
    connecté, c'est lui qui a mal saisi son code."""
    events = failures().filter(user=user).exclude(detail__contains={"context": "recovery_codes"})
    if last_login is not None:
        events = events.filter(at__gt=last_login)
    return events.count()
