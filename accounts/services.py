"""Opérations sur les comptes, utilisées par l'espace d'administration.

Contrat d'interface (ne pas changer les signatures sans prévenir les autres modules) :
- send_invitation(user, request=None)     : compte local : lien de création du mot de passe ;
                                            compte annuaire : e-mail d'activation (section 11.2)
- send_password_reset(user, request=None) : envoie le lien de réinitialisation (comptes locaux seulement)
- notify_password_changed(user, request=None) : e-mail d'information « votre mot de passe a été modifié »
- reset_mfa(user, by=None, request=None)  : supprime la double authentification et les codes de secours ;
                                            envoie le lien d'activation du nouveau téléphone
- send_mfa_activation(user, request=None, origin="agent") : compte local : lien pour enregistrer un téléphone
                                            (mot de passe exigé) ; origin adapte le texte (qui a demandé le lien)
- unlock(user, by=None, request=None)     : lève un verrouillage après échecs de connexion
- end_sessions(user, keep_session_key=None) : ferme les sessions ouvertes de l'agent
- delete_account(account, by, request=None) : supprime définitivement un compte désactivé ; son nom reste dans les
                                            journaux (keep_names_of_deleted_account)

Connexion par l'annuaire de la collectivité (docs/cadrage/05-connexion-annuaire.md, sections 8.4, 9.5,
10.2 et 11.2) :
- directory_enabled()               : la fonction est-elle activée (RESCO_LDAP_URI renseignée) ?
- lookup_directory_entry(address)   : recherche de l'entrée d'un agent au rattachement (DirectoryResult)
- switch_auth_source(account, new_source, external_id="", reset_mfa=False, by=None, request=None) :
                                      bascule local ↔ annuaire, ou nouveau rattachement d'un compte annuaire
- short_external_id(external_id)    : début de l'identifiant d'entrée, seule forme affichée ou journalisée
L'administration ne parle jamais à accounts.directory directement : elle passe par ce fichier.

Connexion par le fournisseur d'identité (OIDC, Microsoft Entra ID ; docs/cadrage/06-connexion-oidc.md) :
- oidc_enabled()                    : la fonction est-elle activée (RESCO_OIDC_ISSUER renseignée) ?
- oidc_external_id(saisie)          : identifiant épinglé à partir de l'« ID d'objet » saisi (ou "" si invalide)
- switch_auth_source(…, new_source="oidc", external_id=…) : un NOUVEL identifiant réinitialise toujours la double
                                      authentification ; l'agent active son compte par le lien reçu par e-mail.
"""

import datetime as dt
import secrets
import uuid

from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import transaction
from django.db.models import Value
from django.db.models.functions import Concat, Substr
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from accounts import directory, oidc, recovery
from accounts.authentication import LDAP_LEASE_SECONDS, SESSION_USER
from accounts.tokens import (
    cancel_token_generator,
    invitation_token_generator,
    phone_token_generator,
    reset_token_generator,
)
from core import security, timeutils
from core.models import (
    DELETED_ACCOUNT_TEXT,
    AgendaDisplay,
    BlockedEmail,
    BookingEvent,
    BulkCancellation,
    DataAccessLog,
    OutboundEmail,
    PersonalSlot,
    SecurityEvent,
    SiteSettings,
    StaffUser,
    Teacher,
)
from core.services import mail

# Messages des refus (ValueError) : ils peuvent être affichés tels quels à l'administrateur.
# Choix du propriétaire (version 1.1.0) : un administrateur peut se connecter par l'annuaire ou par Microsoft. Le
# compte de secours reste garanti autrement : il reste toujours au moins UN administrateur local actif
# (last_local_admin, vérifié ici à la bascule et par administration.forms_admin.check_admin_guard). Le message du refus
# ne cite que les connexions activées sur ce serveur : last_local_admin_message().
DIRECTORY_DISABLED = "La connexion par l'annuaire de la collectivité n'est pas activée sur ce serveur."
OIDC_DISABLED = "La connexion par le compte Microsoft de la collectivité n'est pas activée sur ce serveur."
OIDC_ID_ALREADY_LINKED = "Ce compte Microsoft est déjà relié à un autre compte de l'application."
BAD_OIDC_ID = "Identifiant du compte Microsoft absent ou mal formé."
ENTRY_ALREADY_LINKED = "Cette entrée de l'annuaire est déjà reliée à un autre compte."
BAD_EXTERNAL_ID = "Identifiant d'entrée de l'annuaire absent ou mal formé."
ALREADY_LOCAL = "Ce compte est déjà un compte local."
UNKNOWN_SOURCE = "Mode de connexion inconnu."
NO_LOCAL_PASSWORD = (
    "Le mot de passe d'un compte de l'annuaire est géré par l'annuaire de la collectivité : "
    "aucun lien de réinitialisation n'est envoyé."
)

# Champs TOTP effacés par une réinitialisation de la double authentification.
MFA_FIELDS = ["totp_secret", "totp_confirmed_at", "totp_last_step"]


def rescue_reason():
    """Ce qui peut ne plus répondre, selon les connexions activées : « l'annuaire », « Microsoft » ou les deux."""
    if oidc_enabled():
        return "l'annuaire ou Microsoft" if directory_enabled() else "Microsoft"
    return "l'annuaire"


def last_local_admin_message():
    """Refus affichable : retirer le dernier administrateur local actif (le compte de secours)."""
    return (
        f"Ce compte est le dernier administrateur local actif\u00a0: c'est le compte de secours si {rescue_reason()} "
        "ne répond plus. Créez ou activez d'abord un autre administrateur en compte local."
    )


