"""Alertes de sécurité par e-mail (audit EXP-04).

Certains événements du journal de sécurité (core.security.log_event) sont « à signaler » : un e-mail est mis en file
pour les administrateurs actifs et pour les adresses de sécurité réglables (RESCO_SECURITY_ALERT_EMAILS, vide par
défaut : administrateurs seulement). Il part avec les autres e-mails (resco-scheduler) ; si celui-ci est en panne,
c'est l'alerte d'exploitation (manage.py unit_failure_alert, unité resco-alerte@.service) qui prévient l'exploitant.

Événements signalés (`alert_reason`) :
- rafale d'échecs de connexion : au moins BURST_FAILURES « login_failed » sur au moins BURST_ACCOUNTS comptes
  (adresses saisies) en BURST_MINUTES minutes ; une seule alerte par tranche de BURST_MINUTES minutes. C'est
  l'essai d'un même mot de passe sur beaucoup de comptes depuis plusieurs adresses (« pulvérisation »), que les
  limites par compte et par adresse IP ne freinent pas ;
- « account_locked » d'un compte administrateur ;
- « mfa_reset » (double authentification réinitialisée) ;
- « invitation_sent » ou « admin_user_reactivated » d'un compte qui a le rôle administrateur ou les droits du DPO
  (« Données personnelles » en Modification) ; « admin_rights_changed » qui DONNE ce rôle ou ces droits (le compte ne
  les avait pas avant) ; « admin_profile_changed » d'un profil qui les donne, porté par au moins un compte ;
- « preview_started » (« Voir comme »), « export_all » (export complet), « admin_created » (commande createadmin) ;
- « admin_settings_updated » qui désactive la confirmation des réservations par e-mail (require_email_confirmation).

Règles :
- l'e-mail ne contient AUCUNE donnée de famille : le motif, l'heure, le compte d'agent concerné et l'auteur s'il y en
  a un, des nombres pour une rafale (jamais les adresses saisies), et le lien du journal de sécurité ;
- plafond : RESCO_SECURITY_ALERT_MAX_PER_HOUR alertes par heure (20 par défaut), compté À PART pour ce qu'une
  personne non connectée peut provoquer (rafale, blocage de compte : EXTERNAL_KINDS) et pour le reste (actions
  d'agents connectés) : épuiser le premier ne fait jamais taire une alerte de droits, d'export, etc. Au-delà, l'alerte
  n'est plus envoyée mais reste comptée (/sante : security_alerts_15min) et écrite au journal du système (ligne
  « security_alert … envoi=plafond ») ; un même compte bloqué n'est signalé qu'une fois par heure ;
- une alerte ne fait JAMAIS échouer log_event : tout est fait dans un point de sauvegarde de la transaction, et une
  erreur est seulement écrite au journal du système. Ce module n'appelle jamais log_event (pas de récursion).
"""

import contextvars
import datetime as dt
import logging

from django.conf import settings
from django.db import transaction
from django.db.models import CharField, Count, Q
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast, Coalesce
from django.utils import timezone

logger = logging.getLogger("resco.security")

# Type d'e-mail (gabarits core/templates/emails/staff_security_alert.*).
MAIL_KIND = "staff_security_alert"  # = core.services.mail.SECURITY_ALERT_KIND

# Rafale d'échecs de connexion (exemple de l'audit : 10 échecs sur au moins 3 comptes en 10 minutes).
BURST_FAILURES = 10
BURST_ACCOUNTS = 3
BURST_MINUTES = 10

# Compteurs (table des limites de débit, purgée avec elles) : jamais ceux d'un aperçu « Voir comme ».
MINUTE_KEY = "alerte-securite:minute"  # alertes de chaque minute, additionnées par /sante sur 15 minutes
HOUR_KEY = "alerte-securite:heure"  # plafond d'envois par heure (suivi de « :externe » ou « :interne »)
BURST_KEY = "alerte-securite:rafale"  # une alerte de rafale par tranche de BURST_MINUTES minutes
LOCKED_KEY = "alerte-securite:blocage:{}"  # un blocage du même compte administrateur signalé une fois par heure

