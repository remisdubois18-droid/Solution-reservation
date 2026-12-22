"""Étapes de la connexion d'un agent : mot de passe, verrouillage, double authentification.

Ce fichier regroupe la logique de sécurité pour que les vues (views.py) restent
courtes. Le déroulé complet d'une connexion avec un compte LOCAL est :

1. L'agent saisit son e-mail et son mot de passe. S'ils sont corrects, la session
   ne contient que `pre_mfa_user_id`, un horodatage (valables 5 minutes ; 20 pour activer un téléphone) et la trace de
   ce qui a été prouvé (`pre_mfa_proof`, revérifiée à chaque page : pre_mfa_proof_holds).
   À ce stade l'agent n'est PAS connecté : aucune page de /gestion/ n'est ouverte.
2. Il saisit un code de son application d'authentification (ou, la première
   fois, il l'active en scannant un code QR).
3. Seulement alors : `login()` de Django, changement de la clé de session et
   `session["mfa_verified"] = True`. C'est ce drapeau que contrôle
   core.middleware.StaffAreaMiddleware pour chaque page de /gestion/.

Compte de l'ANNUAIRE de la collectivité (LDAP / Active Directory, voir
docs/cadrage/05-connexion-annuaire.md, sections 4 et 8) : même page de connexion que les comptes
locaux. Le mot de passe de session est vérifié par `check_ldap_password()`, qui tient le budget
d'échecs du compte autour de l'appel à accounts/directory.py (le SEUL fichier qui parle à
l'annuaire), puis `start_pre_mfa()` ; le code est ensuite demandé par la page du code, comme
pour un compte local (`consume_code()`, `complete_login()`, utilisés tels quels).
`complete_login()` reste le seul appelant de `login()`.

Ajouter un autre mode de connexion (OIDC par exemple) ne se résume pas à appeler
`start_pre_mfa()` : source du compte et contraintes de la base, double authentification
obligatoire, pages d'administration, journal, tests… Voir la section « Ajouter un autre
mode de connexion » de docs/reprise-developpeur.md, et accounts/directory.py comme modèle
de module confiné (un seul fichier connaît la bibliothèque et le protocole).
"""

import datetime as dt
import functools
import hashlib
from dataclasses import dataclass

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.debug import sensitive_variables

from accounts import directory, sessions, totp
from core import login_alerts, security, timeutils
from core.middleware import SESSION_ACTIVITY, SESSION_LOGIN_AT, auth_source_disabled
from core.models import StaffUser

# Clés de la session pendant l'étape intermédiaire (mot de passe correct, code pas encore saisi).
SESSION_USER = "pre_mfa_user_id"
SESSION_STARTED = "pre_mfa_at"
SESSION_NEXT = "pre_mfa_next"
SESSION_SECRET = "pre_mfa_secret"  # secret en cours d'activation, pas encore confirmé
SESSION_SECRET_OWNER = "pre_mfa_secret_owner"  # compte pour lequel ce secret a été tiré (voir start_pre_mfa)
# Heure (secondes Unix) à laquelle ce secret a été tiré : seul le navigateur dont le code QR a été tiré APRÈS un autre
# prévient « ce code QR est nouveau » (accounts.views.render_setup).
SESSION_SECRET_AT = "pre_mfa_secret_at"
SESSION_PROOF = "pre_mfa_proof"  # ce que la première étape a prouvé (pre_mfa_proof_holds)
# Compte local dont la boîte e-mail a été prouvée dans CE navigateur (lien d'invitation, d'activation…) pendant une
# activation qui n'a pas abouti à temps : {"pk", "state", "proven_at"} (voir clear_pre_mfa et start_pre_mfa).
SESSION_ACTIVATION_KEPT = "pre_mfa_activation_kept"

# But de l'étape intermédiaire : connexion, ou activation au bout d'un lien reçu par e-mail.
PURPOSE_LOGIN = "login"
PURPOSE_ACTIVATION = "activation"

# Délai pour passer de l'étape « mot de passe » à l'étape « code ».
PRE_MFA_SECONDS = 5 * 60
# Délai de l'étape quand le compte n'a pas encore de double authentification (activation d'un téléphone) : il faut
# souvent installer l'application avant de scanner le code QR, ce qui prend plus de 5 minutes.
ENROLLMENT_SECONDS = 20 * 60
# Compte préparé sur le serveur : durée pendant laquelle le mot de passe seul suffit pour enregistrer un téléphone
# (accounts/management/commands/createadmin.py et resetmfa.py, champ StaffUser.password_enrollment_until). 24 heures
# (constat d'audit AUT-10 : 7 jours pour createadmin et 3 jours pour resetmfa auparavant) ; la période se ferme aussi
# à la première connexion complète, et /sante compte les périodes ouvertes (core/views.py).
FIRST_ADMIN_ENROLLMENT_HOURS = 24
RESET_ENROLLMENT_HOURS = 24