def last_local_admin(account, lock=False):
    """Vrai si `account` est le seul administrateur local actif (le compte de secours si l'annuaire ou Microsoft ne
    répond plus). `lock=True`, dans une transaction : les lignes des administrateurs actifs sont verrouillées, pour
    que deux changements simultanés ne retirent pas chacun « l'autre » compte de secours."""
    admins = StaffUser.objects.filter(role=StaffUser.Role.ADMIN, is_active=True)
    if lock:
        admins = admins.select_for_update()
    rows = list(admins.values_list("pk", "auth_source"))
    local = StaffUser.AuthSource.LOCAL
    if (account.pk, local) not in rows:
        return False  # pas un administrateur local actif : rien à protéger
    return not any(source == local for pk, source in rows if pk != account.pk)


# Générateur de jetons de chaque sorte de lien (accounts/tokens.py) : sa durée de validité et son sel.
LINK_GENERATORS = {
    "invitation": invitation_token_generator,  # 3 jours
    "ldap_activation": invitation_token_generator,  # 3 jours (invitation d'un compte de l'annuaire)
    "oidc_activation": invitation_token_generator,  # 3 jours (invitation d'un compte Microsoft)
    "password_reset_confirm": reset_token_generator,  # 1 heure
    "mfa_activation": phone_token_generator,  # 24 heures
}


def _link(route, user):
    """Lien signé envoyé par e-mail. `route` : invitation, password_reset_confirm, mfa_activation, ldap_activation
    ou oidc_activation.

    Le jeton (accounts/tokens.py : 3 jours pour une invitation, 1 heure pour la réinitialisation, 24 heures pour
    l'activation du téléphone) dépend du mot de passe, de la dernière connexion, de l'adresse e-mail et de la date
    d'annulation des liens par l'agent : il meurt dès que l'un d'eux change.
    """
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = LINK_GENERATORS[route].make_token(user)
    return settings.RESCO_SITE_URL + reverse(f"accounts:{route}", kwargs={"uidb64": uid, "token": token})


def _send(kind, user, link, **extra):
    context = {"site": SiteSettings.load(), "site_url": settings.RESCO_SITE_URL, "user": user, "link": link, **extra}
    # Chaque demande d'envoi est distincte (un nouveau lien remplace l'ancien) : la clé de
    # dédoublonnage de la file d'e-mails contient donc une part aléatoire.
    return mail.enqueue(kind, user.email, context, f"{kind}:{user.pk}:{secrets.token_hex(6)}")


def send_invitation(user, request=None):
    """Invitation d'un compte local, ou e-mail d'activation (« staff_ldap_welcome ») d'un compte annuaire.

    Compte annuaire : AUCUN jeton de mot de passe. Si la double authentification n'est pas encore activée,
    l'e-mail contient le lien d'activation (mot de passe de session puis code QR, section 4.3) ; sinon il
    n'a pas de lien et indique la page de connexion commune, où l'agent se connecte tout de suite.
    Lève ValueError pour un compte annuaire si la fonction est désactivée (le lien mènerait à une page absente).
    Un nouvel envoi REMPLACE les liens envoyés avant (revoke_links) : une invitation renvoyée parce que la première
    s'est perdue (boîte partagée, message transféré) ne laisse pas l'ancien lien valable plus longtemps.
    """
    if user.is_local or activation_possible(user):
        revoke_links(user)
    watch_email_change(user, "invitation", request)
    if user.is_local:
        _send("staff_invitation", user, _link("invitation", user))
        security.log_event("invitation_sent", request, user=user)
        return
    if user.auth_source == StaffUser.AuthSource.OIDC:
        # Compte Microsoft : même principe (lien d'activation tant que la double authentification n'est pas activée).
        if not oidc_enabled():
            raise ValueError(OIDC_DISABLED)
        link = "" if user.has_mfa else _link("oidc_activation", user)
        _send("staff_oidc_welcome", user, link)
        security.log_event("invitation_sent", request, user=user, source=user.auth_source)
        return
    if not directory_enabled():
        raise ValueError(DIRECTORY_DISABLED)
    link = "" if user.has_mfa else _link("ldap_activation", user)
    _send("staff_ldap_welcome", user, link)
    security.log_event("invitation_sent", request, user=user, source=user.auth_source)


def send_password_reset(user, request=None):
    """Lien pour choisir un nouveau mot de passe. Lève ValueError pour un compte qui n'est pas local :
    il n'a pas de mot de passe local (défense en profondeur : aucun appelant ne peut annoncer un lien
    envoyé pour rien)."""
    if not user.is_local:
        raise ValueError(NO_LOCAL_PASSWORD)
    watch_email_change(user, "password_link", request)
    link = _link("password_reset_confirm", user)
    # Second lien : « je ne suis pas à l'origine de cette demande » annule le lien sans attendre une heure. Il a son
    # propre jeton (accounts/tokens.py) : retirer « annuler/ » ne donne pas le lien qui permet de choisir un mot de
    # passe, si l'agent le recopie dans un message pour signaler la demande.
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    cancel_token = cancel_token_generator.make_token(user)
    cancel_link = settings.RESCO_SITE_URL + reverse(
        "accounts:password_reset_cancel", kwargs={"uidb64": uid, "token": cancel_token}
    )
    # Textes de l'e-mail : compte qui n'a encore jamais choisi de mot de passe (invitation expirée), compte dont la
    # double authentification reste à activer.
    _send(
        "staff_password_reset",
        user,
        link,
        cancel_link=cancel_link,
        first_password=not user.has_usable_password(),
        needs_mfa=not user.has_mfa,
    )
    security.log_event("password_reset_sent", request, user=user)