# Événements qu'une personne NON connectée peut provoquer : plafond horaire à part (voir plus haut).
EXTERNAL_KINDS = frozenset({"login_failed", "account_locked"})
# Seuls événements examinés (les autres ne coûtent rien de plus, pas même un point de sauvegarde).
WATCHED_KINDS = frozenset(
    {
        "login_failed",
        "account_locked",
        "mfa_reset",
        "invitation_sent",
        "admin_rights_changed",
        "admin_user_reactivated",
        "admin_profile_changed",
        "preview_started",
        "export_all",
        "admin_created",
        "admin_settings_updated",
    }
)
# Échecs qui ne disent rien d'un mot de passe essayé (panne ou réglage de l'annuaire) : hors de la rafale. Les échecs
# de la connexion Microsoft (source « oidc ») non plus : aucun mot de passe n'y est essayé.
INFRASTRUCTURE_REASONS = ("ldap_unavailable", "ldap_misconfigured", "ldap_service_rejected", "ldap_config_error")

# Événements toujours signalés, avec leur motif.
ALWAYS = {
    "mfa_reset": "Double authentification d'un compte réinitialisée",
    "preview_started": "Début d'un aperçu « Voir comme » par un administrateur",
    "export_all": "Export complet des données téléchargé",
    "admin_created": "Administrateur créé par la commande du serveur (createadmin)",
}
ADMIN_LOCKED = "Compte d'administrateur bloqué après trop d'essais"
INVITATION_PRIVILEGED = "Invitation envoyée à un compte qui a le rôle administrateur ou les droits du DPO"
REACTIVATED_PRIVILEGED = "Compte réactivé qui a le rôle administrateur ou les droits du DPO"
RIGHTS_PRIVILEGED = "Rôle administrateur ou droits du DPO donnés à un compte"
PROFILE_PRIVILEGED = "Profil modifié qui donne le rôle administrateur ou les droits du DPO à des comptes"
CONFIRMATION_DISABLED = "Confirmation des réservations par e-mail désactivée"
BURST = "Rafale d'échecs de connexion sur plusieurs comptes"

# Champs d'un changement de droits qui peuvent donner le rôle administrateur ou les droits du DPO.
PRIVILEGE_FIELDS = frozenset({"role", "profile"})

# Garde : une alerte en cours n'en déclenche jamais une autre (aucun appel attendu, sécurité en plus).
_RUNNING = contextvars.ContextVar("resco_security_alert_running", default=False)


def consider(event):
    """Signale `event` (SecurityEvent tout juste enregistré) s'il est « à signaler ». Ne lève jamais d'exception."""
    if _RUNNING.get() or event.kind not in WATCHED_KINDS:
        return
    token = _RUNNING.set(True)
    try:
        # Point de sauvegarde : une erreur ici annule l'alerte seulement, jamais l'événement ni l'action en cours.
        with transaction.atomic():
            reason = alert_reason(event)
            if reason is not None:
                _raise_alert(event, reason)
    except Exception:  # noqa: BLE001 — l'alerte ne doit jamais faire échouer l'action journalisée
        logger.exception("security_alert_error %s event=%s", event.kind, getattr(event, "pk", None))
        _count_anyway()
    finally:
        _RUNNING.reset(token)