# Verrouillage progressif : tous les 5 échecs consécutifs, le compte est suspendu
# 1, puis 5, puis 15, puis 60 minutes (60 minutes ensuite).
FAILURES_PER_LEVEL = 5
LOCK_MINUTES = (1, 5, 15, 60)

BACKEND = "django.contrib.auth.backends.ModelBackend"

# Mot de passe d'annuaire : pendant qu'il est en route vers l'annuaire, l'accès par l'annuaire du
# compte est suspendu par un « bail » de quelques secondes (section 8.3). Une requête simultanée est
# refusée sans réseau. Si le processus meurt pendant l'échange, le bail expire seul. Au N-ième mot de
# passe, c'est la suspension elle-même qui est posée d'avance, à la place du bail : un processus arrêté
# pendant cet échange ne peut plus la faire perdre.
LDAP_LEASE_SECONDS = 15

# Issues d'une tentative de connexion par l'annuaire (LdapAttempt.outcome).
LDAP_OK = "ok"  # mot de passe accepté, identité relue identique
LDAP_REFUSED = "refused"  # compte désactivé ou modifié depuis la vérification du code : message unique
LDAP_SUSPENDED = "suspended"  # bail d'une autre tentative en cours, ou suspension après N refus
LDAP_BAD_PASSWORD = "bad_password"  # mot de passe refusé par l'annuaire (ou vide)
LDAP_UNAVAILABLE = "unavailable"  # réseau, certificat, délai, disjoncteur, relecture impossible
LDAP_NOT_FOUND = "not_found"  # entrée introuvable (désactivée, hors groupe, supprimée, recréée)
LDAP_MISCONFIGURED = "misconfigured"  # compte de service refusé, configuration fautive
LDAP_IDENTITY_MISMATCH = "identity_mismatch"  # identifiant relu différent de l'identifiant épinglé
LDAP_OUTCOMES = (
    LDAP_OK,
    LDAP_REFUSED,
    LDAP_SUSPENDED,
    LDAP_BAD_PASSWORD,
    LDAP_UNAVAILABLE,
    LDAP_NOT_FOUND,
    LDAP_MISCONFIGURED,
    LDAP_IDENTITY_MISMATCH,
)

# Statut renvoyé par directory.authenticate → issue. Un statut imprévu est un refus (misconfigured).
LDAP_OUTCOME_OF_STATUS = {
    directory.OK: LDAP_OK,
    directory.BAD_CREDENTIALS: LDAP_BAD_PASSWORD,
    directory.NOT_FOUND: LDAP_NOT_FOUND,
    directory.IDENTITY_MISMATCH: LDAP_IDENTITY_MISMATCH,
    directory.UNAVAILABLE: LDAP_UNAVAILABLE,
    directory.SERVICE_REJECTED: LDAP_MISCONFIGURED,
    directory.MISCONFIGURED: LDAP_MISCONFIGURED,
}

# Champs du compte relus en base par check_ldap_password et recopiés dans l'objet de l'appelant.
LDAP_STATE_FIELDS = ("is_active", "auth_source", "external_id", "ldap_failures", "ldap_locked_until")


# ---------------------------------------------------------------------------
# Adresse de retour (?suite=)
# ---------------------------------------------------------------------------