# Origine d'un e-mail « Enregistrez votre téléphone » : le texte dit qui l'a demandé, pour que l'agent sache s'il
# l'attendait. Seule la demande faite par l'agent lui-même (bouton « M'envoyer le lien d'activation », après son mot
# de passe) dit que quelqu'un connaît peut-être le mot de passe : les autres partent d'un administrateur ou du serveur.
MFA_ACTIVATION_ORIGINS = ("agent", "administrateur", "reinitialisation", "serveur")


def send_mfa_activation(user, request=None, origin="agent"):
    """Compte local sans double authentification : lien pour enregistrer un téléphone (accounts.views.mfa_activation).

    Le lien prouve la boîte e-mail ; la page demande en plus le mot de passe (sauf si ce navigateur vient de le
    vérifier). Le mot de passe seul ne suffit plus pour enregistrer un téléphone
    (accounts.authentication.may_enroll_phone) : sinon, après une réinitialisation de la double authentification,
    quelqu'un qui connaît le mot de passe enregistrerait le sien avant l'agent.
    `origin` (MFA_ACTIVATION_ORIGINS) adapte le texte : « agent » (bouton de la page « Enregistrer votre téléphone »),
    « administrateur » (bouton « Envoyer le lien d'activation » de la fiche du compte), « reinitialisation »
    (double authentification réinitialisée par un administrateur), « serveur » (commande resetmfa).
    Lève ValueError pour un compte qui n'est pas local (son activation passe par send_invitation)."""
    if not user.is_local:
        raise ValueError(NO_LOCAL_PASSWORD)
    if origin not in MFA_ACTIVATION_ORIGINS:
        raise ValueError(f"Origine inconnue : {origin}")
    revoke_links(user)  # un nouveau lien remplace l'ancien
    watch_email_change(user, "phone_activation", request)
    _send("staff_mfa_activation", user, _link("mfa_activation", user), origin=origin)
    security.log_event("mfa_activation_sent", request, user=user)


def notify_password_changed(user, request=None):
    """E-mail d'information « votre mot de passe a été modifié » (réinitialisation par lien, changement par l'agent).

    Sans lien secret : si l'agent n'est pas à l'origine du changement, il le découvre aussitôt et prévient
    l'administrateur, au lieu de l'apprendre à sa connexion suivante."""
    context = {
        "site": SiteSettings.load(),
        "site_url": settings.RESCO_SITE_URL,
        "user": user,
        "changed_at": timeutils.now(),
    }
    key = f"staff_password_changed:{user.pk}:{secrets.token_hex(6)}"
    mail.enqueue("staff_password_changed", user.email, context, key)


# ---------------------------------------------------------------------------
# Adresse e-mail d'un compte changée par un tiers (constat d'audit DRO-02)
# ---------------------------------------------------------------------------
# Un gestionnaire pouvait changer l'adresse d'un collègue pour une boîte qu'il contrôle, puis faire partir vers elle un
# lien de mot de passe ou réinitialiser la double authentification, sans que l'ancienne adresse soit prévenue.
EMAIL_CHANGE_EVENT = "admin_user_updated"
EMAIL_CHANGE_ALERT_EVENT = "email_change_then_reset"
EMAIL_CHANGE_ALERT_KIND = "staff_admin_email_change_alert"
# Une seule alerte par compte et par heure (une réinitialisation envoie aussi un lien : une alerte, pas deux).
EMAIL_CHANGE_ALERT_WINDOW_SECONDS = 3600
LINK_ACTIONS = {
    "password_link": "envoi d'un lien pour choisir un nouveau mot de passe",
    "phone_activation": "envoi d'un lien d'activation du téléphone",
    "invitation": "envoi d'une invitation ou d'un e-mail d'activation",
    "mfa_reset": "réinitialisation de la double authentification",
}
LINKS_BLOCKED_MESSAGE = (
    "L'adresse e-mail de ce compte a été changée il y a moins de {hours} heures par une autre personne que son "
    "titulaire : pour la sécurité du compte, seul un administrateur peut lui envoyer un lien ou réinitialiser sa "
    "double authentification pendant ce délai."
)


def mask_email(address):
    """« camille.durand@exemple.fr » → « c***@exemple.fr » (même forme que l'avis aux familles)."""
    local, _, domain = (address or "").rpartition("@")
    return f"{local[:1]}***@{domain}"


def notify_email_changed(user, old_email, by=None, request=None):
    """Avis à l'ANCIENNE adresse d'un compte d'agent : date, auteur, nouvelle adresse masquée, sans aucun lien.

    Si le titulaire n'est pas à l'origine du changement, il l'apprend aussitôt et prévient un administrateur. Rien
    n'est envoyé pour une simple différence de majuscules."""
    if not old_email or old_email.strip().lower() == (user.email or "").strip().lower():
        return None
    context = {
        "site": SiteSettings.load(),
        "site_url": settings.RESCO_SITE_URL,
        "user": user,
        "changed_at": timeutils.now(),
        "changed_by": by.full_name if by is not None and by.pk != user.pk else "",
        "new_email_masked": mask_email(user.email),
    }
    key = f"staff_email_changed:{user.pk}:{secrets.token_hex(6)}"
    return mail.enqueue("staff_email_changed", old_email, context, key)


