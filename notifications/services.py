"""Services de notification : file d'e-mails, rappels, récapitulatifs et purge RGPD.

Les commandes de gestion (notifications/management/commands/) sont de minces
enveloppes autour des fonctions de ce fichier : elles lisent les options,
appellent le service et affichent le résultat. Toute la logique est ici, ce qui
permet de la tester sans passer par la ligne de commande.

Principes communs
-----------------
- Chaque fonction accepte un paramètre `now` (l'heure courante). En production
  on ne le renseigne jamais ; il sert uniquement aux tests pour « voyager dans
  le temps » sans modifier l'horloge du serveur.
- Un verrou consultatif PostgreSQL empêche deux exécutions simultanées de la
  même tâche (par exemple si un envoi dure plus d'une minute et que le minuteur
  systemd relance la commande).
- Le paramètre `dry_run` (mode essai) ne modifie jamais rien : pour les envois
  on se contente de compter ; pour le reste on exécute le vrai traitement dans
  une transaction qui est annulée à la fin, de sorte que les chiffres affichés
  sont exactement ceux d'une vraie exécution.
"""

import calendar
import datetime as dt
import hashlib
import logging
import re
import secrets
import smtplib
import socket
import time
from contextlib import contextmanager
from dataclasses import dataclass, field

from django.conf import settings
from django.core.mail import EmailMessage, get_connection
from django.core.management import call_command
from django.db import Error as DatabaseLayerError
from django.db import connection, transaction
from django.db.models import F, Max, Q

from core import access_log, timeutils
from core.instruments import has_label
from core.models import (
    BlockedEmail,
    Booking,
    BookingEvent,
    BulkCancellation,
    FamilyRequest,
    Instrument,
    OutboundEmail,
    PersonalLink,
    PersonalSlot,
    RateLimitBucket,
    SchoolClass,
    SecurityEvent,
    SiteSettings,
    StaffSession,
    Teacher,
    UsedChallenge,
)
from core.security import log_event
from core.services import blocklist, mail, priority, tokens
from core.services.booking import (
    Actor,
    cancel_before_erasure,
    family_can_change,
    notify_teachers_of_erasure,
    record_event,
)

logger = logging.getLogger("resco.notifications")


# ---------------------------------------------------------------------------
# Verrous consultatifs PostgreSQL
# ---------------------------------------------------------------------------

# Un verrou consultatif est identifié par un nombre que nous choisissons. Les
# valeurs sont arbitraires mais doivent rester distinctes entre elles (et ne
# pas être réutilisées par une autre application de la même base).
LOCK_SEND = 7_240_001  # envoi de la file d'e-mails
LOCK_QUEUE = 7_240_002  # mise en file des rappels et des récapitulatifs
LOCK_PURGE = 7_240_003  # purge des données
LOCK_RUN = 7_240_004  # enchaînement complet (commande run_scheduled)


@contextmanager
def advisory_lock(key, enabled=True):
    """Prend le verrou `key` sans attendre ; fournit True si on l'a obtenu, False sinon.

    Le verrou est lié à la connexion à la base : si le programme est tué, la
    connexion se ferme et PostgreSQL libère le verrou tout seul. Il n'y a donc
    jamais de verrou « orphelin » à nettoyer à la main.
    Avec `enabled=False` (mode essai), on ne verrouille rien et on fournit True.
    """
    if not enabled:
        yield True
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [key])
        acquired = cursor.fetchone()[0]
    try:
        yield acquired
    finally:
        if acquired:
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_unlock(%s)", [key])
            except DatabaseLayerError:
                # Connexion perdue : PostgreSQL a déjà libéré le verrou.
                logger.warning("Libération du verrou %s impossible (connexion perdue).", key)


@contextmanager
def dry_run_guard(dry_run):
    """En mode essai, annule à la sortie tout ce qui a été écrit dans le bloc.

    Hors mode essai, ne fait rien : chaque traitement gère alors ses propres
    transactions.
    """
    if not dry_run:
        yield
        return
    with transaction.atomic():
        yield
        transaction.set_rollback(True)


def _now(now):
    """L'heure fournie (tests) ou l'heure réelle."""
    return now or timeutils.now()


def _log_activity(task, counters):
    """Journalise le bilan d'une tâche, mais seulement s'il s'est passé quelque chose.

    Les tâches tournent chaque minute : une ligne « rien à signaler » à chaque passage noierait le journal.
    """
    done = {label: value for label, value in counters.items() if value}
    if done:
        logger.info("%s : %s", task, ", ".join(f"{value} {label}" for label, value in done.items()))


# ---------------------------------------------------------------------------
# 1. Envoi de la file d'e-mails
# ---------------------------------------------------------------------------

BATCH_SIZE = 50  # messages traités par lot au plus (une seule connexion SMTP par lot), voir batch_size()
MAX_ATTEMPTS = 8  # au-delà, le message passe en « échec définitif »

# Réservation d'un message avant envoi : si le programme est tué entre l'envoi
# et l'enregistrement du résultat, le message sera simplement réessayé après ce
# délai (voir _claim_batch).
CLAIM_DELAY = dt.timedelta(minutes=10)


def send_budget():
    """Temps pendant lequel une exécution peut COMMENCER des envois (audit MET-04).

    Chaque message est réservé pour CLAIM_DELAY. Passé ce budget, plus aucun envoi n'est commencé : la marge de deux
    délais EMAIL_TIMEOUT couvre en pratique la fin d'un envoi commencé (le délai s'applique à chaque échange avec le
    relais, un relais très lent peut la dépasser ; le verrou LOCK_SEND, tenu toute l'exécution, empêche de toute façon
    une seconde exécution de reprendre le message). L'exécution finit ainsi bien avant la limite du service
    resco-scheduler (TimeoutStartSec). 8 minutes avec le délai de 60 s.
    """
    timeout = dt.timedelta(seconds=settings.EMAIL_TIMEOUT or 60)
    return max(CLAIM_DELAY - 2 * timeout, timeout)