def safe_next_url(request, value):
    """Renvoie `value` si c'est une page de l'espace agents (jamais un site extérieur), sinon None.

    Sans ce contrôle, un lien piégé « /gestion/connexion?suite=https://pirate.example »
    renverrait l'agent vers un faux site juste après sa vraie connexion.
    Le middleware n'écrit que des adresses commençant par « /gestion/ » : on n'accepte rien d'autre.
    """
    if not value or not isinstance(value, str) or len(value) > 500:
        return None
    # Pas de retour à la ligne ni d'autre caractère de contrôle (injection d'en-têtes HTTP).
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        return None
    allowed = url_has_allowed_host_and_scheme(
        value, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    return value if allowed and value.startswith("/gestion/") else None


# ---------------------------------------------------------------------------
# Identification de l'agent par e-mail et mot de passe
# ---------------------------------------------------------------------------


@functools.cache
def dummy_password_hash():
    """Empreinte factice, calculée une fois, avec le même algorithme que les vrais comptes."""
    return make_password("mot-de-passe-factice-pour-egaliser-les-durees")


def email_fingerprint(email):
    """Empreinte courte d'une adresse : sert de clé de limitation de débit et de trace dans le journal.

    On ne journalise pas l'adresse saisie : une faute de frappe pourrait contenir un mot de passe.
    """
    # .upper().lower() : même équivalence de casse que la recherche en base (UPPER de PostgreSQL), sinon
    # des variantes Unicode (« ſ » ~ « s », « ı » ~ « i ») désignent le même compte avec une autre empreinte.
    return hashlib.sha256(email.strip().upper().lower().encode("utf-8")).hexdigest()[:24]


def find_user(email):
    return StaffUser.objects.filter(email__iexact=email.strip()).order_by("pk").first()


def is_locked(user):
    return bool(user.locked_until and user.locked_until > timeutils.now())


def check_password_safely(user, password):
    """Vérifie le mot de passe SANS rien révéler.

    Que le compte n'existe pas, soit inactif, verrouillé ou sans mot de passe
    (invitation non acceptée), on calcule une empreinte factice : la réponse
    prend le même temps dans tous les cas. Renvoie (réussite, raison) ; la
    raison ne sert qu'au journal de sécurité, jamais à l'affichage.
    """
    if user is None:
        check_password(password, dummy_password_hash())
        return False, "unknown_account"
    if not user.is_active:
        check_password(password, dummy_password_hash())
        return False, "inactive_account"
    if is_locked(user):
        check_password(password, dummy_password_hash())
        return False, "locked_account"
    if not user.has_usable_password():
        check_password(password, dummy_password_hash())
        return False, "no_password_yet"
    if user.check_password(password):
        return True, "ok"
    return False, "bad_password"


def lock_minutes_for(failures):
    """Durée du verrouillage (en minutes) décidé après `failures` échecs consécutifs (multiple de 5)."""
    level = min(failures // FAILURES_PER_LEVEL, len(LOCK_MINUTES)) - 1
    return LOCK_MINUTES[max(level, 0)]


def register_failure(user):
    """Compte un échec (mot de passe ou code) et verrouille le compte tous les 5 échecs.

    Renvoie True si cet échec vient de verrouiller le compte. Le compteur est lu
    sous verrou de ligne pour que deux tentatives simultanées ne se perdent pas.
    """
    with transaction.atomic():
        fresh = StaffUser.objects.select_for_update().get(pk=user.pk)
        fresh.failed_logins += 1
        locked_now = fresh.failed_logins % FAILURES_PER_LEVEL == 0
        if locked_now:
            fresh.locked_until = timeutils.now() + dt.timedelta(minutes=lock_minutes_for(fresh.failed_logins))
        fresh.save(update_fields=["failed_logins", "locked_until"])
    user.failed_logins, user.locked_until = fresh.failed_logins, fresh.locked_until
    return locked_now


def clear_failures(user):
    if user.failed_logins or user.locked_until:
        StaffUser.objects.filter(pk=user.pk).update(failed_logins=0, locked_until=None)
        user.failed_logins, user.locked_until = 0, None


# ---------------------------------------------------------------------------
# Étape intermédiaire (mot de passe correct, double authentification à faire)
# ---------------------------------------------------------------------------


def clear_pre_mfa(request, keep_secret=False):
    """Ferme l'étape intermédiaire. `keep_secret` (étape expirée) : le secret d'un téléphone en cours d'activation
    reste dans la session de CE navigateur, avec le compte pour lequel il a été tiré. Si la même personne se
    reconnecte dans ce navigateur, le même code QR revient (start_pre_mfa) : celui qu'elle a déjà scanné reste bon."""
    proof = pre_mfa_proof(request)
    keys = [SESSION_USER, SESSION_STARTED, SESSION_NEXT, SESSION_PROOF]
    if not keep_secret:
        keys += [SESSION_SECRET, SESSION_SECRET_OWNER, SESSION_SECRET_AT, SESSION_ACTIVATION_KEPT]
    elif proof is not None and proof.get("purpose") == PURPOSE_ACTIVATION:
        # La boîte e-mail avait été prouvée dans ce navigateur : la reconnexion avec le mot de passe, ici et pour le
        # même compte dans le même état, retrouve le code QR au lieu de redemander un lien (start_pre_mfa).
        request.session[SESSION_ACTIVATION_KEPT] = {
            "pk": proof.get("pk"),
            "state": proof.get("state"),
            "proven_at": proof.get("proven_at"),
        }
    for key in keys:
        request.session.pop(key, None)


def _proof_state(user):
    """Empreinte de ce qui désigne le compte au moment de la première étape : mode de connexion, identifiant épinglé
    (annuaire, compte Microsoft) et empreinte du mot de passe. Toute bascule par l'administrateur change le mot de
    passe (switch_auth_source le rend inutilisable, avec une nouvelle valeur) : elle change donc aussi cette
    empreinte. La session ne contient jamais la valeur de la colonne « password »."""
    state = "|".join([str(user.pk), user.auth_source, user.external_id, user.password or ""])
    return salted_hmac("resco.pre_mfa.proof", state, algorithm="sha256").hexdigest()


def start_pre_mfa(request, user, next_url=None):
    """Ouvre l'étape intermédiaire. La session est entièrement renouvelée (anti « fixation de session »).

    `user` est l'objet sur lequel la première étape a été vérifiée (mot de passe, annuaire, retour de Microsoft) :
    l'étape garde la trace de ce qui a été prouvé, revérifiée à chaque page (pre_mfa_proof_holds). Au bout d'un lien
    reçu par e-mail (invitation, activation de l'annuaire ou Microsoft), appeler ensuite mark_pre_mfa_activation.
    """
    # Secret d'un téléphone en cours d'activation pour CE compte, dans CE navigateur (étape expirée, ou mot de passe
    # saisi de nouveau) : il est gardé, pour que le code QR déjà scanné reste valable. Jamais pour un autre compte
    # (poste partagé), jamais d'un navigateur à l'autre (le secret n'est que dans la session côté serveur).
    pending_secret = pending_secret_at = None
    if request.session.get(SESSION_SECRET_OWNER) == user.pk and not user.has_mfa:
        pending_secret = request.session.get(SESSION_SECRET)
        pending_secret_at = request.session.get(SESSION_SECRET_AT)
    # Compte local dont la boîte e-mail a déjà été prouvée dans ce navigateur pour cette activation (étape en cours ou
    # expirée), compte inchangé depuis (même mot de passe) : l'activation continue sans nouveau lien.
    # La preuve doit aussi être postérieure à la dernière annulation des liens du compte (activation_proof_current).
    state = _proof_state(user)
    previous = pre_mfa_proof(request) or {}
    kept = request.session.get(SESSION_ACTIVATION_KEPT)
    candidates = [previous if previous.get("purpose") == PURPOSE_ACTIVATION else {}]
    candidates.append(kept if isinstance(kept, dict) else {})
    matched = None
    if user.is_local and not user.has_mfa:
        matched = next(
            (
                item
                for item in candidates
                if item.get("pk") == user.pk
                and constant_time_compare(str(item.get("state", "")), state)
                and activation_proof_current(item, user)
            ),
            None,
        )
    request.session.flush()
    if pending_secret:
        request.session[SESSION_SECRET] = pending_secret
        request.session[SESSION_SECRET_OWNER] = user.pk
        if pending_secret_at is not None:
            request.session[SESSION_SECRET_AT] = pending_secret_at
    request.session[SESSION_USER] = user.pk
    request.session[SESSION_STARTED] = int(timeutils.now().timestamp())
    request.session[SESSION_PROOF] = {
        "pk": user.pk,
        "source": user.auth_source,
        "state": state,
        "purpose": PURPOSE_ACTIVATION if matched is not None else PURPOSE_LOGIN,
    }
    if matched is not None:
        request.session[SESSION_PROOF]["proven_at"] = matched.get("proven_at")
    if next_url:
        request.session[SESSION_NEXT] = next_url


def mark_pre_mfa_activation(request):
    """À appeler juste après start_pre_mfa au bout d'un lien reçu par e-mail : la boîte e-mail est prouvée, ce qui
    seul permet à un compte de l'annuaire ou Microsoft d'enregistrer un téléphone (mfa_setup).

    L'heure de la preuve est notée (« proven_at ») : si l'administrateur annule ou remplace ensuite les liens du compte
    (« Annuler le lien d'activation », nouvel envoi, « je ne suis pas à l'origine de cette demande »), la preuve
    obtenue avant ne vaut plus rien, même dans le navigateur qui avait déjà ouvert le lien (activation_proof_current).
    """
    proof = pre_mfa_proof(request)
    if proof is not None:
        request.session[SESSION_PROOF] = {
            **proof,
            "purpose": PURPOSE_ACTIVATION,
            "proven_at": timeutils.now().timestamp(),
        }


def activation_proof_current(proof, user):
    """Vrai si la preuve de la boîte e-mail `proof` (dictionnaire de la session) date d'après la dernière annulation
    des liens du compte (StaffUser.links_revoked_at). Le jeton du lien meurt déjà à l'annulation ; ceci ferme aussi
    l'activation qu'un destinataire indu avait commencée AVANT l'annulation (e-mail transféré, mauvaise adresse).
    Preuve sans heure (étape ouverte avant la mise à jour) : acceptée seulement si aucun lien n'a jamais été annulé."""
    revoked = getattr(user, "links_revoked_at", None)
    if revoked is None:
        return True
    proven_at = proof.get("proven_at") if isinstance(proof, dict) else None
    if isinstance(proven_at, bool) or not isinstance(proven_at, (int, float)):
        return False
    return proven_at >= revoked.timestamp()


def password_enrollment_open(user):
    """Vrai si, pour ce compte local, le mot de passe seul suffit encore pour enregistrer un téléphone (compte préparé
    sur le serveur : StaffUser.password_enrollment_until)."""
    until = getattr(user, "password_enrollment_until", None)
    return bool(user.is_local and until and until > timeutils.now())


def open_password_enrollment(user, hours, source="serveur"):
    """Permet pendant `hours` heures d'enregistrer un téléphone avec le seul mot de passe (commandes du serveur), et
    l'inscrit au journal de sécurité (`source` : la commande)."""
    user.password_enrollment_until = timeutils.now() + dt.timedelta(hours=hours)
    StaffUser.objects.filter(pk=user.pk).update(password_enrollment_until=user.password_enrollment_until)
    security.log_event(
        "password_enrollment_opened",
        None,
        user=user,
        source=source,
        hours=hours,
        until=user.password_enrollment_until.isoformat(timespec="minutes"),
    )


def close_password_enrollment(user):
    """Ferme la période « mot de passe seul » d'un compte (première connexion complète). Renvoie True si elle était
    ouverte."""
    if getattr(user, "password_enrollment_until", None) is None:
        return False
    closed = StaffUser.objects.filter(pk=user.pk, password_enrollment_until__isnull=False).update(
        password_enrollment_until=None
    )
    user.password_enrollment_until = None
    return bool(closed)


def may_enroll_phone(request, user):
    """Ce compte peut-il enregistrer un téléphone dans cette étape intermédiaire (page mfa_setup) ?

    Il faut avoir prouvé l'accès à la boîte e-mail (lien d'invitation, d'activation, de réinitialisation :
    mark_pre_mfa_activation), ou, pour un compte local préparé sur le serveur, le mot de passe suffit pendant le délai
    fixé par la commande. Le mot de passe seul ne suffit plus : sinon, après une réinitialisation de la double
    authentification, quelqu'un qui connaît le mot de passe enregistrerait son propre téléphone avant l'agent.
    À appeler après pre_mfa_proof_holds (même compte, même état qu'à la première étape)."""
    proof = pre_mfa_proof(request)
    if (
        proof is not None
        and proof.get("pk") == user.pk
        and proof.get("purpose") == PURPOSE_ACTIVATION
        and activation_proof_current(proof, user)
    ):
        return True
    return password_enrollment_open(user)


def pre_mfa_proof(request):
    """Trace de l'étape intermédiaire (dictionnaire écrit par start_pre_mfa), ou None."""
    proof = request.session.get(SESSION_PROOF)
    return proof if isinstance(proof, dict) else None


def pre_mfa_proof_holds(request, user):
    """Faux si l'étape intermédiaire de `user` ne peut plus aboutir.

    La course : un administrateur bascule le compte (vers l'annuaire, vers un compte Microsoft, en local), le relie
    à une autre entrée ou à un autre compte Microsoft, ou réinitialise sa double authentification PENDANT la requête
    qui ouvre l'étape. end_sessions ne voit pas cette session (elle n'est écrite en base qu'à la fin de la requête),
    et l'ancienne preuve donnerait accès au compte changé (pour un compte de l'annuaire ou Microsoft : enregistrer
    son propre téléphone sur mfa_setup). D'où, à chaque page de la double authentification :
    - même compte, même mode de connexion, même identifiant épinglé, même mot de passe qu'à la première étape ;
    - enregistrement d'un téléphone (mfa_setup) : pour un compte de l'annuaire ou Microsoft, seulement au bout du lien
      d'activation (preuve de la boîte e-mail). Un compte local garde ici son étape (pour la page qui lui envoie le
      lien d'activation) ; c'est may_enroll_phone qui décide s'il peut enregistrer un téléphone.
    Étape sans trace pour ce compte (ouverte avant la mise à jour qui a ajouté cette trace) : un compte local est
    accepté comme avant ; un compte de l'annuaire ou Microsoft est refusé (il refait la première étape).
    Compte Microsoft alors que la fonction a été désactivée (arrêt immédiat, core.middleware.auth_source_disabled) :
    refusé, même si l'étape a été ouverte par un retour de Microsoft juste avant l'arrêt.
    """
    if auth_source_disabled(user):
        return False
    proof = pre_mfa_proof(request)
    if proof is None or proof.get("pk") != user.pk:
        return user.is_local
    if not constant_time_compare(str(proof.get("state", "")), _proof_state(user)):
        return False
    if user.has_mfa or user.is_local:
        return True
    # Compte de l'annuaire ou Microsoft sans téléphone : seulement au bout d'un lien d'activation encore valable (pas
    # annulé ni remplacé depuis par l'administrateur).
    return proof.get("purpose") == PURPOSE_ACTIVATION and activation_proof_current(proof, user)


def pre_mfa_state(request):
    """Renvoie (agent, expirée). `agent` est None si l'étape n'existe pas, a expiré ou si le compte est désactivé.

    Délai : PRE_MFA_SECONDS (5 minutes) pour saisir le code d'un téléphone déjà enregistré ; ENROLLMENT_SECONDS
    (20 minutes) pour un compte qui n'a pas encore de double authentification (installer l'application, scanner le
    code QR). Étape expirée : le secret en cours d'activation reste dans ce navigateur (clear_pre_mfa)."""
    user_id = request.session.get(SESSION_USER)
    started = request.session.get(SESSION_STARTED)
    if user_id is None:
        return None, False
    now = int(timeutils.now().timestamp())
    if not isinstance(started, int) or not 0 <= now - started <= max(PRE_MFA_SECONDS, ENROLLMENT_SECONDS):
        clear_pre_mfa(request, keep_secret=True)
        return None, True
    user = StaffUser.objects.filter(pk=user_id, is_active=True).first()
    if user is None:
        clear_pre_mfa(request)
        return None, True
    if now - started > (PRE_MFA_SECONDS if user.has_mfa else ENROLLMENT_SECONDS):
        clear_pre_mfa(request, keep_secret=True)
        return None, True
    return user, False


# ---------------------------------------------------------------------------
# Codes de double authentification
# ---------------------------------------------------------------------------


def consume_code(user, code):
    """Vérifie le code d'un agent déjà inscrit et le « consomme » (anti-rejeu).

    Renvoie "ok", "replay" (code juste mais déjà utilisé) ou "invalid". La
    distinction ne sert qu'au journal de sécurité : l'agent voit le même message.
    L'enregistrement du dernier pas utilisé se fait par un UPDATE conditionnel :
    si deux requêtes présentent le même code au même instant, une seule gagne.
    """
    step = totp.verify(user.totp_secret, code, last_step=user.totp_last_step)
    if step is None:
        was_valid = totp.verify(user.totp_secret, code) is not None
        return "replay" if was_valid else "invalid"
    updated = StaffUser.objects.filter(pk=user.pk, totp_last_step__lt=step).update(totp_last_step=step)
    if not updated:
        return "replay"
    user.totp_last_step = step
    return "ok"


def enroll(user, secret, code):
    """Premier code de l'inscription : si juste, le secret est enregistré et confirmé. Renvoie True si accepté.

    `user` est l'objet que l'étape intermédiaire vient de revérifier (accounts.views._pre_mfa_user,
    pre_mfa_proof_holds) : l'écriture n'a lieu que si le compte est TOUJOURS dans cet état. Sinon, un administrateur
    qui relie le compte à une autre entrée de l'annuaire ou à un autre compte Microsoft (ou le bascule) entre cette
    revérification et l'écriture ferait enregistrer le téléphone de l'ancien titulaire sur le compte relié ailleurs.
    """
    step = totp.verify(secret, code)
    if step is None:
        return False
    # Liens du compte annulés PENDANT cette requête (« Annuler le lien d'activation ») : l'écriture n'a pas lieu.
    revoked = getattr(user, "links_revoked_at", None)
    same_revocation = {"links_revoked_at__isnull": True} if revoked is None else {"links_revoked_at": revoked}
    updated = StaffUser.objects.filter(
        pk=user.pk,
        totp_confirmed_at__isnull=True,
        **same_revocation,
        # Compte encore tel que pre_mfa_proof_holds l'a revérifié : une bascule ou une re-liaison faite entre-temps
        # change le mot de passe (switch_auth_source le rend inutilisable, avec une nouvelle valeur) et/ou
        # l'identifiant épinglé.
        password=user.password,
        auth_source=user.auth_source,
        external_id=user.external_id,
    ).update(
        totp_secret=secret, totp_confirmed_at=timeutils.now(), totp_last_step=step, password_enrollment_until=None
    )
    if updated:
        user.refresh_from_db(fields=["totp_secret", "totp_confirmed_at", "totp_last_step", "password_enrollment_until"])
    return bool(updated)


# ---------------------------------------------------------------------------
# Mot de passe d'annuaire : budget d'échecs du compte (section 8.3)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LdapAttempt:
    """Résultat de `check_ldap_password`.

    - `outcome` : une valeur de LDAP_OUTCOMES ;
    - `result` : réponse de l'annuaire (accounts.directory.DirectoryResult), ou None si l'annuaire n'a pas
      été appelé (compte refusé, ou accès suspendu) ;
    - `retry_at` : fin de la suspension de l'accès par l'annuaire, quand il y en a une : celle qui a
      refusé cette tentative (`suspended`), ou celle que CETTE tentative vient de poser (N-ième refus) ;
      None sinon.
    """

    outcome: str
    result: directory.DirectoryResult | None = None
    retry_at: dt.datetime | None = None

    @property
    def locked_now(self):
        """Vrai si cette tentative vient de suspendre l'accès : la vue écrit alors l'événement account_locked."""
        return self.retry_at is not None and self.outcome != LDAP_SUSPENDED


@dataclass(frozen=True)
class _LdapLease:
    """Ce que la transaction 1 a écrit : l'entrée visée, le compteur après l'échec compté d'avance, la fin du bail
    (ou de la suspension posée d'avance), et si ce mot de passe est le N-ième (`suspends`, suspension posée d'avance).
    """

    external_id: str
    failures: int
    until: dt.datetime
    suspends: bool = False


@sensitive_variables("password")
def check_ldap_password(user, password):
    """Vérifie le mot de passe d'annuaire d'un compte, dans la limite de son budget d'échecs. Renvoie un LdapAttempt.

    Appelée par la page de connexion (compte de l'annuaire déjà activé, non verrouillé) ou après un lien
    d'activation valable, et HORS de toute transaction. Deux transactions courtes encadrent
    l'appel à l'annuaire, pour qu'aucune requête n'attende un verrou pendant le réseau :

    1. transaction 1 (compte verrouillé quelques millisecondes) : relit tout le compte. Refus (refused) s'il
       n'est plus actif, plus rattaché à l'annuaire, ou si sa double authentification a changé depuis la
       vérification du code. Refus (suspended) si un bail ou une suspension court encore. Sinon l'échec est
       compté D'AVANCE (ldap_failures + 1) et un bail de LDAP_LEASE_SECONDS est posé ; si ce mot de passe est
       le N-ième, c'est la suspension de lock_policy() minutes qui est posée d'avance, à la place du bail ;
    2. directory.authenticate(), hors transaction ;
    3. transaction 2 : succès = compteur remis à 0 ; mot de passe parti sans être accepté
       (counts_as_failure : refus, ou sort inconnu) = échec gardé, et au N-ième la suspension posée d'avance
       est gardée ; toute autre réponse (erreur certainement antérieure à l'envoi) = échec rendu. Le bail, ou
       la suspension posée d'avance par un N-ième mot de passe accepté ou jamais parti, est levé.

    Une exception de l'annuaire n'est PAS rattrapée ici : comme pour un processus arrêté en plein échange,
    l'échec reste compté, et le bail expire seul ou la suspension posée d'avance reste (comptage pessimiste :
    jamais plus de N mots de passe envoyés par période, même avec un plantage). La vue entoure l'appel d'un
    try/except.
    `user` est mis à jour en mémoire (champs LDAP_STATE_FIELDS). Rien n'est journalisé ici : la vue écrit
    les événements, car elle connaît la requête (adresse IP).
    """
    refusal, lease = _take_ldap_lease(user)
    if refusal is not None:
        return refusal
    result = directory.authenticate(lease.external_id, password)
    return _record_ldap_result(user, lease, result)


def _ldap_account_unchanged(fresh, user):
    """Le compte relu peut-il encore se connecter par l'annuaire, tel qu'il était quand le code a été vérifié ?"""
    return (
        fresh.is_active
        and fresh.auth_source == StaffUser.AuthSource.LDAP
        and bool(fresh.external_id)
        # Double authentification réinitialisée entre-temps (téléphone perdu ou volé) : le code accepté
        # par la vue avait été vérifié avec l'ancien secret.
        and fresh.totp_secret == user.totp_secret
    )


def _copy_ldap_state(fresh, user):
    for name in LDAP_STATE_FIELDS:
        setattr(user, name, getattr(fresh, name))


def _take_ldap_lease(user):
    """Transaction 1. Renvoie (refus, None), ou (None, bail) quand le mot de passe peut partir."""
    max_failures, lock_minutes = directory.lock_policy()
    refusal = None
    suspends = False
    with transaction.atomic():
        fresh = StaffUser.objects.select_for_update().filter(pk=user.pk).first()
        now = timeutils.now()
        if fresh is None or not _ldap_account_unchanged(fresh, user):
            refusal = LdapAttempt(LDAP_REFUSED)
        elif fresh.ldap_locked_until and fresh.ldap_locked_until > now:
            # Bail d'une autre tentative en cours, ou suspension après N refus : aucun réseau.
            refusal = LdapAttempt(LDAP_SUSPENDED, retry_at=fresh.ldap_locked_until)
        else:
            fresh.ldap_failures += 1
            suspends = fresh.ldap_failures % max_failures == 0
            if suspends:
                # N-ième mot de passe : la suspension est posée AVANT l'envoi (comptage pessimiste). Si le processus
                # meurt pendant l'échange, elle reste ; la transaction 2 la lève si ce mot de passe est accepté ou
                # n'est jamais parti.
                fresh.ldap_locked_until = now + dt.timedelta(minutes=lock_minutes)
            else:
                fresh.ldap_locked_until = now + dt.timedelta(seconds=LDAP_LEASE_SECONDS)
            fresh.save(update_fields=["ldap_failures", "ldap_locked_until"])
    if fresh is not None:
        _copy_ldap_state(fresh, user)
    if refusal is not None:
        return refusal, None
    return None, _LdapLease(fresh.external_id, fresh.ldap_failures, fresh.ldap_locked_until, suspends)


def _record_ldap_result(user, lease, result):
    """Transaction 2 : enregistre le sort du mot de passe envoyé et lève le bail. Renvoie le LdapAttempt."""
    retry_at = None
    with transaction.atomic():
        fresh = StaffUser.objects.select_for_update().filter(pk=user.pk).first()
        # Compte basculé en local ou relié à une autre entrée pendant l'échange : switch_auth_source a déjà
        # remis les compteurs à zéro, et ce mot de passe ne concerne plus ce compte. On n'y touche pas.
        same_entry = (
            fresh is not None
            and fresh.auth_source == StaffUser.AuthSource.LDAP
            and fresh.external_id == lease.external_id
        )
        if same_entry:
            if result.status == directory.OK:
                fresh.ldap_failures = 0
            elif result.counts_as_failure:
                # Échec gardé (compté d'avance). Si CE mot de passe était le N-ième, la suspension posée d'avance par
                # la transaction 1 est gardée : c'est sa décision qui compte, car le compteur a pu bouger depuis
                # (déblocage, autre essai). Elle est reposée si un administrateur l'a levée pendant l'échange, et
                # jamais raccourcie.
                if lease.suspends:
                    retry_at = lease.until
                    if fresh.ldap_locked_until is not None and fresh.ldap_locked_until > retry_at:
                        retry_at = fresh.ldap_locked_until
            else:
                # Erreur certainement antérieure à l'envoi du mot de passe : l'échec compté d'avance est rendu.
                fresh.ldap_failures = max(fresh.ldap_failures - 1, 0)
            if retry_at is not None:
                fresh.ldap_locked_until = retry_at
            elif fresh.ldap_locked_until is not None and fresh.ldap_locked_until <= lease.until:
                # Bail (ou suspension posée d'avance par ce N-ième mot de passe, accepté ou jamais parti) levé : le
                # nôtre seulement, jamais une suspension plus longue ni le bail d'une tentative plus récente.
                fresh.ldap_locked_until = None
            fresh.save(update_fields=["ldap_failures", "ldap_locked_until"])
    if fresh is not None:
        _copy_ldap_state(fresh, user)
    if not same_entry or not _ldap_account_unchanged(fresh, user):
        # Compte désactivé ou modifié pendant l'échange : refus, quelle que soit la réponse de l'annuaire.
        return LdapAttempt(LDAP_REFUSED, result, retry_at)
    return LdapAttempt(LDAP_OUTCOME_OF_STATUS.get(result.status, LDAP_MISCONFIGURED), result, retry_at)


# ---------------------------------------------------------------------------
# Fin de la connexion
# ---------------------------------------------------------------------------


def complete_login(request, user):
    """Connecte vraiment l'agent. Renvoie l'adresse de retour demandée au départ (ou None)."""
    next_url = request.session.get(SESSION_NEXT)
    clear_pre_mfa(request)
    # Dernière connexion d'avant celle-ci (login() la remplace) : point de départ du compte des échecs (EXP-10).
    last_login = user.last_login
    login(request, user, backend=BACKEND)
    request.session.cycle_key()
    request.session["mfa_verified"] = True
    # Début de session et dernière activité : durée maximale et déconnexion après inactivité
    # (core.middleware.StaffIdleTimeoutMiddleware).
    now = int(timeutils.now().timestamp())
    request.session[SESSION_LOGIN_AT] = request.session[SESSION_ACTIVITY] = now
    # Cookie « appareil reconnu » posé sur la réponse (accounts.middleware, accounts/devices.py).
    request.resco_completed_login = user
    clear_failures(user)
    # Compte préparé sur le serveur : la période « mot de passe seul » ne survit pas à la première connexion complète
    # (constat d'audit AUT-10 ; l'enregistrement d'un téléphone la fermait déjà, enroll).
    close_password_enrollment(user)
    security.log_event("login_success", request, user=user)
    failed_attempts_message(request, user, last_login)
    # Sessions simultanées : enregistre celle-ci, ferme les plus anciennes au-delà de la limite (accounts/sessions.py).
    sessions.register(request, user)
    return safe_next_url(request, next_url)


def failed_attempts_message(request, user, last_login):
    """Message montré à l'agent qui vient de se connecter : échecs de connexion sur son compte depuis sa dernière
    connexion (constat d'audit EXP-10), comptés dans le journal de sécurité (core.login_alerts.FAILURE_KINDS). Un
    nombre inattendu l'alerte : quelqu'un essaie peut-être son mot de passe. Rien si aucun échec."""
    count = login_alerts.failures_since_last_login(user, last_login)
    if not count:
        return
    if count == 1:
        attempts = "1\u00a0tentative de connexion a échoué"
    else:
        attempts = f"{count}\u00a0tentatives de connexion ont échoué"
    if last_login is None:
        since = "Avant cette première connexion"
    else:
        local = timeutils.to_local(last_login)
        since = (
            f"Depuis votre dernière connexion (le {timeutils.format_day(local.date())} à "
            f"{timeutils.format_time(last_login)})"
        )
    messages.warning(
        request,
        f"{since}, {attempts} sur votre compte (mot de passe ou code refusé). Si ce n'était pas vous, prévenez un "
        "administrateur.",
    )


def is_fully_logged_in(request):
    """Agent vraiment connecté : même règle que core.middleware.StaffAreaMiddleware (compte Microsoft refusé quand la
    fonction est désactivée)."""
    user = request.user
    return bool(
        user.is_authenticated
        and user.is_active
        and request.session.get("mfa_verified") is True
        and not auth_source_disabled(user)
    )