def third_party_email_change(user, hours):
    """Dernier changement d'adresse de ce compte fait par une autre personne que son titulaire depuis `hours` heures
    (événement du journal), ou None."""
    if hours <= 0 or user is None or not user.pk:
        return None
    since = timezone.now() - dt.timedelta(hours=hours)
    return (
        SecurityEvent.objects.filter(
            user=user, kind=EMAIL_CHANGE_EVENT, at__gte=since, detail__changes__has_key="email"
        )
        .exclude(detail__by=user.pk)
        .order_by("-at")
        .first()
    )


def links_blocked(user, acting_user=None):
    """Vrai si l'envoi d'un lien à ce compte est refusé : réglage RESCO_LINKS_BLOCK_AFTER_EMAIL_CHANGE_HOURS non nul,
    adresse changée par un tiers dans ce délai, et `acting_user` qui n'est pas administrateur (None : demande faite
    sans connexion, « Mot de passe oublié »)."""
    hours = settings.RESCO_LINKS_BLOCK_AFTER_EMAIL_CHANGE_HOURS
    if hours <= 0:
        return False
    if acting_user is not None and getattr(acting_user, "role", None) == StaffUser.Role.ADMIN:
        return False
    return third_party_email_change(user, hours) is not None


def watch_email_change(user, action, request=None):
    """À chaque lien envoyé à un compte, ou réinitialisation de sa double authentification : si son adresse a été
    changée par un tiers depuis moins de RESCO_EMAIL_CHANGE_ALERT_HOURS heures, alerte au journal et aux
    administrateurs actifs (sauf le titulaire et la personne qui agit). Renvoie True si une alerte est partie."""
    change = third_party_email_change(user, settings.RESCO_EMAIL_CHANGE_ALERT_HOURS)
    if change is None:
        return False
    if not security.allow(f"email-change-alert:{user.pk}", 1, EMAIL_CHANGE_ALERT_WINDOW_SECONDS):
        return False
    actor = getattr(request, "user", None) if request is not None else None
    actor_pk = actor.pk if actor is not None and getattr(actor, "is_authenticated", False) else None
    changed_by = StaffUser.objects.filter(pk=change.detail.get("by")).first()
    security.log_event(
        EMAIL_CHANGE_ALERT_EVENT,
        request,
        user=user,
        action=action,
        by=actor_pk,
        email_changed_by=change.detail.get("by"),
        email_changed_at=change.at.isoformat(timespec="minutes"),
    )
    context = {
        "site": SiteSettings.load(),
        "site_url": settings.RESCO_SITE_URL,
        "account": user,
        "action": LINK_ACTIONS.get(action, action),
        "acted_by": actor.full_name if actor_pk is not None else "",
        "changed_at": change.at,
        "changed_by": changed_by.full_name if changed_by is not None else "",
        "old_email_masked": mask_email((change.detail.get("changes", {}).get("email") or {}).get("old") or ""),
        "account_url": settings.RESCO_SITE_URL + reverse("administration:user_edit", kwargs={"pk": user.pk}),
    }
    admins = StaffUser.objects.filter(role=StaffUser.Role.ADMIN, is_active=True).exclude(pk__in=[user.pk, actor_pk])
    for admin in admins:
        key = f"{EMAIL_CHANGE_ALERT_KIND}:{user.pk}:{admin.pk}:{secrets.token_hex(6)}"
        mail.enqueue(EMAIL_CHANGE_ALERT_KIND, admin.email, context, key)
    return True


def notify_phone_changed(user, sessions_closed=0):
    """E-mail d'information « le téléphone de votre double authentification a été changé » (page « Changer de
    téléphone », accounts/views_security.py). Sans lien secret, comme pour un mot de passe modifié : si l'agent n'est
    pas à l'origine du changement, il le découvre aussitôt et prévient l'administrateur. `sessions_closed` : nombre
    d'autres sessions fermées par ce changement (constat d'audit AUT-08), dit dans l'e-mail."""
    context = {
        "site": SiteSettings.load(),
        "site_url": settings.RESCO_SITE_URL,
        "user": user,
        "changed_at": timeutils.now(),
        "sessions_closed": sessions_closed,
    }
    key = f"staff_mfa_phone_changed:{user.pk}:{secrets.token_hex(6)}"
    mail.enqueue("staff_mfa_phone_changed", user.email, context, key)


def revoke_links(user):
    """Rend inutilisables tous les liens déjà envoyés à l'agent (réinitialisation, invitation, activation).

    Le mot de passe, la double authentification et les sessions ouvertes ne changent pas."""
    user.links_revoked_at = timezone.now()
    StaffUser.objects.filter(pk=user.pk).update(links_revoked_at=user.links_revoked_at)


def end_sessions(user, keep_session_key=None):
    """Ferme toutes les sessions ouvertes de l'agent (téléphone perdu, compte compromis, départ, changement de
    mode de connexion), y compris l'étape intermédiaire « mot de passe accepté, code pas encore saisi »."""
    closed = 0
    for session in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        if session.session_key == keep_session_key:
            continue
        try:
            data = session.get_decoded()
        except Exception:  # noqa: BLE001 — une session illisible est simplement supprimée
            session.delete()
            continue
        # Agent connecté (_auth_user_id), ou étape intermédiaire ouverte pour lui (pre_mfa_user_id).
        if str(user.pk) in (str(data.get("_auth_user_id")), str(data.get(SESSION_USER))):
            session.delete()
            closed += 1
    return closed