def batch_size():
    """Taille d'un lot : autant de messages qu'il en tient dans le budget si chacun attendait le relais jusqu'au délai
    (8 avec 60 s et 10 minutes de réservation), sans dépasser BATCH_SIZE."""
    timeout = settings.EMAIL_TIMEOUT or 60
    return max(1, min(BATCH_SIZE, int(send_budget().total_seconds() // timeout)))


def _monotonic():
    """Horloge des durées d'envoi (remplacée dans les tests)."""
    return time.monotonic()


def is_timeout(exc):
    """Le relais n'a pas répondu dans le délai (EMAIL_TIMEOUT) : le message a peut-être été accepté quand même.

    smtplib transforme le dépassement du délai pendant l'attente d'une réponse en SMTPServerDisconnected (« Connection
    unexpectedly closed: timed out ») : on remonte donc la chaîne des exceptions."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, (TimeoutError, socket.timeout)):
            return True
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return False


# Refus définitifs de suite, sans aucun message accepté dans l'exécution, au-delà desquels l'envoi s'arrête : le
# relais refuse probablement TOUT (réglage faux, relais qui n'accepte plus l'expéditeur), pas un message en particulier.
MAX_REFUSALS_WITHOUT_SUCCESS = 3
# Premier nouvel essai d'un message dont le relais n'a pas répondu à temps : il l'a peut-être accepté. Attendre plus
# longtemps qu'après une panne ordinaire laisse au relais le temps de le remettre et limite les doublons.
UNCERTAIN_RETRY_MINUTES = 15
UNCERTAIN_NOTE = "Le relais n'a pas répondu à temps : le message a peut-être été remis. "


def permanent_refusal(exc):
    """Refus définitif PROPRE À CE MESSAGE (code 5xx) : le renvoyer donnerait le même refus (audit MET-04).

    Seuls comptent un destinataire refusé (tous ses codes en 5xx) et un contenu refusé (DATA en 5xx). Un refus de
    l'expéditeur, de l'identification ou de la connexion vaut pour tous les messages : c'est un réglage à corriger,
    traité comme un relais injoignable (voir relay_refusal). Un code 4xx (boîte pleine, relais surchargé) reste un échec
    temporaire, réessayé plus tard.
    """
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        codes = [code for code, _ in exc.recipients.values()]
        return bool(codes) and all(500 <= int(code) < 600 for code in codes)
    if isinstance(exc, smtplib.SMTPDataError):
        return 500 <= int(exc.smtp_code) < 600
    return False


def relay_refusal(exc):
    """Refus qui vaut pour tous les messages (expéditeur, identification, salutation, connexion) : arrêter le lot."""
    return isinstance(
        exc,
        (smtplib.SMTPSenderRefused, smtplib.SMTPAuthenticationError, smtplib.SMTPHeloError, smtplib.SMTPConnectError),
    )

# Retard avant la nouvelle tentative, selon le nombre de tentatives déjà faites :
# 1 min, 5 min, 15 min, 1 h, 4 h, 8 h, 16 h. La 8e tentative en échec est définitive,
# soit environ 29 heures après la première : une panne d'une journée de la
# messagerie ne fait perdre aucun message.
RETRY_DELAYS_MINUTES = (1, 5, 15, 60, 240, 480, 960)

# Les adresses « anonyme-<id>@anonymise.invalid » sont créées par la purge RGPD :
# on n'envoie jamais rien à une adresse anonymisée.
ANONYMIZED_DOMAIN = "anonymise.invalid"

EMAIL_PATTERN = re.compile(r"\S+@\S+")


@dataclass
class SendReport:
    """Résultat d'une exécution de l'envoi."""

    sent: int = 0  # messages partis
    retry: int = 0  # échecs avec nouvelle tentative programmée
    failed: int = 0  # abandons définitifs (8 tentatives, ou refus définitif 5xx du relais)
    cancelled: int = 0  # rappels devenus inutiles, annulés sans envoi
    locked: bool = False  # un autre envoi était déjà en cours
    smtp_down: bool = False  # impossible de joindre le serveur de messagerie
    released: int = 0  # messages réservés mais pas envoyés (arrêt après un délai dépassé ou budget épuisé)
    stopped: str = ""  # motif de l'arrêt avant la fin de la file ("timeout", "budget", "refusals"), vide sinon
    refused_in_a_row: int = 0  # refus définitifs de suite depuis le dernier message accepté
    dry_run: bool = False


def reminder_key(booking):
    """Clé de déduplication du rappel : un seul rappel par rendez-vous ET par horaire.

    L'horaire est écrit en UTC pour que la clé soit identique quelle que soit la
    façon dont la date a été lue (base de données ou calcul en mémoire).
    """
    start = booking.starts_at.astimezone(dt.timezone.utc).isoformat()
    # L'adresse entre dans la clé : si elle est corrigée, un nouveau rappel part vers la bonne adresse.
    address = hashlib.sha256(booking.email.encode("utf-8")).hexdigest()[:8]
    return f"reminder:{booking.pk}:{start}:{address}"


# E-mail court mis en file avant la version 0.7.0-rc2 pour le seul lien avec Outlook (professeur auteur de l'action :
# il ne portait que l'invitation d'agenda jointe). Le lien est retiré : un tel message encore en file ne part pas.
OUTLOOK_ONLY_SUBJECT = "Pour votre agenda Outlook"
OUTLOOK_ONLY_REASON = (
    "Message qui servait seulement à mettre à jour un agenda Outlook\u00a0: non envoyé, ce lien n'existe plus."
)


def skip_reason(email, now):
    """Motif pour lequel un message en attente ne doit PAS partir, ou None s'il peut partir.

    Appelée juste avant l'envoi (et par l'administration avant « Renvoyer ») : un message réessayé après une panne
    de messagerie, ou remis dans la file par un administrateur, ne part pas s'il est devenu faux (audit
    bugs-fonctionnels#1 et #5), ni, pour un message à un professeur, vers une adresse hors des domaines autorisés,
    après son départ ou vers une adresse qu'il a changée depuis (rgpd-donnees#1).
    """
    if email.to_address.lower().endswith("@" + ANONYMIZED_DOMAIN):
        return "Adresse anonymisée : message non envoyé."
    if email.body_text in mail.ERASED_BODIES:
        return "Texte du message déjà effacé : message non envoyé."
    if email.kind in mail.TEACHER_KINDS:
        reason = teacher_recipient_reason(email)
        if reason:
            return reason
    if email.kind == mail.TEACHER_EVENT_KIND and email.calendar_text and email.subject.startswith(OUTLOOK_ONLY_SUBJECT):
        return OUTLOOK_ONLY_REASON
    if email.kind == "family_confirm_request":
        # Demande de confirmation par e-mail : inutile si la réservation n'attend plus (confirmée, annulée,
        # expirée) ou si son échéance est passée (le minuteur l'annule à la minute). Une demande prioritaire à
        # confirmer (CLAIM) attend de la même façon.
        booking = email.booking
        if booking is None or booking.status not in Booking.AWAITING_STATUSES or booking.anonymized_at:
            return "Réservation confirmée ou annulée : demande de confirmation non envoyée."
        if booking.confirm_by is not None and booking.confirm_by <= now:
            return "Délai de confirmation dépassé : demande de confirmation non envoyée."
        if email.to_address.lower() != booking.email.lower():
            return mail.ADDRESS_CHANGED_REASON
        if mail.superseded(email):
            return mail.SUPERSEDED_REASON
        return None
    if email.kind in mail.FAMILY_STATE_KINDS or email.kind in mail.FAMILY_CANCELLATION_KINDS:
        return _stale_family_reason(email, now)
    if email.kind == mail.FAMILY_PRIORITY_DEADLINE_KIND:
        # Date limite de remplacement repoussée, ou réponse passée à « Non » par un agent : inutile si le rendez-vous
        # n'est plus remplaçable à l'envoi (réponse corrigée en « Oui », date limite passée…).
        reason = _stale_family_reason(email, now)
        if reason:
            return reason
        state = priority.priority_of(email.booking, now)
        if state is None or not state.replaceable:
            return "Rendez-vous qui ne peut plus être remplacé : message périmé, non envoyé."
        return None
    if email.kind == mail.TEACHER_EVENT_KIND:
        return _stale_teacher_reason(email, now)
    if email.kind != "family_reminder":
        return None
    booking = email.booking
    if booking is None:
        return "Rendez-vous supprimé : rappel annulé."
    if booking.status != Booking.Status.CONFIRMED:
        return "Rendez-vous annulé : rappel non envoyé."
    if booking.starts_at <= now:
        return "Rendez-vous déjà commencé : rappel non envoyé."
    if email.dedupe_key != reminder_key(booking):
        return "Rendez-vous déplacé : rappel périmé non envoyé."
    return None


def _stale_family_reason(email, now):
    """Confirmation, déplacement, nouveau lien ou annulation devenus faux depuis leur mise en file (ou None)."""
    booking = email.booking
    if booking is None:
        return None  # message détaché de tout rendez-vous : rien à comparer
    if booking.anonymized_at:
        return "Rendez-vous effacé : message non envoyé."
    if email.to_address.lower() != booking.email.lower():
        return mail.ADDRESS_CHANGED_REASON
    if mail.superseded(email):
        return mail.SUPERSEDED_REASON
    if email.kind not in mail.FAMILY_CANCELLATION_KINDS:
        if booking.status == Booking.Status.CANCELLED:
            return mail.CANCELLED_BOOKING_REASON
        if booking.starts_at <= now:
            return "Rendez-vous déjà commencé : message périmé, non envoyé."
    return None


TEACHER_LEFT_REASON = (
    "Compte Professeur désactivé (départ du professeur) : message non envoyé. Si le professeur reprend ses "
    "rendez-vous, réactivez son compte."
)
TEACHER_ADDRESS_CHANGED_REASON = (
    "Adresse de notification du professeur modifiée ou retirée depuis : message non envoyé à l'ancienne adresse."
)
TEACHER_GONE_REASON = "Professeur supprimé depuis : message non envoyé."


def teacher_recipient_reason(email):
    """Motif pour lequel un message à un professeur ne doit plus partir à son adresse, ou None.

    Relecture de rgpd-donnees#1 : la règle « rien ne part vers une adresse hors des domaines autorisés, ni après le
    départ du professeur » n'était contrôlée qu'à la mise en file. Un message en file avant le réglage des domaines
    ou avant la désactivation du compte Professeur (panne, puis « Renvoyer » ou « Tout renvoyer ») partait quand même.
    Elle est revérifiée ici, à l'envoi, avec l'adresse actuelle du professeur (adresse changée depuis : non envoyé à
    l'ancienne, comme pour une famille).
    """
    teacher_id = mail.teacher_recipient(email)
    if teacher_id is None:
        return None
    teacher = Teacher.objects.filter(pk=teacher_id).first()
    if teacher is None:
        return TEACHER_GONE_REASON
    if mail.teacher_has_left(teacher):
        return TEACHER_LEFT_REASON
    domains = mail.notification_domains()
    if not mail.domain_allowed(email.to_address, domains):
        return (
            f"Adresse du professeur hors des domaines autorisés ({mail.domains_label(domains)}) : message non envoyé. "
            "Enregistrez une adresse autorisée sur sa fiche pour qu'il reçoive les prochains e-mails."
        )
    if (teacher.notification_email or "").lower() != email.to_address.lower():
        return TEACHER_ADDRESS_CHANGED_REASON
    return None


def _stale_teacher_reason(email, now):
    """Notification au professeur devenue fausse depuis sa mise en file (ou None).

    Relecture de bugs-fonctionnels#1 : une annulation en masse ou une annulation par le professeur lui-même
    n'envoient pas d'e-mail rattaché au rendez-vous qui remplace l'annonce ; un « Nouveau rendez-vous » resté
    en file pendant une panne (ou remis en file par « Renvoyer ») partait après l'annulation. L'annonce d'un rendez-vous
    ou de son horaire (mail.TEACHER_SCHEDULE_EVENTS) ne part donc pas si le rendez-vous est annulé, effacé, parti chez
    un collègue ou déjà commencé ; une annulation et un retrait de l'agenda restent vrais et partent.
    """
    booking = email.booking
    if booking is None:
        return None  # message détaché de tout rendez-vous : rien à comparer
    if booking.anonymized_at:
        return "Rendez-vous effacé : message non envoyé."
    if mail.superseded(email):
        return mail.SUPERSEDED_REASON
    event, teacher_id = mail.teacher_event(email)
    if event not in mail.TEACHER_SCHEDULE_EVENTS:
        return None
    if booking.status == Booking.Status.CANCELLED:
        return mail.CANCELLED_BOOKING_REASON
    if teacher_id is not None and booking.teacher_id != teacher_id:
        return "Rendez-vous déplacé depuis dans l'agenda d'un autre professeur : message périmé, non envoyé."
    if booking.starts_at <= now:
        return "Rendez-vous déjà commencé : message périmé, non envoyé."
    return None


def describe_error(exc):
    """Texte court décrivant une panne d'envoi, sans adresse e-mail.

    Les serveurs SMTP recopient souvent l'adresse du destinataire dans leur
    message d'erreur (« 550 <nom@exemple.fr> : adresse inconnue »). Cette
    adresse est une donnée personnelle : on la remplace avant d'enregistrer
    l'erreur en base, où elle serait conservée et affichée.
    """
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        codes = sorted({str(code) for code, _ in exc.recipients.values()})
        return f"Destinataire refusé par le serveur de messagerie (code {', '.join(codes)})."
    if isinstance(exc, smtplib.SMTPResponseException):
        detail = exc.smtp_error
        if isinstance(detail, bytes):
            detail = detail.decode("utf-8", errors="replace")
        text = f"{exc.smtp_code} {detail}"
    else:
        text = str(exc)
    text = " ".join(EMAIL_PATTERN.sub("[adresse]", text).split())
    return f"{type(exc).__name__} : {text}"[:500]


def send_pending_emails(*, limit=None, dry_run=False, now=None):
    """Envoie les messages « en attente » dont l'échéance est arrivée.

    Séquence sûre, message par message :

    1. Réservation (courte transaction) : le message est verrouillé
       (FOR UPDATE SKIP LOCKED), son nombre de tentatives passe à +1 et son
       échéance est repoussée de 10 minutes.
    2. Envoi par SMTP, hors transaction.
    3. Enregistrement du résultat : « envoyé », ou nouvelle échéance en cas
       d'échec.

    Pourquoi enregistrer la tentative AVANT d'envoyer ? Si le serveur s'arrête
    brutalement entre l'envoi et l'enregistrement du résultat, le message reste
    « en attente » avec une échéance à +10 minutes : il sera renvoyé. Au pire, la
    famille reçoit un doublon ; elle ne perd jamais un message. Enregistrer le
    résultat avant l'envoi donnerait l'inverse (message perdu), ce qui est bien
    pire pour une confirmation de rendez-vous.
    """
    report = SendReport(dry_run=dry_run)
    run_start = _now(now)
    if dry_run:
        _preview_send(report, limit, run_start)
        return report

    with advisory_lock(LOCK_SEND) as acquired:
        if not acquired:
            report.locked = True
            logger.warning("send_emails : un autre envoi est en cours, cette exécution ne fait rien.")
            return report
        handled = 0
        deadline = _monotonic() + send_budget().total_seconds()
        # `run_start` sert de seuil d'échéance pendant toute l'exécution : un message qui vient d'être traité
        # (échéance repoussée) ne peut donc pas être repris dans la même exécution.
        while limit is None or handled < limit:
            if _monotonic() >= deadline:
                report.stopped = "budget"  # le reste partira à l'exécution suivante (dans une minute)
                break
            size = batch_size() if limit is None else min(batch_size(), limit - handled)
            to_send, cancelled = _claim_batch(size, run_start)
            handled += len(to_send) + len(cancelled)
            report.cancelled += len(cancelled)
            if not to_send and not cancelled:
                break
            if to_send and not _send_batch(to_send, report, now, deadline):
                break  # relais injoignable, délai dépassé ou budget épuisé : inutile d'insister avec le lot suivant
        if report.stopped:
            logger.warning(
                "send_emails : envoi arrêté (%s), %s message(s) remis en file pour l'exécution suivante.",
                {
                    "timeout": "le relais n'a pas répondu dans le délai",
                    "refusals": "le relais refuse tous les messages, vérifiez son réglage",
                }.get(report.stopped, "durée maximale atteinte"),
                report.released,
            )
    _log_activity(
        "send_emails",
        {
            "envoyé(s)": report.sent,
            "en attente d'un nouvel essai": report.retry,
            "en échec": report.failed,
            "annulé(s)": report.cancelled,
            "remis en file sans essai": report.released,
        },
    )
    return report


def _preview_send(report, limit, now):
    """Mode essai : compte ce qui partirait, sans rien envoyer ni modifier."""
    due = (
        OutboundEmail.objects.select_related("booking")
        .filter(status=OutboundEmail.Status.PENDING, next_attempt_at__lte=now)
        .order_by("next_attempt_at", "id")
    )
    if limit is not None:
        due = due[:limit]
    for email in due:
        if skip_reason(email, now):
            report.cancelled += 1
        else:
            report.sent += 1


def _claim_batch(size, now):
    """Réserve jusqu'à `size` messages. Renvoie (messages à envoyer, messages annulés)."""
    to_send, cancelled = [], []
    with transaction.atomic():
        # SKIP LOCKED : une ligne déjà verrouillée par un autre processus est ignorée au lieu de nous bloquer.
        # of=("self",) : on ne verrouille que la file, pas le rendez-vous lié (jointure facultative).
        due = (
            OutboundEmail.objects.select_for_update(skip_locked=True, of=("self",))
            .select_related("booking")
            .filter(status=OutboundEmail.Status.PENDING, next_attempt_at__lte=now)
            .order_by("next_attempt_at", "id")[:size]
        )
        for email in due:
            reason = skip_reason(email, now)
            if reason:
                email.status = OutboundEmail.Status.CANCELLED
                email.last_error = reason
                # Jamais envoyé : son texte (données personnelles, lien personnel) n'a plus à être gardé.
                email.body_text = mail.CANCELLED_BODY
                email.calendar_text = ""
                cancelled.append(email)
            else:
                email.attempts += 1
                email.next_attempt_at = now + CLAIM_DELAY
                to_send.append(email)
        OutboundEmail.objects.bulk_update(to_send, ["attempts", "next_attempt_at"])
        OutboundEmail.objects.bulk_update(cancelled, ["status", "last_error", "body_text", "calendar_text"])
    return to_send, cancelled


def _send_batch(emails, report, now, deadline=None):
    """Envoie un lot avec UNE connexion SMTP. Renvoie False s'il faut arrêter l'exécution : serveur injoignable,
    relais qui ne répond plus dans le délai, ou budget de temps épuisé (`deadline`, horloge _monotonic)."""
    smtp = get_connection()
    try:
        smtp.open()
    except Exception as exc:  # toute panne (réseau, TLS, identifiants) est traitée de la même façon
        error = describe_error(exc)
        for email in emails:
            _record_failure(email, error, report, now)
        report.smtp_down = True
        return False
    refused = []  # refus définitifs du lot, enregistrés à la fin (voir _settle_refusals)
    try:
        for index, email in enumerate(emails):
            if deadline is not None and _monotonic() >= deadline:
                # Budget épuisé : les messages restants n'ont pas été tentés, ils repartent tels quels.
                report.stopped = "budget"
                _release(emails[index:], report, now)
                return False
            try:
                message = _message_of(email, smtp)
                if message.send() != 1:
                    raise RuntimeError("Le serveur de messagerie n'a accepté aucun message.")
            except Exception as exc:  # idem : l'échec d'un message ne doit jamais arrêter le lot
                _close_quietly(smtp)  # la connexion est peut-être cassée : la suivante repartira de zéro
                error = describe_error(exc)
                if permanent_refusal(exc):
                    refused.append((email, error))
                    report.refused_in_a_row += 1
                    if report.sent == 0 and report.refused_in_a_row >= MAX_REFUSALS_WITHOUT_SUCCESS:
                        # Rien n'est passé et tout est refusé : réglage du relais probable. Arrêt, sans « en échec ».
                        report.stopped = "refusals"
                        _release(emails[index + 1 :], report, now)
                        return False
                    continue
                if relay_refusal(exc):
                    # Expéditeur ou identification refusés : vaut pour tout le lot. Comme un relais injoignable.
                    _record_failure(email, error, report, now)
                    report.smtp_down = True
                    _release(emails[index + 1 :], report, now)
                    return False
                if is_timeout(exc):
                    # Audit MET-04 : le relais ne répond plus. Insister ferait attendre chaque message jusqu'au délai,
                    # et un message accepté sans réponse à temps serait envoyé une seconde fois. On s'arrête : les
                    # messages suivants, pas encore tentés, repartent tels quels à l'exécution suivante. Le message en
                    # cours a peut-être été remis : son nouvel essai attend plus longtemps.
                    error = (UNCERTAIN_NOTE + error)[:500]  # last_error : 500 caractères au plus
                    _record_failure(email, error, report, now, min_delay=UNCERTAIN_RETRY_MINUTES)
                    report.stopped = "timeout"
                    _release(emails[index + 1 :], report, now)
                    return False
                _record_failure(email, error, report, now)
            else:
                # Le texte contient des données personnelles et parfois un lien secret (lien personnel,
                # invitation, réinitialisation) : une fois le message parti, on ne le garde plus.
                OutboundEmail.objects.filter(pk=email.pk).update(
                    status=OutboundEmail.Status.SENT,
                    sent_at=_now(now),
                    last_error="",
                    body_text=SENT_BODY,
                    calendar_text="",
                )
                report.sent += 1
                report.refused_in_a_row = 0
    finally:
        _close_quietly(smtp)
        _settle_refusals(refused, report, now)
    return True


# Phrase que les versions 0.6.0 à 0.7.0-rc1 ajoutaient à l'avis d'un professeur quand une invitation d'agenda y était
# jointe (« Pour votre agenda Outlook : une invitation est jointe à ce message. Elle place… »). Un avis mis en file
# avant la mise à jour part sans pièce jointe : la phrase qui l'annonçait est retirée au moment de l'envoi.
RETIRED_CALENDAR_SENTENCE = re.compile(
    r"\nPour votre agenda Outlook[ \u00a0\u202f]?: une (?:invitation|annulation) est jointe à ce message\.[^\n]*\n"
)


def body_to_send(email):
    """Texte envoyé : celui de la file, sans la phrase qui annonçait une invitation d'agenda jointe (voir plus haut)."""
    if email.kind == mail.TEACHER_EVENT_KIND:
        return RETIRED_CALENDAR_SENTENCE.sub("", email.body_text)
    return email.body_text


def _message_of(email, smtp):
    """Message à envoyer : texte seul.

    Aucune invitation d'agenda n'est jointe, même si `calendar_text` en contient une (message mis en file avant la
    version 0.7.0-rc2, qui a retiré le lien avec Outlook) : elle est effacée avec le texte à l'envoi, et la phrase du
    texte qui l'annonçait est retirée (`body_to_send`).
    """
    return EmailMessage(
        subject=email.subject,
        body=body_to_send(email),
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[email.to_address],
        # Indique aux robots de réponse automatique (absence du bureau…) de ne pas répondre.
        headers={"Auto-Submitted": "auto-generated"},
        connection=smtp,
    )


def _close_quietly(smtp):
    try:
        smtp.close()
    except Exception:  # la connexion est déjà en difficulté : on la referme sans s'en préoccuper
        logger.debug("Fermeture de la connexion SMTP impossible.", exc_info=True)


def _release(emails, report, now):
    """Rend à la file des messages réservés mais pas tentés : la tentative comptée par _claim_batch est retirée et ils
    sont dus tout de suite (exécution suivante)."""
    for email in emails:
        OutboundEmail.objects.filter(pk=email.pk, status=OutboundEmail.Status.PENDING).update(
            attempts=F("attempts") - 1, next_attempt_at=_now(now)
        )
    report.released += len(emails)


def _settle_refusals(refused, report, now):
    """Refus définitifs du lot : « en échec » si le relais a accepté au moins un message dans l'exécution (le refus
    vise donc bien ces messages) ; sinon échec temporaire, réessayé comme avant (le relais refuse peut-être tout)."""
    for email, error in refused:
        if report.sent:
            _record_permanent_failure(email, error, report)
        else:
            _record_failure(email, error, report, now)


def _record_permanent_failure(email, error, report):
    """Refus définitif (5xx) : le message passe tout de suite « en échec » (un administrateur peut le renvoyer après
    correction, par exemple de l'adresse)."""
    OutboundEmail.objects.filter(pk=email.pk, status=OutboundEmail.Status.PENDING).update(
        status=OutboundEmail.Status.FAILED, last_error=error
    )
    report.failed += 1
    logger.error("E-mail %s (%s) refusé définitivement par le relais : en échec.", email.pk, email.kind)
    log_event("email_failed", email_id=email.pk, mail_kind=email.kind, attempts=email.attempts, permanent=True)


def _record_failure(email, error, report, now, min_delay=0):
    """Enregistre un échec : nouvelle échéance, ou abandon définitif après MAX_ATTEMPTS tentatives."""
    # Un message annulé pendant son envoi (remplacé par un plus récent, annulé par un administrateur) reste annulé :
    # son texte est effacé, il ne doit jamais redevenir « en échec » (donc « à renvoyer »).
    still_pending = OutboundEmail.objects.filter(pk=email.pk, status=OutboundEmail.Status.PENDING)
    if email.attempts >= MAX_ATTEMPTS:
        still_pending.update(status=OutboundEmail.Status.FAILED, last_error=error)
        report.failed += 1
        logger.error("E-mail %s (%s) en échec après %s tentatives.", email.pk, email.kind, email.attempts)
        log_event("email_failed", email_id=email.pk, mail_kind=email.kind, attempts=email.attempts)
        return
    delay = max(RETRY_DELAYS_MINUTES[min(email.attempts, len(RETRY_DELAYS_MINUTES)) - 1], min_delay)
    still_pending.update(next_attempt_at=_now(now) + dt.timedelta(minutes=delay), last_error=error)
    report.retry += 1
    logger.warning(
        "E-mail %s (%s) : tentative %s ratée, toujours en attente, nouvel essai dans %s min.",
        email.pk,
        email.kind,
        email.attempts,
        delay,
    )


# ---------------------------------------------------------------------------
# 2. Rappels aux familles
# ---------------------------------------------------------------------------


@dataclass
class ReminderReport:
    queued: int = 0  # rappels mis en file
    already_queued: int = 0  # rendez-vous qui ont déjà leur rappel (ou dont il a été annulé)
    too_late: int = 0  # rendez-vous réservés ou déplacés trop près de l'échéance : pas de rappel
    disabled: bool = False  # SiteSettings.reminder_hours = 0
    locked: bool = False
    dry_run: bool = False


def queue_reminders(*, dry_run=False, now=None):
    """Met en file un rappel pour chaque rendez-vous confirmé qui commence dans les `reminder_hours` heures.

    Pas de rappel rétroactif. Un rappel n'a de sens que si la famille a réservé
    longtemps à l'avance. Le « moment du rappel » d'un rendez-vous est
    (début − reminder_hours). Si le rendez-vous a été créé, ou déplacé, APRÈS
    ce moment, la famille vient de recevoir l'e-mail de confirmation ou de
    déplacement : lui envoyer aussitôt un rappel serait redondant. On compare
    donc l'instant de la dernière modification d'horaire (création, dernier
    événement « Déplacement » de l'historique, ou confirmation par e-mail) au
    moment du rappel.

    Un rendez-vous déplacé change d'horaire donc de clé de déduplication : un
    nouveau rappel est possible pour le nouvel horaire (le service de
    déplacement a déjà annulé le rappel en attente de l'ancien horaire).
    """
    report = ReminderReport(dry_run=dry_run)
    site = SiteSettings.load()
    if site.reminder_hours <= 0:
        report.disabled = True
        return report
    now = _now(now)
    lead = dt.timedelta(hours=site.reminder_hours)

    with advisory_lock(LOCK_QUEUE, enabled=not dry_run) as acquired:
        if not acquired:
            report.locked = True
            logger.warning("schedule_reminders : une autre mise en file est en cours, rien à faire.")
            return report
        with dry_run_guard(dry_run):
            # `last_move` : date du dernier déplacement (vide si le rendez-vous n'a jamais été déplacé).
            candidates = list(
                Booking.objects.select_related("teacher")
                .filter(
                    status=Booking.Status.CONFIRMED,
                    anonymized_at__isnull=True,
                    starts_at__gt=now,
                    starts_at__lte=now + lead,
                )
                .annotate(last_move=Max("events__at", filter=Q(events__action=BookingEvent.Action.MOVED)))
                .order_by("starts_at", "pk")
            )
            keys = {booking.pk: reminder_key(booking) for booking in candidates}
            known = set(
                OutboundEmail.objects.filter(dedupe_key__in=list(keys.values())).values_list("dedupe_key", flat=True)
            )
            for booking in candidates:
                if keys[booking.pk] in known:
                    report.already_queued += 1
                    continue
                # La confirmation par e-mail compte aussi : une réservation confirmée après le moment du rappel
                # vient de recevoir l'e-mail de confirmation (audit bugs-fonctionnels#8).
                last_schedule_change = max(filter(None, [booking.created_at, booking.last_move, booking.confirmed_at]))
                if last_schedule_change > booking.starts_at - lead:
                    report.too_late += 1
                    continue
                with transaction.atomic():
                    # Un lien révoqué par un agent n'est JAMAIS recréé par le rappel : sans lien actif, le
                    # message renvoie vers le conservatoire (la révocation reste durable).
                    token = tokens.reminder_token(booking)
                    link = tokens.link_url(token) if token else ""
                    # `can_change` : la famille peut-elle encore déplacer ou annuler en ligne ? Le gabarit
                    # peut l'utiliser pour ne pas inviter à annuler quand le délai limite est dépassé.
                    context = mail.booking_context(booking, link=link, can_change=family_can_change(booking, now, site))
                    queued = mail.enqueue("family_reminder", booking.email, context, keys[booking.pk], booking=booking)
                if queued is not None:
                    report.queued += 1
    _log_activity("schedule_reminders", {"rappel(s) mis en file": report.queued})
    return report


# ---------------------------------------------------------------------------
# 3. Récapitulatif quotidien des professeurs
# ---------------------------------------------------------------------------

DIGEST_KIND = "teacher_digest"
DIGEST_WINDOW = dt.timedelta(hours=24)
# À la place du nom d'un élève dont la famille a demandé l'effacement des données.
ERASED_STUDENT_LABEL = "élève (données effacées à la demande de la famille)"


@dataclass
class DigestLine:
    """Un rendez-vous du jour ou du lendemain."""

    time: str
    student: str
    instrument: str


@dataclass
class DigestChange:
    """Une réservation, un déplacement ou une annulation récents."""

    label: str
    detail: str
    student: str
    instrument: str


@dataclass
class DigestReport:
    queued: int = 0  # récapitulatifs mis en file
    nothing_to_say: int = 0  # professeurs sans rien à signaler
    too_early: int = 0  # heure du récapitulatif pas encore atteinte
    already_done: int = 0  # récapitulatif déjà mis en file aujourd'hui
    locked: bool = False
    dry_run: bool = False


def digest_key(teacher, day):
    return f"digest:{teacher.pk}:{day.isoformat()}"


def queue_digests(*, dry_run=False, now=None):
    """Met en file le récapitulatif quotidien des professeurs qui l'ont demandé.

    Pour chaque professeur actif, avec une adresse de notification et
    « récapitulatif quotidien » coché : dès que l'heure locale (Paris) atteint
    l'heure choisie, on prépare UN message pour la journée. La clé
    `digest:<id>:<date locale>` interdit un second message le même jour.

    S'il n'y a rien à dire, rien n'est mis en file ; la vérification est refaite
    à chaque passage jusqu'à la fin de la journée, donc un récapitulatif part
    dès qu'une nouveauté apparaît (jamais avant l'heure choisie, au plus un par jour).
    """
    report = DigestReport(dry_run=dry_run)
    now = _now(now)
    local_now = timeutils.to_local(now)
    today = local_now.date()
    with advisory_lock(LOCK_QUEUE, enabled=not dry_run) as acquired:
        if not acquired:
            report.locked = True
            logger.warning("send_digests : une autre mise en file est en cours, rien à faire.")
            return report
        teachers = (
            Teacher.objects.filter(active=True, notify_daily_digest=True).exclude(notification_email="").order_by("pk")
        )
        with dry_run_guard(dry_run):
            site = SiteSettings.load()
            for teacher in teachers:
                if local_now.hour < teacher.digest_hour:
                    report.too_early += 1
                    continue
                key = digest_key(teacher, today)
                if OutboundEmail.objects.filter(dedupe_key=key).exists():
                    report.already_done += 1
                    continue
                # Adresse hors des domaines autorisés, ou professeur parti (comptes désactivés) : rien ne part.
                address = mail.teacher_address(teacher, site)
                if not address:
                    report.nothing_to_say += 1
                    continue
                context = _digest_context(teacher, site, now, today)
                if not (context["today_lines"] or context["tomorrow_lines"] or context["changes"]):
                    report.nothing_to_say += 1
                    continue
                if mail.enqueue(DIGEST_KIND, address, context, key) is not None:
                    report.queued += 1
    _log_activity("send_digests", {"récapitulatif(s) mis en file": report.queued})
    return report


def _digest_context(teacher, site, now, today):
    """Données du récapitulatif d'un professeur. Jamais d'e-mail ni de téléphone d'élève."""
    tomorrow = today + dt.timedelta(days=1)
    start_today, _ = timeutils.day_bounds(today)
    _, end_tomorrow = timeutils.day_bounds(tomorrow)
    bookings = list(
        Booking.objects.filter(teacher=teacher, starts_at__gte=start_today, starts_at__lt=end_tomorrow)
        # Une réservation en attente de confirmation par e-mail n'est pas encore annoncée au professeur (ni une
        # demande prioritaire à confirmer).
        .exclude(status__in=[Booking.Status.CANCELLED, *Booking.AWAITING_STATUSES])
        .order_by("starts_at", "pk")
    )

    def lines_of(day):
        return [
            DigestLine(timeutils.format_time(b.starts_at), b.student_name, b.instrument)
            for b in bookings
            if timeutils.to_local(b.starts_at).date() == day
        ]

    return {
        "site": site,
        "site_url": settings.RESCO_SITE_URL,
        "teacher": teacher,
        "today_label": timeutils.format_day(today),
        "tomorrow_label": timeutils.format_day(tomorrow),
        "today_lines": lines_of(today),
        "tomorrow_lines": lines_of(tomorrow),
        "changes": _recent_changes(teacher, now),
    }


def _recent_changes(teacher, now):
    """Réservations, déplacements et annulations récents concernant ce professeur.

    La fenêtre court depuis le dernier récapitulatif envoyé à ce professeur (au plus 24 h en arrière) :
    une nouveauté n'apparaît ainsi jamais dans deux récapitulatifs de suite, et aucune n'est oubliée.
    """
    since = now - DIGEST_WINDOW
    previous = (
        OutboundEmail.objects.filter(kind=DIGEST_KIND, dedupe_key__startswith=f"digest:{teacher.pk}:")
        .exclude(status=OutboundEmail.Status.CANCELLED)
        .order_by("-created_at")
        .values_list("created_at", flat=True)
        .first()
    )
    if previous is not None and previous > since:
        since = min(previous, now)

    actions = [
        BookingEvent.Action.CREATED,
        BookingEvent.Action.MOVED,
        BookingEvent.Action.CANCELLED,
        BookingEvent.Action.CONFIRMED,
    ]
    events = (
        BookingEvent.objects.select_related("booking", "booking__teacher")
        .filter(at__gt=since, at__lte=now, action__in=actions)
        # Rendez-vous anonymisé : seule son annulation est dite (effacement à la demande de la famille, audit
        # bugs-fonctionnels#4), sans le nom de l'élève.
        .filter(Q(booking__anonymized_at__isnull=True) | Q(action=BookingEvent.Action.CANCELLED))
        # Confirmation par e-mail : une réservation jamais confirmée n'a jamais été annoncée au professeur (rien à
        # dire de sa création, de son déplacement ni de son annulation) ; pour une réservation confirmée, la
        # « nouvelle réservation » est sa confirmation, pas sa création.
        .exclude(booking__confirm_by__isnull=False, booking__confirmed_at__isnull=True)
        .exclude(action=BookingEvent.Action.CREATED, booking__confirm_by__isnull=False)
        .exclude(action=BookingEvent.Action.MOVED, booking__confirmed_at__gt=F("at"))
        # Un déplacement vers un AUTRE professeur concerne aussi celui qui perd le rendez-vous.
        .filter(
            Q(booking__teacher=teacher)
            | Q(action=BookingEvent.Action.MOVED, changes__avant__teacher=teacher.display_name)
        )
        .order_by("at", "id")
    )
    changes = []
    for event in events:
        booking = event.booking
        if event.action == BookingEvent.Action.CREATED:
            label = "Nouvelle réservation"
            detail = _when(event.changes.get("starts_at") or booking.starts_at)
        elif event.action == BookingEvent.Action.CONFIRMED:
            label = "Nouvelle réservation"
            detail = _when(booking.starts_at)
        elif event.action == BookingEvent.Action.CANCELLED:
            label = "Annulation"
            detail = _when(booking.starts_at)
        else:
            label = "Déplacement"
            before = _when((event.changes.get("avant") or {}).get("starts_at"))
            if booking.teacher_id != teacher.pk:
                detail = f"du {before} vers un autre professeur"
            else:
                after = _when((event.changes.get("après") or {}).get("starts_at") or booking.starts_at)
                detail = f"du {before} au {after}"
        if booking.anonymized_at:
            changes.append(DigestChange(label, detail, ERASED_STUDENT_LABEL, booking.instrument))
        else:
            changes.append(DigestChange(label, detail, booking.student_name, booking.instrument))
    return changes


def _when(value):
    """« mardi 20 octobre à 14:00 » à partir d'un datetime ou d'un texte ISO 8601 ('' si illisible)."""
    if isinstance(value, str):
        try:
            value = dt.datetime.fromisoformat(value)
        except ValueError:
            return ""
    if not isinstance(value, dt.datetime) or value.tzinfo is None:
        return ""
    local = timeutils.to_local(value)
    return f"{timeutils.format_day(local.date(), with_year=False)} à {timeutils.format_time(value)}"


# ---------------------------------------------------------------------------
# 4. Conservation des données (RGPD)
# ---------------------------------------------------------------------------

ANONYMIZED_NAME = "Anonymisé"
ERASED = "[effacé]"
OLD_MAIL_DAYS = 90  # messages envoyés, annulés ou en échec : supprimés après ce délai
# Réservations en ligne jamais confirmées par e-mail puis annulées (délai dépassé, ou annulées par un agent) :
# anonymisées après ce délai, sans attendre la durée de conservation générale. L'adresse n'a jamais été vérifiée
# (robot, faute de frappe, adresse d'un tiers) : on ne la garde que le temps de repérer un abus et, au besoin, de
# la bloquer (EF-24).
UNCONFIRMED_RETENTION_DAYS = 30
RATE_LIMIT_DAYS = 2  # compteurs de limitation de débit

# Dans l'historique d'un rendez-vous, seules ces rubriques sont conservées telles quelles : ce sont des
# informations de planning (professeur, horaires, instrument, classe, statuts), sans personne identifiable.
# TOUT le reste (nom, prénom, e-mail, téléphone, motif libre, et toute rubrique ajoutée plus tard) est effacé :
# par défaut on efface, on ne conserve que ce qui est connu comme sans risque.
SAFE_CHANGE_KEYS = frozenset(
    {"teacher", "starts_at", "ends_at", "avant", "après", "conservation_mois"}
)


UNKNOWN_VALUE = "Non précisé"
# Texte d'un message parti (défini dans core.services.mail, nom gardé ici pour les appels existants).
SENT_BODY = mail.ERASED_BODY


@dataclass
class PurgeReport:
    bookings: int = 0  # rendez-vous anonymisés
    events: int = 0  # lignes d'historique dont les valeurs personnelles ont été effacées
    links: int = 0  # liens personnels supprimés
    family_emails: int = 0  # e-mails liés à ces rendez-vous, supprimés
    security_events: int = 0  # entrées du journal de sécurité supprimées
    rate_limits: int = 0  # compteurs de limitation de débit supprimés
    challenges: int = 0  # défis anti-robot expirés supprimés
    old_emails: int = 0  # anciens e-mails de la file supprimés
    access_logs: int = 0  # entrées du journal des consultations supprimées (core/access_log.py)
    blocked_addresses: int = 0  # adresses de la liste de blocage retirées après leur durée de conservation
    personal_slots: int = 0  # créneaux personnels de l'agenda supprimés (terminés depuis la durée de conservation)
    references: list = field(default_factory=list)  # références des rendez-vous anonymisés (option --verbose)
    # Effacement à la demande seulement (erase_personal_data) :
    cancelled: int = 0  # rendez-vous à venir annulés avant l'anonymisation
    notices: int = 0  # e-mails « rendez-vous annulés » mis en file pour la famille
    teacher_notices: int = 0  # e-mails « rendez-vous annulés à la demande de la famille » pour les professeurs
    blocked_entries: int = 0  # entrées de la liste de blocage retirées
    bulk_criteria: int = 0  # annulations en masse dont le critère « adresse » a été effacé
    locked: bool = False
    dry_run: bool = False

    def counters(self):
        """Chiffres de l'exécution (sans données personnelles), pour le journal de sécurité."""
        return {
            "bookings": self.bookings,
            "events": self.events,
            "links": self.links,
            "family_emails": self.family_emails,
            "security_events": self.security_events,
            "rate_limits": self.rate_limits,
            "challenges": self.challenges,
            "old_emails": self.old_emails,
            "access_logs": self.access_logs,
            "blocked_addresses": self.blocked_addresses,
            "personal_slots": self.personal_slots,
        }


def months_before(moment, months):
    """Le même instant, `months` mois plus tôt (calendrier de Paris ; 31 mars − 1 mois = 28 ou 29 février)."""
    local = timeutils.to_local(moment)
    index = local.year * 12 + (local.month - 1) - months
    year, month = divmod(index, 12)
    month += 1
    day = min(local.day, calendar.monthrange(year, month)[1])
    return local.replace(year=year, month=month, day=day)


# Heure de la purge de nuit (deploy/systemd/resco-purge.timer : OnCalendar 03:15, plus un délai aléatoire de
# 15 minutes au plus). Sert seulement à annoncer la date d'un retrait automatique (blocklist_removal_day).
PURGE_TIME = dt.time(3, 15)


def blocklist_removal_day(created_at, months):
    """Jour (calendrier de Paris) où la purge de nuit retire une adresse de la liste de blocage ajoutée à `created_at`.

    Même calcul que purge_old_data : la purge d'un jour retire les adresses ajoutées avant
    months_before(heure de la purge, months). C'est donc le premier jour dont la purge de 03 h 15 dépasse la date
    d'ajout : souvent le lendemain du même jour, `months` mois plus tard (adresse ajoutée dans la journée), et le
    1er du mois suivant quand le mois d'arrivée est plus court (ajout un 31). Une adresse ajoutée entre 03 h 15 et
    03 h 30 peut partir un jour plus tard que la date annoncée, selon le délai aléatoire de la purge.
    """
    return purge_day(created_at, months)


def anonymization_day(booking, months):
    """Jour (calendrier de Paris) où la purge de nuit anonymise ce rendez-vous, s'il l'est par la durée de
    conservation : `months` mois après sa fin (_anonymize_old_bookings), même calcul que blocklist_removal_day.

    Une réservation jamais confirmée puis annulée l'est plus tôt (_anonymize_unconfirmed_bookings) : la date donnée
    ici est donc la plus tardive possible.
    """
    return purge_day(booking.ends_at, months)


def purge_day(moment, months):
    """Premier jour dont la purge de nuit (PURGE_TIME) a lieu plus de `months` mois après `moment`.

    Calcul détaillé : voir blocklist_removal_day.
    """
    local = timeutils.to_local(moment)
    index = local.year * 12 + (local.month - 1) + months
    year, month = divmod(index, 12)
    day = dt.date(year, month + 1, min(local.day, calendar.monthrange(year, month + 1)[1])) - dt.timedelta(days=1)
    for _ in range(10):  # au plus 4 jours d'écart (fin de mois, changement d'heure) : la boucle s'arrête avant
        if moment < months_before(timeutils.aware(day, PURGE_TIME), months):
            return day
        day += dt.timedelta(days=1)
    return day


def redact_changes(value):
    """Copie d'une rubrique d'historique où toute valeur personnelle est remplacée par « [effacé] »."""
    if isinstance(value, dict):
        return {key: redact_changes(item) if key in SAFE_CHANGE_KEYS else _erase(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_changes(item) for item in value]
    return value


def _erase(value):
    if isinstance(value, dict):
        return {key: _erase(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_erase(item) for item in value]
    return ERASED if value not in ("", None) else value


def purge_old_data(*, dry_run=False, now=None):
    """Applique les durées de conservation validées avec le DPO (EF-20, ENF-06).

    - Les rendez-vous terminés depuis plus de `retention_months` mois sont ANONYMISÉS, pas supprimés : on
      garde l'instrument, la classe, le statut et les dates pour les statistiques, mais plus aucune
      donnée qui identifie l'élève ou sa famille.
    - Les créneaux personnels de l'agenda terminés depuis plus de `retention_months` mois sont SUPPRIMÉS.
    - Le journal de sécurité est supprimé après `log_retention_months` mois.
    - Les compteurs de limitation de débit, les défis anti-robot expirés et les anciens e-mails de la file
      sont supprimés.

    Le traitement peut être relancé à volonté : un rendez-vous déjà anonymisé n'est plus sélectionné.
    """
    report = PurgeReport(dry_run=dry_run)
    now = _now(now)
    site = SiteSettings.load()
    with advisory_lock(LOCK_PURGE, enabled=not dry_run) as acquired:
        if not acquired:
            report.locked = True
            logger.warning("purge_data : une autre purge est en cours, rien à faire.")
            return report
        with dry_run_guard(dry_run):
            _anonymize_old_bookings(report, now, site.retention_months)
            _anonymize_unconfirmed_bookings(report, now, site.retention_months)
            _delete_old_personal_slots(report, now, site.retention_months)
            _delete_old_logs(report, now, site)
        if not dry_run:
            # Sessions expirées : identifiants de session, secrets d'activation de double authentification abandonnés.
            call_command("clearsessions")
            # Trace des sessions d'agents dont la session n'existe plus (limite de sessions simultanées, chantier F).
            StaffSession.purge_closed()
            logger.info("purge_data : %s", report.counters())
            log_event("purge_data", **report.counters())
    return report


def _anonymize_old_bookings(report, now, retention_months):
    cutoff = months_before(now, retention_months)
    ids = list(
        Booking.objects.filter(anonymized_at__isnull=True, ends_at__lt=cutoff)
        .order_by("ends_at", "pk")
        .values_list("pk", flat=True)
    )
    for booking_id in ids:
        # Une transaction par rendez-vous : une erreur sur l'un n'empêche pas d'avoir traité les précédents.
        with transaction.atomic():
            booking = Booking.objects.select_for_update().filter(pk=booking_id, anonymized_at__isnull=True).first()
            if booking is None:  # déjà anonymisé par une exécution concurrente
                continue
            _anonymize_booking(booking, report, now, retention_months)


def _delete_old_personal_slots(report, now, retention_months):
    """Créneaux personnels de l'agenda terminés depuis plus de `retention_months` mois : supprimés.

    Même durée que les rendez-vous anciens (anonymisés au même seuil) : leur titre et leur note sont des textes libres
    d'un agent, qui peuvent citer une personne (« Rendez-vous avec la maman de Léa »). Rien n'en est gardé pour les
    statistiques : ils ne comptent dans aucun rapport.
    """
    report.personal_slots = PersonalSlot.objects.filter(ends_at__lt=months_before(now, retention_months)).delete()[0]


def _anonymize_unconfirmed_bookings(report, now, retention_months):
    """Réservations jamais confirmées et annulées depuis plus de UNCONFIRMED_RETENTION_DAYS jours (voir ce délai)."""
    ids = list(
        Booking.objects.filter(
            anonymized_at__isnull=True,
            status=Booking.Status.CANCELLED,
            confirm_by__isnull=False,
            confirmed_at__isnull=True,
            cancelled_at__lt=now - dt.timedelta(days=UNCONFIRMED_RETENTION_DAYS),
        )
        .order_by("cancelled_at", "pk")
        .values_list("pk", flat=True)
    )
    for booking_id in ids:
        with transaction.atomic():
            booking = Booking.objects.select_for_update().filter(pk=booking_id, anonymized_at__isnull=True).first()
            if booking is None:
                continue
            _anonymize_booking(booking, report, now, retention_months)


def _anonymize_booking(booking, report, now, retention_months):
    booking.student_last_name = ANONYMIZED_NAME
    booking.student_first_name = ANONYMIZED_NAME
    booking.email = f"anonyme-{booking.pk}@{ANONYMIZED_DOMAIN}"
    booking.phone = ""
    # Instrument et classe sont conservés pour les statistiques SEULEMENT s'ils figurent dans les listes
    # officielles : en saisie libre (listes vides), la famille a pu écrire n'importe quoi (un nom, une situation).
    # Même comparaison que partout (core.instruments.comparable_label) : « flute » est gardé si la liste a « Flûte »,
    # y compris un instrument retiré de la liste (supprimé ou renommé depuis). Le libellé gardé est celui du
    # rendez-vous, tel qu'il a été saisi.
    if not has_label(Instrument.objects.all(), booking.instrument):
        booking.instrument = UNKNOWN_VALUE
    if booking.class_name and not has_label(SchoolClass.objects.all(), booking.class_name):
        booking.class_name = ""
    # Le motif d'annulation est un texte libre saisi par un agent : il peut citer l'élève ou sa situation.
    booking.cancellation_reason = ""
    # Réponse à la question d'un créneau prioritaire (« prépare un examen ») : donnée de la famille. Le motif de
    # l'ouverture (texte de l'administration) reste, comme le lien vers le rendez-vous qui l'a remplacé (aucun nom).
    booking.priority_answer = ""
    booking.anonymized_at = now
    booking.version += 1  # un écran resté ouvert chez un agent sera refusé (modification concurrente)
    booking.save(
        update_fields=[
            "student_last_name",
            "student_first_name",
            "email",
            "phone",
            "instrument",
            "class_name",
            "cancellation_reason",
            "priority_answer",
            "anonymized_at",
            "version",
            "updated_at",
        ]
    )
    report.links += PersonalLink.objects.filter(booking=booking).delete()[0]
    report.family_emails += OutboundEmail.objects.filter(booking=booking).delete()[0]
    # Demandes envoyées depuis le lien personnel (core/services/family_requests.py) : leurs précisions sont un texte
    # libre de la famille. Le reçu de l'extrait ou de l'effacement reste la preuve du traitement.
    FamilyRequest.objects.filter(booking=booking).delete()
    # Récapitulatifs du professeur : ils citent le nom de l'élève. Ceux encore en attente sont annulés ; le texte
    # de tous les autres (en échec, ou annulés avant cette règle) est effacé, quel que soit leur état (audit
    # rgpd-donnees#2). Ceux déjà envoyés ont vu leur texte effacé à l'envoi (SENT_BODY).
    digests = OutboundEmail.objects.filter(kind=DIGEST_KIND, dedupe_key__startswith=f"digest:{booking.teacher_id}:")
    mail.cancel(digests.filter(status=OutboundEmail.Status.PENDING))
    digests.exclude(status=OutboundEmail.Status.PENDING).exclude(body_text__in=mail.ERASED_BODIES).update(
        body_text=mail.CANCELLED_BODY
    )

    changed = []
    for event in BookingEvent.objects.filter(booking=booking):
        cleaned = redact_changes(event.changes)
        if cleaned != event.changes:
            event.changes = cleaned
            changed.append(event)
    BookingEvent.objects.bulk_update(changed, ["changes"])
    report.events += len(changed)

    record_event(
        booking,
        Actor.system("Purge automatique"),
        BookingEvent.Action.ANONYMIZED,
        {"conservation_mois": retention_months},
    )
    report.bookings += 1
    report.references.append(booking.reference)


class ErasureError(Exception):
    """Effacement refusé (rien n'est modifié)."""


def erasure_queryset(*, reference=None, email=None):
    """Rendez-vous visés par un effacement : par référence (un seul) ou par adresse e-mail (toute la famille).

    Seule définition de la sélection : la commande, la page d'aperçu de l'administration et l'exécution
    l'utilisent toutes (aucune duplication). Les rendez-vous déjà anonymisés ne sont jamais sélectionnés.
    """
    queryset = Booking.objects.filter(anonymized_at__isnull=True)
    if reference:
        return queryset.filter(reference=reference.strip().upper())
    # Forme ENREGISTRÉE de l'adresse (minuscules, Unicode normalisé, domaine accentué en ASCII), comme à la réservation
    # et à la correction par un agent ; la simple mise en minuscules reste acceptée pour une adresse enregistrée
    # autrement par une ancienne version (audit rgpd-donnees#7 : « jean@café.fr » n'était pas trouvé).
    lowered = (email or "").strip().lower()
    return queryset.filter(email__in={blocklist.normalize_email(email), lowered})


# E-mail envoyé à la famille quand l'effacement annule ses rendez-vous à venir (option `notify_family`).
# Il n'est lié à aucun rendez-vous (ceux-ci vont être anonymisés) et la purge nocturne le supprime dès qu'il
# n'est plus en attente (`_delete_old_logs`) : l'adresse ne survit pas à l'effacement plus que nécessaire.
ERASURE_NOTICE_KIND = "family_erasure"
# Rendez-vous « à venir » pour l'effacement : confirmé, en attente de confirmation par e-mail (EF-27) ou demande
# prioritaire à confirmer. Tous sont annulés avant l'anonymisation, et seulement si l'administrateur l'a choisi
# (`cancel_future`). Un seul ensemble pour le garde-fou, la boucle d'effacement et l'aperçu de l'administration
# (administration.privacy) : une demande prioritaire oubliée de l'aperçu serait annulée sans avoir été annoncée.
ERASURE_UPCOMING_STATUSES = (*Booking.UPCOMING_STATUSES, Booking.Status.CLAIM)


def erase_personal_data(
    *,
    reference=None,
    email=None,
    cancel_future=False,
    notify_family=False,
    remove_blocklist=False,
    request=None,
    request_number="",
    expected_references=None,
    now=None,
):
    """Droit à l'effacement (RGPD art. 17) : anonymise tout de suite, sans attendre l'échéance de conservation.

    On désigne les rendez-vous soit par leur référence, soit par l'adresse e-mail de contact (toutes les
    réservations de la famille). Un rendez-vous encore à venir n'est effacé que si `cancel_future` est
    vrai : il est alors annulé avant l'anonymisation, SANS e-mail par défaut (l'adresse va disparaître), ou avec
    un seul e-mail récapitulatif si `notify_family` est vrai (page de l'administration).
    `remove_blocklist` (recherche par adresse seulement) : retire aussi l'adresse de la liste de blocage (EF-24).
    `request` et `request_number` (page de l'administration) : auteur et numéro de la demande, pour le journal.
    `expected_references` (page de l'administration) : les rendez-vous montrés à l'aperçu ; si la sélection
    verrouillée en diffère (réservation faite entre-temps), rien n'est effacé (ErasureError).
    Renvoie un PurgeReport. Aucune donnée personnelle n'est écrite dans le journal.
    """
    if bool(reference) == bool(email):
        raise ErasureError("Indiquez soit une référence de rendez-vous, soit une adresse e-mail.")
    now = _now(now)
    site = SiteSettings.load()
    selection = erasure_queryset(reference=reference, email=email)
    ids = list(selection.order_by("starts_at", "pk").values_list("pk", flat=True))
    if not ids:
        raise ErasureError("Aucun rendez-vous à effacer pour cette demande (déjà anonymisé ou inconnu).")
    upcoming = list(
        Booking.objects.filter(pk__in=ids, status__in=ERASURE_UPCOMING_STATUSES, ends_at__gt=now).values_list(
            "reference", flat=True
        )
    )
    if upcoming and not cancel_future:
        raise ErasureError(
            "Rendez-vous encore à venir (%s). Relancez avec l'option d'annulation pour les annuler sans e-mail "
            "puis effacer les données." % ", ".join(upcoming)
        )
    report = PurgeReport()
    with transaction.atomic():
        # Ordre des verrous de l'application : PROFESSEURS (par identifiant) puis RENDEZ-VOUS (par identifiant).
        # Verrouiller les rendez-vous un à un par date pourrait interbloquer avec une annulation en masse.
        teacher_ids = Booking.objects.filter(pk__in=ids).values_list("teacher_id", flat=True).distinct()
        list(Teacher.objects.select_for_update().filter(pk__in=list(teacher_ids)).order_by("pk"))
        locked = list(Booking.objects.select_for_update(of=("self",)).filter(pk__in=ids).order_by("pk"))
        # Sélection relue APRÈS les verrous : une réservation faite entre-temps (chez un autre professeur, par
        # exemple) n'est jamais laissée de côté en silence, ni effacée sans avoir été vue à l'aperçu.
        current = set(selection.order_by().values_list("reference", flat=True))
        if expected_references is not None:
            if current != set(expected_references) or {b.reference for b in locked} != set(expected_references):
                raise ErasureError("La situation a changé depuis l'aperçu : rien n'a été effacé.")
        elif current - {b.reference for b in locked}:
            raise ErasureError("Une réservation vient d'être faite pour cette demande : relancez l'effacement.")
        notices = {}  # adresse → rendez-vous annulés (option notify_family)
        for_teachers = []  # rendez-vous confirmés annulés : leur professeur est prévenu (sans nom d'élève)
        for booking_id in ids:
            booking = Booking.objects.select_for_update(of=("self",)).select_related("teacher").get(pk=booking_id)
            if booking.anonymized_at is not None:  # anonymisé entre la sélection et le verrou (purge, autre agent)
                continue
            # Rendez-vous à venir : confirmé, ou en attente de confirmation par e-mail (EF-27), ou demande
            # prioritaire à confirmer ; tous annulés.
            if booking.status in ERASURE_UPCOMING_STATUSES and booking.ends_at > now:
                # Réservation en attente de confirmation : adresse jamais vérifiée, aucun e-mail (comme une annulation
                # par un agent, core.services.booking), et le professeur n'en a jamais été prévenu.
                unverified = booking.status in Booking.AWAITING_STATUSES
                # Même annulation que celle d'un agent (core.services.booking), sans e-mail rattaché au rendez-vous.
                cancel_before_erasure(booking, Actor.system("Effacement à la demande"), now)
                report.cancelled += 1
                if notify_family and booking.email and not unverified:
                    notices.setdefault(booking.email, []).append(_notice_line(booking))
                if not unverified and booking.starts_at > now:
                    for_teachers.append(booking)
            _anonymize_booking(booking, report, now, site.retention_months)
        if not report.bookings:
            raise ErasureError("Aucun rendez-vous à effacer pour cette demande (déjà anonymisé ou inconnu).")
        # Journal de sécurité : l'adresse IP de la FAMILLE (réservation, déplacement, annulation par lien) est
        # rattachée au rendez-vous ; elle est effacée. Les événements d'agents (compte renseigné) gardent la leur.
        # Un agent dont le compte a été supprimé depuis n'est pas une famille (SecurityEvent.without_agent).
        SecurityEvent.without_agent().filter(detail__booking__in=ids).update(ip=None)
        for address, lines in notices.items():
            _queue_erasure_notice(address, lines, site)
            report.notices += 1
        # Le professeur n'attend plus l'élève pour rien (audit bugs-fonctionnels#4) : un e-mail sans nom d'élève.
        report.teacher_notices = notify_teachers_of_erasure(for_teachers)
        if email:
            report.bulk_criteria = _erase_bulk_criteria(email)
            if remove_blocklist:
                report.blocked_entries = blocked_address_entries(email).delete()[0]
        detail = {"bookings": report.bookings, "cancelled_future": report.cancelled}
        if request_number:
            detail.update(
                request_number=request_number,
                notified=report.notices,
                teachers_notified=report.teacher_notices,
                unblocked=report.blocked_entries,
                search_by="reference" if reference else "email",
            )
        log_event("erase_personal_data", request, user=getattr(request, "user", None), **detail)
    return report


def blocked_address_entries(email):
    """Entrées « adresse » de la liste de blocage qui portent sur cette adresse (forme canonique, EF-24)."""
    canonical = blocklist.canonical_address(email)
    if not canonical:
        return BlockedEmail.objects.none()
    return BlockedEmail.objects.filter(kind=BlockedEmail.Kind.ADDRESS, value=canonical)


def _notice_line(booking):
    """Une ligne de l'e-mail d'annulation : date, heure et professeur, jamais le nom de l'élève."""
    local_start = timeutils.to_local(booking.starts_at)
    return {
        "day_label": timeutils.format_day(local_start.date()),
        "start_label": timeutils.format_time(booking.starts_at),
        "end_label": timeutils.format_time(booking.ends_at),
        "teacher": booking.teacher.display_name,
    }


def _queue_erasure_notice(address, lines, site):
    context = {"site": site, "site_url": settings.RESCO_SITE_URL, "lines": lines}
    # Clé aléatoire : l'e-mail n'est rattaché à aucun rendez-vous, et un même effacement ne peut pas être rejoué
    # (les rendez-vous sont anonymisés dans cette même transaction).
    mail.enqueue(ERASURE_NOTICE_KIND, address, context, f"{ERASURE_NOTICE_KIND}:{secrets.token_hex(16)}")


def _erase_bulk_criteria(email):
    """Retire l'adresse des critères des annulations en masse (EF-23) qui la citent. Renvoie leur nombre."""
    line = BulkCancellation.EMAIL_CRITERION + blocklist.normalize_email(email)
    operations = list(BulkCancellation.objects.filter(criteria__contains=[line]))
    for operation in operations:
        operation.criteria = [
            BulkCancellation.EMAIL_CRITERION + "[effacée]" if item == line else item for item in operation.criteria
        ]
        operation.save(update_fields=["criteria"])
    return len(operations)


def _delete_old_logs(report, now, site):
    report.security_events = SecurityEvent.objects.filter(
        at__lt=months_before(now, site.log_retention_months)
    ).delete()[0]
    # Annulations en masse (EF-23) : leurs critères peuvent citer une adresse e-mail ; on les garde aussi
    # longtemps que le journal de sécurité, qui en garde la trace.
    BulkCancellation.objects.filter(created_at__lt=months_before(now, site.log_retention_months)).delete()
    report.rate_limits = RateLimitBucket.objects.filter(
        window_start__lt=now - dt.timedelta(days=RATE_LIMIT_DAYS)
    ).delete()[0]
    report.challenges = UsedChallenge.objects.filter(expires_at__lt=now).delete()[0]
    report.access_logs = access_log.purge_old_entries(months_before(now, site.access_log_retention_months))
    # Liste de blocage (EF-24) : une ADRESSE bloquée est souvent celle d'une vraie personne (adresse usurpée) ; elle
    # n'est pas gardée sans fin (audit rgpd-donnees#5). Les domaines (messageries jetables) restent, jusqu'à leur
    # retrait par un administrateur.
    report.blocked_addresses = BlockedEmail.objects.filter(
        kind=BlockedEmail.Kind.ADDRESS, created_at__lt=months_before(now, site.blocklist_retention_months)
    ).delete()[0]
    # Un récapitulatif cite des noms d'élèves mais n'est lié à aucun rendez-vous : on ne le garde jamais plus
    # longtemps que les données personnelles elles-mêmes. Le seuil est donc le plus récent des deux délais
    # (90 jours, ou durée de conservation si elle est plus courte).
    mail_cutoff = max(now - dt.timedelta(days=OLD_MAIL_DAYS), months_before(now, site.retention_months))
    old_emails = OutboundEmail.objects.exclude(status=OutboundEmail.Status.PENDING).filter(
        Q(created_at__lt=mail_cutoff) | Q(kind=ERASURE_NOTICE_KIND)
    )
    report.old_emails = old_emails.delete()[0]


# ---------------------------------------------------------------------------
# 5. Neutralisation de la file après une restauration de sauvegarde
# ---------------------------------------------------------------------------


def pending_before(before):
    """Messages « en attente » créés avant l'instant donné."""
    return OutboundEmail.objects.filter(status=OutboundEmail.Status.PENDING, created_at__lt=before)


@dataclass
class NeutralizeReport:
    cancelled: int = 0  # messages en attente annulés
    reminders: int = 0  # rappels « déjà peut-être envoyés » marqués pour ne pas être recréés
    digests: int = 0  # récapitulatifs idem


def neutralize_queue(before, now=None):
    """Neutralise la file d'e-mails après une restauration. `before` : instant de l'incident.

    Après une restauration, la base est celle de la sauvegarde ; l'ancien serveur a pu envoyer des messages
    entre la sauvegarde et l'incident. Pour ne rien renvoyer en double :

    1. les messages « en attente » créés avant `before` sont annulés (ils ont peut-être déjà été expédiés) ;
    2. les rappels et récapitulatifs qui ont pu partir avant l'incident, mais dont la trace a disparu avec la
       restauration, sont marqués « annulés » : sans cela, le planificateur les recréerait aussitôt.
       Un rappel dont le moment (début − délai de rappel) tombe APRÈS l'incident n'a forcément pas été envoyé :
       il reste à faire et partira normalement, avec un peu de retard.

    Le prix à payer : un message réellement jamais parti est perdu. Pour des messages de confort (rappels,
    récapitulatifs) c'est préférable à des doublons ; pour une confirmation, la famille peut redemander son lien.
    """
    now = _now(now)
    report = NeutralizeReport()
    with transaction.atomic():
        note = f"Neutralisé après restauration (créé avant {before.isoformat()})."
        report.cancelled = mail.cancel(pending_before(before), note)
        report.reminders = _mark_reminders_as_handled(before, now)
        report.digests = _mark_digests_as_handled(before, now)
    log_event(
        "mail_queue_neutralized",
        count=report.cancelled,
        reminders=report.reminders,
        digests=report.digests,
        before=before.isoformat(),
    )
    logger.warning(
        "File d'e-mails neutralisée : %s message(s) annulé(s), %s rappel(s) et %s récapitulatif(s) marqués, avant %s.",
        report.cancelled,
        report.reminders,
        report.digests,
        before.isoformat(),
    )
    return report


def _mark_handled(kind, key, to_address, booking=None):
    """Enregistre un message « annulé » qui occupe la clé de déduplication. Vrai si la clé était libre."""
    _, created = OutboundEmail.objects.get_or_create(
        dedupe_key=key,
        defaults={
            "kind": kind,
            "to_address": to_address,
            "booking": booking,
            "subject": "(message neutralisé après restauration)",
            "body_text": "",
            "status": OutboundEmail.Status.CANCELLED,
            "last_error": "Neutralisé après restauration : peut-être déjà envoyé avant l'incident.",
        },
    )
    return created


def _mark_reminders_as_handled(before, now):
    site = SiteSettings.load()
    if site.reminder_hours <= 0:
        return 0
    # Le moment du rappel (début − délai) est avant l'incident  <=>  début avant (incident + délai).
    lead = dt.timedelta(hours=site.reminder_hours)
    bookings = Booking.objects.filter(
        status=Booking.Status.CONFIRMED,
        anonymized_at__isnull=True,
        starts_at__gt=now,
        starts_at__lte=before + lead,
    ).exclude(email="")
    return sum(_mark_handled("family_reminder", reminder_key(b), b.email, booking=b) for b in bookings)


def _mark_digests_as_handled(before, now):
    local_before = timeutils.to_local(before)
    today = timeutils.local_today(now)
    if local_before.date() != today:
        return 0  # le récapitulatif d'aujourd'hui n'a pas pu partir avant l'incident
    teachers = Teacher.objects.filter(active=True, notify_daily_digest=True).exclude(notification_email="")
    return sum(
        _mark_handled(DIGEST_KIND, digest_key(t, today), t.notification_email)
        for t in teachers
        if local_before.hour >= t.digest_hour
    )