def alert_reason(event, now=None):
    """Motif de l'alerte pour cet événement (texte), ou None s'il n'est pas à signaler."""
    kind, user, detail = event.kind, event.user, event.detail if isinstance(event.detail, dict) else {}
    if kind in ALWAYS:
        return ALWAYS[kind]
    if kind == "account_locked":
        if user is None or not _is_admin(user):
            return None
        from core import security

        # Un attaquant peut rebloquer le même compte toutes les quelques minutes : une alerte par heure suffit.
        return ADMIN_LOCKED if security.hit_raw(LOCKED_KEY.format(user.pk), 3600) == 1 else None
    if kind == "invitation_sent":
        return INVITATION_PRIVILEGED if user is not None and _is_admin_or_dpo(user) else None
    if kind == "admin_user_reactivated":
        return REACTIVATED_PRIVILEGED if user is not None and _is_admin_or_dpo(user) else None
    if kind == "admin_rights_changed":
        changes = detail.get("changes")
        if not isinstance(changes, dict) or not PRIVILEGE_FIELDS.intersection(changes) or user is None:
            return None
        return RIGHTS_PRIVILEGED if _is_admin_or_dpo(user) and not _was_admin_or_dpo(user, changes) else None
    if kind == "admin_profile_changed":
        return PROFILE_PRIVILEGED if _profile_grants_privilege(detail) else None
    if kind == "admin_settings_updated":
        changes = detail.get("changes")
        change = changes.get("require_email_confirmation") if isinstance(changes, dict) else None
        disabled = isinstance(change, dict) and change.get("old") is True and change.get("new") is False
        return CONFIRMATION_DISABLED if disabled else None
    if kind == "login_failed":
        return _burst_reason(now or timezone.now(), detail)
    return None


def _is_admin(user):
    from core.models import StaffUser

    return user.role == StaffUser.Role.ADMIN


def _is_admin_or_dpo(user):
    """Rôle administrateur, ou droits du DPO : « Données personnelles » en Modification (profil DPO ou autre)."""
    from core.models import Profile
    from core.permissions import profile_of

    return _is_admin(user) or profile_of(user).privacy_admin == Profile.Level.WRITE


def _profile_is_privileged(profile):
    from core.models import Profile

    return profile is not None and (profile.is_admin or profile.privacy_admin == Profile.Level.WRITE)


def _was_admin_or_dpo(user, changes):
    """Le compte avait-il le rôle administrateur ou les droits du DPO AVANT ce changement (valeurs « old » du journal :
    libellé du rôle, nom du profil) ? Valeur absente du changement : la valeur actuelle."""
    from core.models import Profile, StaffUser
    from core.permissions import profile_of

    role = changes["role"].get("old") if isinstance(changes.get("role"), dict) else user.get_role_display()
    if role == StaffUser.Role.ADMIN.label:
        return True
    if isinstance(changes.get("profile"), dict):
        return _profile_is_privileged(Profile.objects.filter(name=changes["profile"].get("old")).first())
    if isinstance(changes.get("role"), dict):
        return False  # rôle changé, profil inchangé (ligne d'avant les profils) : seul l'ancien rôle compte
    return profile_of(user).privacy_admin == Profile.Level.WRITE


def _profile_grants_privilege(detail):
    """Profil modifié qui donne le rôle administrateur ou les droits du DPO, porté par au moins un compte, et dont un
    droit (pas seulement le nom ou la description) a changé."""
    from core.models import Profile

    changes = detail.get("changes")
    if not isinstance(changes, dict) or not set(changes) - {"name", "description"}:
        return False
    accounts = detail.get("accounts")
    if not isinstance(accounts, int) or accounts < 1:
        return False
    return _profile_is_privileged(Profile.objects.filter(name=detail.get("profile")).first())


def _infrastructure_failures():
    condition = Q(detail__contains={"source": "oidc"})
    for reason in INFRASTRUCTURE_REASONS:
        condition |= Q(detail__contains={"reason": reason})
    return condition


def _burst_reason(now, detail=None):
    """Rafale d'échecs : motif avec les nombres, la première fois dans la tranche de BURST_MINUTES minutes."""
    detail = detail or {}
    if detail.get("reason") in INFRASTRUCTURE_REASONS or detail.get("source") == "oidc":
        return None  # cet échec-là ne dit rien d'un mot de passe essayé
    from core import security
    from core.models import SecurityEvent

    window = BURST_MINUTES * 60
    if security.count_raw(BURST_KEY, window):
        return None  # déjà signalée dans cette tranche : la relecture du journal suffit
    stats = (
        SecurityEvent.objects.filter(kind="login_failed", at__gte=now - dt.timedelta(minutes=BURST_MINUTES))
        # « contains » et non « detail__reason__in » : une ligne SANS cette clé ne doit pas être écartée (NULL en SQL).
        .exclude(_infrastructure_failures())
        # Compte visé : le compte d'agent s'il existe, sinon l'empreinte de l'adresse saisie (adresse inconnue).
        .annotate(target=Coalesce(Cast("user_id", CharField()), KeyTextTransform("email_fp", "detail")))
        .aggregate(failures=Count("pk"), accounts=Count("target", distinct=True), addresses=Count("ip", distinct=True))
    )
    if stats["failures"] < BURST_FAILURES or stats["accounts"] < BURST_ACCOUNTS:
        return None
    if security.hit_raw(BURST_KEY, window) > 1:
        return None  # une requête simultanée l'a déjà signalée
    return (
        f"{BURST} : {stats['failures']} échecs sur {stats['accounts']} comptes, depuis {stats['addresses']} "
        f"adresse(s) IP, en {BURST_MINUTES} minutes"
    )