def reset_mfa(user, by=None, request=None):
    """Supprime la double authentification et ferme les sessions (étape intermédiaire comprise).

    Un e-mail d'activation part aussitôt : la personne suit le lien, saisit son mot de passe (compte local) ou le mot
    de passe de sa session (annuaire, section 10.2), ou se connecte chez Microsoft, puis enregistre son nouveau
    téléphone. Compte local : le mot de passe seul ne suffit plus pour enregistrer un téléphone (constat d'audit :
    quelqu'un qui le connaissait prenait le compte avant l'agent). Renvoie True si cet e-mail a été mis en file
    (False pour un compte désactivé, ou si la connexion par l'annuaire ou par Microsoft est désactivée).
    """
    with transaction.atomic():
        watch_email_change(user, "mfa_reset", request)
        user.totp_secret = ""
        user.totp_confirmed_at = None
        user.totp_last_step = 0
        # Une autorisation d'activation par le seul mot de passe (commande du serveur) ne survit pas à une
        # réinitialisation faite depuis l'administration : le lien reçu par e-mail est exigé.
        user.password_enrollment_until = None
        user.save(update_fields=[*MFA_FIELDS, "password_enrollment_until"])
        # Les codes de secours vont avec la double authentification : de nouveaux seront générés à la réactivation.
        codes_deleted = recovery.delete_all(user)
        # Le téléphone est peut-être perdu ou volé : on déconnecte l'agent partout.
        closed = end_sessions(user)
        security.log_event(
            "mfa_reset",
            request,
            user=user,
            by=getattr(by, "pk", None),
            sessions_closed=closed,
            recovery_codes_deleted=codes_deleted,
        )
        if user.is_local:
            activation = user.is_active
            if activation and user.has_usable_password():
                send_mfa_activation(user, request, origin="reinitialisation" if by is not None else "serveur")
            elif activation:
                send_invitation(user, request)  # pas encore de mot de passe : l'invitation fait les deux
        else:
            activation = activation_possible(user)
            if activation:
                send_invitation(user, request)
    return activation


def _give_back_one_ldap_try(fresh):
    """Règle du déblocage (section 8.4) pour un compte de l'annuaire relu sous verrou (`fresh`, non enregistré).

    Un seul essai est rendu (ldap_failures = min(courant, N − 1)) : le compteur d'échecs de l'annuaire lui-même
    n'est pas remis à zéro, et N nouveaux essais pourraient y verrouiller le compte. La suspension est levée, mais
    PAS le bail d'un échange en cours (mot de passe en route vers l'annuaire, section 8.3) : sinon une seconde
    liaison pourrait partir pendant la première. Ce bail tombe seul à la fin de l'échange (LDAP_LEASE_SECONDS au
    plus). Une date déjà échue est toujours effacée.

    Limite connue, documentée (annuaire-ldap.md §6.1, annexe E2 de la conception) : pendant l'échange du N-ième mot
    de passe (de chaque mot de passe si N = 1), c'est la suspension complète qui est posée d'avance, et non un bail.
    Elle ne se distingue pas ici d'une vraie suspension : elle est levée, et une seconde liaison peut partir pendant
    la première. Cela fait N + 1 mots de passe, autant qu'un déblocage normal ; si le N-ième est refusé, la
    suspension revient (accounts.authentication, transaction 2).
    """
    max_failures, _minutes = directory.lock_policy()
    fresh.ldap_failures = min(fresh.ldap_failures, max_failures - 1)
    now = timeutils.now()  # même horloge que accounts.authentication
    until = fresh.ldap_locked_until
    lease_running = until is not None and now < until <= now + dt.timedelta(seconds=LDAP_LEASE_SECONDS)
    if not lease_running:
        fresh.ldap_locked_until = None


def unlock(user, by=None, request=None):
    """Lève le verrouillage dû aux codes faux. Compte annuaire : lève aussi la suspension de l'accès par
    l'annuaire, en ne rendant qu'UN essai (ldap_failures = min(courant, N − 1), section 8.4) : le compteur
    d'échecs de l'annuaire lui-même n'est pas remis à zéro, et N nouveaux essais pourraient y verrouiller
    le compte. Un bail en cours (échange avec l'annuaire en route) n'est pas levé."""
    fields = ["failed_logins", "locked_until"]
    with transaction.atomic():
        # Relu sous verrou de ligne : le compteur d'annuaire a pu bouger depuis l'affichage de la page.
        fresh = StaffUser.objects.select_for_update().get(pk=user.pk)
        fresh.failed_logins = 0
        fresh.locked_until = None
        if fresh.auth_source == StaffUser.AuthSource.LDAP:
            _give_back_one_ldap_try(fresh)
            fields += ["ldap_failures", "ldap_locked_until"]
        fresh.save(update_fields=fields)
    for name in fields:
        setattr(user, name, getattr(fresh, name))
    security.log_event("account_unlocked", request, user=user, by=getattr(by, "pk", None))


# ---------------------------------------------------------------------------
# Suppression définitive d'un compte désactivé
# ---------------------------------------------------------------------------

ACCOUNT_ALREADY_DELETED = "Ce compte a déjà été supprimé."
DELETE_OWN_ACCOUNT = "Vous ne pouvez pas supprimer votre propre compte."
DELETE_ACTIVE_ACCOUNT = (
    "Ce compte est actif : désactivez-le d'abord. Le bouton « Supprimer définitivement ce compte » "
    "apparaîtra ensuite sur sa fiche."
)
ACCOUNT_CHANGED = "Ce compte vient d'être modifié par quelqu'un d'autre. Relisez sa fiche, puis recommencez."

# Lignes qui citent un compte et gardent un lien vide après sa suppression (SET_NULL) : (modèle, champ du compte, champ
# où recopier le nom, champ où recopier l'adresse ou None). Le nom (et l'adresse, là où la page l'affiche) y est recopié
# au moment de la suppression : les journaux disent toujours qui a fait quoi, jusqu'à leur purge normale.
KEPT_NAMES = [
    (SecurityEvent, "user", "user_name", "user_email"),
    (DataAccessLog, "user", "user_name", "user_email"),
    (BulkCancellation, "created_by", "created_by_name", None),
    (BlockedEmail, "created_by", "created_by_name", None),
    (PersonalSlot, "created_by", "created_by_name", None),
]
# Liens vers un compte dont le nom est déjà gardé autrement, ou qui ne sont jamais affichés. Tout nouveau lien vers
# StaffUser va dans KEPT_NAMES ou ici (accounts/tests/test_suppression_compte.py le vérifie).
NAMES_KEPT_ELSEWHERE = {
    ("bookingevent", "actor"): "nom noté à chaque action (actor_label), suivi de « (compte supprimé) »",
    ("privacyrequest", "created_by"): "nom noté à l'enregistrement du reçu (created_by_name)",
    ("availabilityexception", "created_by"): "jamais affiché ; l'export complet ne donne que le numéro du compte",
}


def keep_names_of_deleted_account(account):
    """Recopie le nom et l'adresse du compte dans les lignes qui le citent, juste avant sa suppression.

    Aussi pour l'agent noté « by » dans le détail du journal de sécurité (administrateur qui a agi). Sans cela, le lien
    devenu vide ferait passer ses actions pour celles d'une famille ou du système."""
    name = (account.full_name or account.email)[:150]
    for model, link, name_field, email_field in KEPT_NAMES:
        values = {name_field: name}
        if email_field:
            values[email_field] = account.email
        model.objects.filter(**{link: account}).update(**values)
    SecurityEvent.objects.filter(detail__by=account.pk).update(by_name=name)
    # Historique des rendez-vous : le nom noté à chaque action (celui du moment, qui a pu changer depuis) est gardé, et
    # suivi de « (compte supprimé) » ; l'affichage et l'export le reprennent tel quel. Jamais purgé.
    events = BookingEvent.objects.filter(actor=account)
    suffix = f" ({DELETED_ACCOUNT_TEXT})"
    events.filter(actor_label="").update(actor_label=name[: 150 - len(suffix)] + suffix)
    events.exclude(actor_label="").exclude(actor_label__endswith=suffix).update(
        actor_label=Concat(Substr("actor_label", 1, 150 - len(suffix)), Value(suffix))
    )


def deletion_counts(account):
    """Ce que la suppression emporte avec le compte, en nombres (page de confirmation)."""
    reports = account.reports.all()
    return {
        "reports": reports.count(),
        "shared_reports": reports.filter(shared=True).count(),
        "recovery_codes": account.recovery_codes.count(),
        # Affichage de l'agenda choisi par l'agent (« Personnaliser mon agenda ») : supprimé avec le compte.
        # Avec ses couleurs de catégories et ses rappels (version 0.6.0), propres à lui aussi.
        "agenda_display": AgendaDisplay.objects.filter(user=account).exists()
        or account.agenda_category_colors.exists()
        or account.agenda_reminders.exists()
        or account.agenda_reminder_states.exists(),
        "pending_mails": OutboundEmail.objects.filter(
            kind__startswith="staff_", to_address__iexact=account.email, status__in=mail.UNSENT_STATUSES
        ).count(),
    }


def notification_address_to_remove(account, teacher):
    """Adresse de notification à retirer de la fiche du professeur quand son dernier compte Professeur disparaît, ou "".

    Tant que ce compte désactivé existe, le professeur est « parti » et ne reçoit plus aucun e-mail (noms des élèves
    compris : mail.teacher_has_left). Un professeur SANS compte Professeur, lui, est prévenu à son adresse : sans ce
    retrait, la suppression rouvrirait l'envoi à l'adresse d'un professeur parti."""
    if teacher is None or account.role != StaffUser.Role.PROFESSOR or not teacher.notification_email:
        return ""
    others = StaffUser.objects.filter(teacher=teacher, role=StaffUser.Role.PROFESSOR).exclude(pk=account.pk)
    return "" if others.exists() else teacher.notification_email