def max_per_hour():
    return max(0, int(getattr(settings, "RESCO_SECURITY_ALERT_MAX_PER_HOUR", 20)))


def recipients():
    """Adresses de sécurité réglables (RESCO_SECURITY_ALERT_EMAILS) puis administrateurs actifs, sans doublon."""
    from core.models import StaffUser

    admins = StaffUser.objects.filter(is_active=True, role=StaffUser.Role.ADMIN).order_by("pk")
    addresses, seen = [], set()
    for address in [*settings.RESCO_SECURITY_ALERT_EMAILS, *admins.values_list("email", flat=True)]:
        if address and address.lower() not in seen:
            seen.add(address.lower())
            addresses.append(address)
    return addresses


def _raise_alert(event, reason):
    from core import security
    from core.models import SiteSettings, StaffUser
    from core.services import mail

    security.hit_raw(MINUTE_KEY, 60)
    external = event.kind in EXTERNAL_KINDS
    rank = security.hit_raw(f"{HOUR_KEY}:{'externe' if external else 'interne'}", 3600)
    cap = max_per_hour()
    if rank > cap:
        logger.warning("security_alert %s event=%s envoi=plafond (%s par heure)", event.kind, event.pk, cap)
        return
    detail = event.detail if isinstance(event.detail, dict) else {}
    account = author = None
    if event.kind != "login_failed":  # rafale : des nombres seulement, jamais le compte du dernier échec
        account = event.user
        if isinstance(detail.get("by"), int) and detail["by"] != getattr(event.user, "pk", None):
            author = StaffUser.objects.filter(pk=detail["by"]).first()
    context = {
        "site": SiteSettings.load(),
        "site_url": settings.RESCO_SITE_URL,
        "reason": reason,
        "at": event.at,
        "account": account,
        "author": author,
        "last_before_cap": rank == cap,
        "cap": cap,
        "cap_scope": "provoquées sans connexion (rafales, blocages de comptes)" if external else "d'actions d'agents",
    }
    addresses = recipients()
    for index, address in enumerate(addresses):
        mail.enqueue(MAIL_KIND, address, context, f"{MAIL_KIND}:{event.pk}:{index}")
    logger.warning("security_alert %s event=%s envoi=file destinataires=%s", event.kind, event.pk, len(addresses))


def _count_anyway():
    """Alerte en panne : comptée quand même dans /sante (le point de sauvegarde a annulé son compteur)."""
    from core import security

    try:
        with transaction.atomic():
            security.hit_raw(MINUTE_KEY, 60)
    except Exception:  # noqa: BLE001 — base indisponible : la ligne security_alert_error reste
        logger.warning("security_alert_error compteur de /sante non mis à jour")


def recent_count(minutes=15, now=None):
    """Alertes de sécurité des `minutes` dernières minutes (plafonnées ou non), pour /sante."""
    from core.models import RateLimitBucket

    now = now or timezone.now()
    epoch = int(now.timestamp())
    current = dt.datetime.fromtimestamp(epoch - epoch % 60, tz=dt.timezone.utc)
    rows = RateLimitBucket.objects.filter(key=MINUTE_KEY, window_start__gt=current - dt.timedelta(minutes=minutes))
    return sum(rows.values_list("count", flat=True))