def delete_account(account, by, request=None):
    """Supprime définitivement un compte DÉSACTIVÉ (administration, « Supprimer définitivement ce compte »).

    Partent avec lui : mot de passe, double authentification et codes de secours, sessions (fermées d'abord, étape
    intermédiaire comprise) et donc appareils reconnus, rapports enregistrés, affichage personnalisé de l'agenda,
    droits et périmètre, e-mails de compte pas encore partis. Restent : les rendez-vous, le professeur associé,
    l'historique et les journaux, où son nom est recopié (keep_names_of_deleted_account). Son adresse e-mail et son
    identifiant d'annuaire ou Microsoft peuvent resservir pour un nouveau compte ; les liens déjà envoyés ne mènent
    plus à rien (ils désignent ce compte, dont le numéro n'est jamais réattribué).

    Jamais son propre compte, jamais un compte actif : un administrateur actif n'est donc jamais supprimé, et le site
    garde toujours au moins l'administrateur qui agit. Lève ValueError (message affichable) en cas de refus. Renvoie
    l'adresse de notification retirée de la fiche du professeur (notification_address_to_remove), ou "".
    """
    teacher_id = StaffUser.objects.filter(pk=account.pk).values_list("teacher_id", flat=True).first()
    with transaction.atomic():
        # Même ordre de verrous que la suppression d'un professeur (professeur, puis comptes) : pas d'interblocage.
        teacher = Teacher.objects.select_for_update().filter(pk=teacher_id).first() if teacher_id else None
        fresh = StaffUser.objects.select_for_update().filter(pk=account.pk).first()
        if fresh is None:
            raise ValueError(ACCOUNT_ALREADY_DELETED)
        if by is not None and fresh.pk == by.pk:
            raise ValueError(DELETE_OWN_ACCOUNT)
        if fresh.is_active:
            raise ValueError(DELETE_ACTIVE_ACCOUNT)
        if fresh.teacher_id != teacher_id:
            raise ValueError(ACCOUNT_CHANGED)
        counts = deletion_counts(fresh)
        removed_address = notification_address_to_remove(fresh, teacher)
        if removed_address:
            teacher.notification_email = ""
            teacher.save(update_fields=["notification_email"])
        closed = end_sessions(fresh)
        # Invitation, lien de mot de passe ou d'activation pas encore partis : ils ne partiront plus.
        mail.cancel_unsent(OutboundEmail.objects.filter(kind__startswith="staff_", to_address__iexact=fresh.email))
        detail = {"by": getattr(by, "pk", None), "role": fresh.get_role_display()}
        if teacher is not None:
            detail["teacher"] = teacher.display_name
        detail.update(saved_reports=counts["reports"], sessions_closed=closed)
        if removed_address:
            detail["notification_email_removed"] = True
        # Écrit AVANT la recopie des noms : la ligne « Compte supprimé » garde, elle aussi, le nom et l'adresse.
        security.log_event("admin_account_deleted", request, user=fresh, **detail)
        keep_names_of_deleted_account(fresh)
        fresh.delete()
    return removed_address


# ---------------------------------------------------------------------------
# Connexion par l'annuaire de la collectivité (LDAP / Active Directory)
# ---------------------------------------------------------------------------


def activation_possible(user):
    """Un e-mail d'activation peut-il partir pour ce compte non local (fonction de sa source activée) ?"""
    if user.auth_source == StaffUser.AuthSource.LDAP:
        return directory_enabled()
    if user.auth_source == StaffUser.AuthSource.OIDC:
        return oidc_enabled()
    return False


def oidc_enabled():
    """Vrai si la connexion par le fournisseur d'identité est activée (RESCO_OIDC_ISSUER renseignée)."""
    return oidc.is_enabled()


def oidc_external_id(text):
    """Identifiant épinglé à partir de l'« ID d'objet » Entra ID saisi par l'administrateur, ou "" s'il est invalide."""
    return oidc.external_id_from_input(text)


def directory_enabled():
    """Vrai si la connexion par l'annuaire est activée (RESCO_LDAP_URI renseignée). Sinon elle n'existe pas."""
    return directory.is_enabled()


def lookup_directory_entry(address):
    """Cherche l'entrée de l'annuaire d'un agent par son adresse (rattachement par l'administrateur).

    Renvoie un DirectoryResult (accounts.directory) : `found` (avec `external_id` et `display_name`, à
    afficher à l'administrateur mais à ne jamais enregistrer), `not_found`, `ambiguous`, ou un statut
    d'erreur (`unavailable`, `service_rejected`, `misconfigured`). Ne lève jamais.
    """
    return directory.lookup(address)


def short_external_id(external_id):
    """« objectGUID:f31915d1… » : les 8 premiers caractères de l'identifiant d'entrée, seule forme affichée
    dans la fiche du compte ou écrite dans le journal (jamais l'identifiant entier)."""
    attribute, _, text = (external_id or "").partition(":")
    return f"{attribute}:{text[:8]}…" if text else ""


def _is_pinned_id(value):
    """Vrai pour « objectGUID:<uuid> » ou « entryUUID:<uuid> » sous la forme écrite par accounts.directory
    (UUID canonique, en minuscules)."""
    if not isinstance(value, str):
        return False
    attribute, separator, text = value.partition(":")
    if not separator or attribute not in directory.ID_ATTRIBUTES:
        return False
    try:
        return str(uuid.UUID(text)) == text
    except ValueError:
        return False


def switch_auth_source(account, new_source, external_id="", reset_mfa=False, by=None, request=None):
    """Change le mode de connexion d'un compte (section 9.5). Réservé aux pages d'administration dédiées.

    - local → annuaire (`external_id` = identifiant trouvé par lookup_directory_entry) : mot de passe local
      rendu inutilisable (les liens d'invitation et de réinitialisation déjà envoyés meurent), double
      authentification conservée, e-mail « staff_ldap_welcome » (avec le lien d'activation seulement si la
      double authentification n'est pas activée) ;
    - annuaire → local : identifiant effacé, mot de passe inutilisable jusqu'à l'invitation, invitation envoyée ;
    - annuaire → annuaire (nouveau rattachement) : nouvel identifiant ; e-mail d'activation seulement si la
      double authentification est absente (réinitialisée par `reset_mfa=True`, ou jamais activée).
    - vers le compte Microsoft (`new_source="oidc"`, `external_id` = oidc_external_id(saisie)) : un identifiant
      NOUVEAU (bascule, ou autre identifiant) réinitialise toujours la double authentification, et l'e-mail
      « staff_oidc_welcome » contient le lien d'activation (conception OIDC, O8).
    Dans tous les cas : compteurs d'échecs remis à zéro (sauf re-liaison à la MÊME entrée : règle du déblocage,
    un seul essai d'annuaire rendu, section 8.4), sessions fermées (étape intermédiaire comprise),
    double authentification effacée si `reset_mfa`, journal (admin_auth_source_changed ou admin_ldap_relinked,
    avec le seul début des identifiants). Aucun e-mail pour un compte désactivé.

    Tout se fait dans une transaction, compte verrouillé, avec des update_fields explicites : les autres
    champs du compte (nom, rôle, e-mail…) ne sont jamais réécrits. `account` est mis à jour en mémoire.
    Lève ValueError (message affichable) : dernier administrateur local actif vers l'annuaire ou Microsoft (le compte
    de secours), fonction désactivée, identifiant
    absent ou mal formé, identifiant déjà relié à un autre compte, compte déjà local. Une IntegrityError reste
    possible si deux administrateurs relient la même entrée au même instant : à rattraper par l'appelant.
    Renvoie True si un e-mail a été mis en file.
    """
    local, ldap, oidc_source = StaffUser.AuthSource.LOCAL, StaffUser.AuthSource.LDAP, StaffUser.AuthSource.OIDC
    # Connexion par le compte Microsoft désactivée : cette source n'existe pas sur ce serveur (fonction absente).
    if new_source not in (local, ldap, oidc_source) or (new_source == oidc_source and not oidc_enabled()):
        raise ValueError(UNKNOWN_SOURCE)
    if new_source == ldap:
        if not directory_enabled():
            raise ValueError(DIRECTORY_DISABLED)
        if not _is_pinned_id(external_id):
            raise ValueError(BAD_EXTERNAL_ID)
    elif new_source == oidc_source:
        if not oidc.is_external_id(external_id):
            raise ValueError(BAD_OIDC_ID)
    elif external_id:
        raise ValueError(BAD_EXTERNAL_ID)  # un compte local n'a jamais d'identifiant d'annuaire
    else:
        external_id = ""

    fields = ["password", "auth_source", "external_id", "failed_logins", "locked_until"]
    fields += ["ldap_failures", "ldap_locked_until"]
    with transaction.atomic():
        # Relu sous verrou de ligne : le rôle ou la source ont pu changer depuis l'affichage de la page.
        fresh = StaffUser.objects.select_for_update().get(pk=account.pk)
        old_source, old_id = fresh.auth_source, fresh.external_id
        if new_source == local and old_source == local:
            raise ValueError(ALREADY_LOCAL)
        if new_source != local:
            if old_source == local and last_local_admin(fresh, lock=True):
                raise ValueError(last_local_admin_message())
            taken = StaffUser.objects.filter(auth_source=new_source, external_id=external_id).exclude(pk=fresh.pk)
            if taken.exists():
                raise ValueError(OIDC_ID_ALREADY_LINKED if new_source == oidc_source else ENTRY_ALREADY_LINKED)
        if new_source == oidc_source and (old_source != oidc_source or old_id != external_id):
            # Compte Microsoft : l'application ne peut pas vérifier l'identifiant saisi par l'administrateur. Un
            # nouvel identifiant réinitialise donc TOUJOURS la double authentification : l'activation par le lien
            # reçu par e-mail exige la boîte e-mail, le compte Microsoft épinglé ET un nouveau téléphone. Un
            # identifiant d'un collègue saisi par erreur ne donne ainsi jamais accès au compte (conception, O8).
            reset_mfa = True
        if reset_mfa:
            fields += MFA_FIELDS

        # La base vérifie ses contraintes à chaque UPDATE : mot de passe inutilisable, source et
        # identifiant doivent donc être écrits ensemble, dans le même save().
        fresh.set_unusable_password()
        fresh.auth_source = new_source
        fresh.external_id = external_id
        fresh.failed_logins = 0
        fresh.locked_until = None
        if old_source == ldap and new_source == ldap and old_id == external_id:
            # Même entrée de l'annuaire : son propre compteur d'échecs n'a pas bougé. Règle du déblocage
            # (section 8.4) : un seul essai rendu, sinon N nouveaux essais pourraient y verrouiller le compte.
            _give_back_one_ldap_try(fresh)
        else:
            fresh.ldap_failures = 0
            fresh.ldap_locked_until = None
        if reset_mfa:
            fresh.totp_secret = ""
            fresh.totp_confirmed_at = None
            fresh.totp_last_step = 0
        fresh.save(update_fields=fields)
        if reset_mfa:
            recovery.delete_all(fresh)  # les codes de secours vont avec la double authentification

        closed = end_sessions(fresh)
        by_pk = getattr(by, "pk", None)
        changes = {"external_id": {"old": short_external_id(old_id), "new": short_external_id(external_id)}}
        if old_source == new_source:
            kind = "admin_oidc_relinked" if new_source == oidc_source else "admin_ldap_relinked"
        else:
            kind = "admin_auth_source_changed"
            changes = {"auth_source": {"old": old_source, "new": new_source}, **changes}
        security.log_event(kind, request, user=fresh, by=by_pk, changes=changes, sessions_closed=closed)
        if reset_mfa:
            security.log_event("mfa_reset", request, user=fresh, by=by_pk, sessions_closed=closed)

        # Invitation (vers local), e-mail de bienvenue (local → annuaire), e-mail d'activation (nouveau
        # rattachement sans double authentification : les anciens liens sont morts avec le mot de passe).
        notify = fresh.is_active and (old_source != new_source or not fresh.has_mfa)
        if notify:
            send_invitation(fresh, request)

    for name in fields:
        setattr(account, name, getattr(fresh, name))
    return notify
