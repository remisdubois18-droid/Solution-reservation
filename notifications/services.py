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
import copy
import datetime as dt
import hashlib
import logging
import re
import secrets
import smtplib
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
    AgendaReminder,
    AgendaReminderState,
    AvailabilityException,
    BlockedEmail,
    Booking,
    BookingEvent,
    BulkCancellation,
    FamilyRequest,
    Instrument,
    LoginFailureAlert,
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
    new_reference,
)
from core.security import FAMILY_BOOKING_KEYS, log_event
from core.services import blocklist, mail, priority, tokens
from core.services.booking import (
    Actor,
    cancel_before_erasure,
    family_can_change,
    notify_teachers_of_erasure,
    record_event,
)
from core.services.erasure import erasure_queryset  # définie dans core, toujours importable d'ici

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

BATCH_SIZE = 50  # messages traités par lot (une seule connexion SMTP par lot)
MAX_ATTEMPTS = OutboundEmail.MAX_ATTEMPTS  # au-delà, le message passe en « échec définitif »

# Durée d'envoi d'une exécution (MET-04) : passé ce temps, plus aucun lot ni aucun message n'est commencé ; ceux déjà
# réservés et pas encore essayés sont rendus à la file, sans compter de tentative. run_scheduled envoie deux fois par
# exécution (2 × 3 min) ; s'y ajoutent l'ouverture de la connexion et le message en cours. Chaque commande SMTP est
# bornée par EMAIL_TIMEOUT (60 s) et le premier délai dépassé arrête tout l'envoi (pause de 5 min, _pause_queue) :
# seul un relais qui répondrait à chaque commande juste avant 60 s pourrait dépasser TimeoutStartSec=15min.
SEND_TIME_BUDGET_SECONDS = 3 * 60


def _clock():
    """Horloge de la durée d'envoi (remplaçable dans les tests sans toucher à celle du reste du processus)."""
    return time.monotonic()

# Réservation d'un message avant envoi : si le programme est tué entre l'envoi
# et l'enregistrement du résultat, le message sera simplement réessayé après ce
# délai (voir _claim_batch).
CLAIM_DELAY = dt.timedelta(minutes=10)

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
    failed: int = 0  # abandons définitifs (8 tentatives)
    cancelled: int = 0  # rappels devenus inutiles, annulés sans envoi
    locked: bool = False  # un autre envoi était déjà en cours
    smtp_down: bool = False  # impossible de joindre le serveur de messagerie
    timed_out: bool = False  # le serveur de messagerie n'a pas répondu à temps : envoi arrêté pour cette exécution
    out_of_time: bool = False  # durée d'envoi de l'exécution atteinte : la suite partira à l'exécution suivante
    paused: bool = False  # pause après un délai dépassé (TIMEOUT_PAUSE) : rien n'est envoyé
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


class SkipContext:
    """Ce que skip_reason lit en base, lu une seule fois pour toute une page de messages (audit MET-06 : la page
    « E-mails » de l'administration refaisait ces requêtes pour chaque ligne).

    Domaines autorisés, professeurs destinataires et leur départ, messages des mêmes rendez-vous (pour « un message
    plus récent le remplace ») : trois ou quatre requêtes en tout, quel que soit le nombre de lignes. Les messages
    doivent avoir leur rendez-vous et son professeur déjà joints (select_related("booking__teacher")). Le résultat de
    skip_reason est le même qu'avec une lecture message par message. L'envoi lui-même n'utilise pas ce contexte : il
    relit tout juste avant de partir.
    """

    def __init__(self, emails):
        unsent = (OutboundEmail.Status.PENDING, OutboundEmail.Status.FAILED)
        emails = [email for email in emails if email.status in unsent]
        self.domains = mail.notification_domains()
        booking_ids = {email.booking_id for email in emails if email.booking_id}
        self.siblings = {}
        if booking_ids:
            others = OutboundEmail.objects.filter(booking_id__in=booking_ids).only(
                "pk", "booking_id", "kind", "to_address", "dedupe_key"
            )
            for other in others:
                self.siblings.setdefault(other.booking_id, []).append(other)
        teacher_ids = {mail.teacher_recipient(email) for email in emails if email.kind in mail.TEACHER_KINDS}
        teacher_ids.discard(None)
        self.teachers = Teacher.objects.in_bulk(teacher_ids) if teacher_ids else {}
        self.left = mail.teachers_who_left(self.teachers) if self.teachers else set()

    def superseded(self, email):
        return mail.superseded_among(email, self.siblings.get(email.booking_id, ()))


def _superseded(email, context):
    return context.superseded(email) if context is not None else mail.superseded(email)


def skip_reason(email, now, context=None):
    """Motif pour lequel un message en attente ne doit PAS partir, ou None s'il peut partir.

    Appelée juste avant l'envoi (et par l'administration avant « Renvoyer ») : un message réessayé après une panne
    de messagerie, ou remis dans la file par un administrateur, ne part pas s'il est devenu faux (audit
    bugs-fonctionnels#1 et #5), ni, pour un message à un professeur, vers une adresse hors des domaines autorisés,
    après son départ ou vers une adresse qu'il a changée depuis (rgpd-donnees#1).
    `context` : SkipContext d'une page de messages (lectures faites une fois pour toute la page) ; None : tout est
    lu ici.
    """
    if email.to_address.lower().endswith("@" + ANONYMIZED_DOMAIN):
        return "Adresse anonymisée : message non envoyé."
    if email.body_text in mail.ERASED_BODIES:
        return "Texte du message déjà effacé : message non envoyé."
    if email.kind in mail.TEACHER_KINDS:
        reason = teacher_recipient_reason(email, context)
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
        if _superseded(email, context):
            return mail.SUPERSEDED_REASON
        return None
    if email.kind in mail.FAMILY_STATE_KINDS or email.kind in mail.FAMILY_CANCELLATION_KINDS:
        return _stale_family_reason(email, now, context)
    if email.kind == mail.FAMILY_PRIORITY_DEADLINE_KIND:
        # Date limite de remplacement repoussée, ou réponse passée à « Non » par un agent : inutile si le rendez-vous
        # n'est plus remplaçable à l'envoi (réponse corrigée en « Oui », date limite passée…).
        reason = _stale_family_reason(email, now, context)
        if reason:
            return reason
        state = priority.priority_of(email.booking, now)
        if state is None or not state.replaceable:
            return "Rendez-vous qui ne peut plus être remplacé : message périmé, non envoyé."
        return None
    if email.kind == mail.TEACHER_EVENT_KIND:
        return _stale_teacher_reason(email, now, context)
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


def _stale_family_reason(email, now, context=None):
    """Confirmation, déplacement, nouveau lien ou annulation devenus faux depuis leur mise en file (ou None)."""
    booking = email.booking
    if booking is None:
        return None  # message détaché de tout rendez-vous : rien à comparer
    if booking.anonymized_at:
        return "Rendez-vous effacé : message non envoyé."
    if email.to_address.lower() != booking.email.lower():
        return mail.ADDRESS_CHANGED_REASON
    if _superseded(email, context):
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


def teacher_recipient_reason(email, context=None):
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
    if context is not None:
        teacher = context.teachers.get(teacher_id)
    else:
        teacher = Teacher.objects.filter(pk=teacher_id).first()
    if teacher is None:
        return TEACHER_GONE_REASON
    has_left = teacher.pk in context.left if context is not None else mail.teacher_has_left(teacher)
    if has_left:
        return TEACHER_LEFT_REASON
    domains = context.domains if context is not None else mail.notification_domains()
    if not mail.domain_allowed(email.to_address, domains):
        return (
            f"Adresse du professeur hors des domaines autorisés ({mail.domains_label(domains)}) : message non envoyé. "
            "Enregistrez une adresse autorisée sur sa fiche pour qu'il reçoive les prochains e-mails."
        )
    if (teacher.notification_email or "").lower() != email.to_address.lower():
        return TEACHER_ADDRESS_CHANGED_REASON
    return None


def _stale_teacher_reason(email, now, context=None):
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
    if _superseded(email, context):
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


def is_timeout(exc):
    """Vrai si l'échec vient d'un délai d'attente dépassé (directement, ou enveloppé par smtplib dans
    SMTPServerDisconnected : « Connection unexpectedly closed: timed out »)."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, TimeoutError):  # socket.timeout en est un alias
            return True
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return False


# Refus définitifs propres au DESTINATAIRE (codes étendus de la RFC 3463) : adresse ou domaine inexistant, adresse mal
# écrite, boîte fermée. Seuls ceux-là mettent aussitôt le message « en échec ». Tout autre 5xx (sans code étendu,
# expéditeur refusé, relais refusé 5.7.x, message refusé à l'étape DATA…) peut venir d'un réglage du relais qui
# toucherait TOUS les messages : il reste retenté comme une panne passagère, sans vider la file d'un coup.
PERMANENT_RECIPIENT_STATUS = re.compile(r"^\s*5\.(1\.(1|2|3|6|10)|2\.1)\b")


def _permanent_recipient(code, detail):
    if not 500 <= code <= 599:
        return False
    if isinstance(detail, bytes):
        detail = detail.decode("utf-8", errors="replace")
    return bool(PERMANENT_RECIPIENT_STATUS.match(detail or ""))


def is_permanent_refusal(exc):
    """Vrai pour un refus définitif du destinataire (MET-04) : le réessayer 8 fois ne changerait rien."""
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        refusals = list(exc.recipients.values())
        return bool(refusals) and all(_permanent_recipient(code, detail) for code, detail in refusals)
    return False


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
        if smtp_paused(run_start):
            report.paused = True
            return report
        handled = 0
        deadline = _clock() + SEND_TIME_BUDGET_SECONDS
        # `run_start` sert de seuil d'échéance pendant toute l'exécution : un message qui vient d'être traité
        # (échéance repoussée) ne peut donc pas être repris dans la même exécution.
        while limit is None or handled < limit:
            if _clock() >= deadline:
                report.out_of_time = True
                break
            size = BATCH_SIZE if limit is None else min(BATCH_SIZE, limit - handled)
            to_send, cancelled = _claim_batch(size, run_start)
            handled += len(to_send) + len(cancelled)
            report.cancelled += len(cancelled)
            if not to_send and not cancelled:
                break
            if to_send and not _send_batch(to_send, report, now, deadline):
                # Serveur injoignable ou trop lent, ou durée d'envoi atteinte : inutile d'insister avec le lot suivant.
                break
    _log_activity(
        "send_emails",
        {
            "envoyé(s)": report.sent,
            "en attente d'un nouvel essai": report.retry,
            f"en échec (après {MAX_ATTEMPTS} essais, ou refus définitif)": report.failed,
            "annulé(s)": report.cancelled,
        },
    )
    if report.timed_out:
        logger.warning("send_emails : le serveur de messagerie n'a pas répondu à temps, envoi arrêté pour cette fois.")
    if report.out_of_time:
        logger.warning("send_emails : durée d'envoi atteinte, les messages restants partiront à l'exécution suivante.")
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
    délai d'attente dépassé (MET-04 : un relais lent garde souvent le message alors qu'on croit à un échec ; insister
    multiplierait les doublons), ou durée d'envoi atteinte. Les messages pas encore essayés sont alors rendus à la file
    sans compter de tentative."""
    smtp = get_connection()
    try:
        smtp.open()
    except Exception as exc:  # toute panne (réseau, TLS, identifiants) est traitée de la même façon
        error = describe_error(exc)
        for email in emails:
            _record_failure(email, error, report, now)
        report.smtp_down = True
        return False
    try:
        for position, email in enumerate(emails):
            if deadline is not None and _clock() >= deadline:
                _release(emails[position:], now)
                report.out_of_time = True
                return False
            try:
                message = _message_of(email, smtp)
                if message.send() != 1:
                    raise RuntimeError("Le serveur de messagerie n'a accepté aucun message.")
            except Exception as exc:  # sauf délai dépassé, l'échec d'un message n'arrête pas le lot
                _close_quietly(smtp)  # la connexion est peut-être cassée : la suivante repartira de zéro
                error = describe_error(exc)
                if not is_timeout(exc):
                    _record_failure(email, error, report, now, permanent=is_permanent_refusal(exc))
                else:
                    # Le message a peut-être été remis : son nouvel essai attend plus longtemps qu'après une panne.
                    error = (UNCERTAIN_NOTE + error)[:500]  # last_error : 500 caractères au plus
                    _record_failure(email, error, report, now, min_delay=UNCERTAIN_RETRY_MINUTES)
                    _release(emails[position + 1 :], now)
                    _pause_queue(now)
                    report.timed_out = True
                    return False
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
    finally:
        _close_quietly(smtp)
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


def _release(emails, now):
    """Rend à la file des messages réservés mais pas encore essayés : la tentative comptée à la réservation est
    retirée et le message repart dès l'exécution suivante (échéance : maintenant)."""
    if emails:
        OutboundEmail.objects.filter(pk__in=[email.pk for email in emails], status=OutboundEmail.Status.PENDING).update(
            attempts=F("attempts") - 1, next_attempt_at=_now(now)
        )


# Après un délai dépassé, plus aucun message ne part pendant ce temps (MET-04) : ni le second envoi de la même
# exécution (run_scheduled), ni les minutes suivantes, y compris pour les messages mis en file entre-temps. Le relais
# a peut-être gardé le message : le renvoyer une minute plus tard rendrait le doublon probable.
# Le repère de la pause est une ligne de la table des compteurs de débit (RateLimitBucket : clé SMTP_PAUSE_KEY,
# window_start = moment du délai dépassé) : partagée entre les exécutions, sans migration, purgée avec les compteurs.
TIMEOUT_PAUSE = dt.timedelta(minutes=5)
# Premier nouvel essai du message dont le relais n'a pas répondu à temps : plus tard que la pause, pour laisser au
# relais le temps de le remettre. L'explication s'affiche dans la page « E-mails » de l'administration.
UNCERTAIN_RETRY_MINUTES = 15
UNCERTAIN_NOTE = "Le relais n'a pas répondu à temps : le message a peut-être été remis. "
SMTP_PAUSE_KEY = "smtp:pause-apres-delai-depasse"


def _pause_queue(now):
    RateLimitBucket.objects.get_or_create(key=SMTP_PAUSE_KEY, window_start=_now(now), defaults={"count": 1})


def smtp_paused(now=None):
    """Vrai pendant TIMEOUT_PAUSE après un délai SMTP dépassé."""
    since = _now(now) - TIMEOUT_PAUSE
    return RateLimitBucket.objects.filter(key=SMTP_PAUSE_KEY, window_start__gt=since).exists()


def _record_failure(email, error, report, now, permanent=False, min_delay=0):
    """Enregistre un échec : nouvelle échéance, ou abandon définitif après MAX_ATTEMPTS tentatives ou après un refus
    définitif du serveur (`permanent` : réponse 5xx propre au message, voir is_permanent_refusal). `min_delay` : attente
    minimale, en minutes, avant le nouvel essai."""
    # Un message annulé pendant son envoi (remplacé par un plus récent, annulé par un administrateur) reste annulé :
    # son texte est effacé, il ne doit jamais redevenir « en échec » (donc « à renvoyer »).
    still_pending = OutboundEmail.objects.filter(pk=email.pk, status=OutboundEmail.Status.PENDING)
    if permanent:
        still_pending.update(status=OutboundEmail.Status.FAILED, last_error=error)
        report.failed += 1
        logger.error("E-mail %s (%s) refusé définitivement par le serveur de messagerie.", email.pk, email.kind)
        log_event("email_failed", email_id=email.pk, mail_kind=email.kind, attempts=email.attempts, permanent=True)
        return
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

# Référence d'un rendez-vous anonymisé (audit RGP-06) : remplacée par une valeur aléatoire qui commence par ce
# chiffre, absent des références ordinaires (core.models.new_reference n'emploie ni 0 ni O). Elle ne peut donc ni
# reprendre une référence connue de la famille (e-mails, reçus du DPO, journal des consultations), ni être donnée
# plus tard à un nouveau rendez-vous. Elle sert aussi de marque : un rendez-vous anonymisé dont la référence ne
# commence pas ainsi l'a été par une version antérieure à cette règle, et la purge de nuit le reprend
# (_reinforce_old_anonymizations).
ANONYMIZED_REFERENCE_PREFIX = "0"
# Référence d'un rendez-vous effacé à la demande alors qu'il était à venir : dates gardées le temps que le professeur
# en soit informé par son récapitulatif (_blur_booking, `defer_dates`). « 1 » est aussi absent des références
# ordinaires.
DEFERRED_REFERENCE_PREFIX = "1"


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
    exceptions: int = 0  # fermetures et créneaux ponctuels supprimés (terminés depuis la durée de conservation)
    held_for_requests: int = 0  # rendez-vous à anonymiser gardés : une demande de la famille attend (audit RGP-08)
    reinforced: int = 0  # rendez-vous anonymisés par une version antérieure, repris selon la règle actuelle (RGP-06)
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
            "exceptions": self.exceptions,
            "held_for_requests": self.held_for_requests,
            "reinforced": self.reinforced,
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
            report.held_for_requests = held_for_requests(now, site).count()
            _reinforce_old_anonymizations(report, now)
            _delete_old_personal_slots(report, now, site.retention_months)
            _delete_old_exceptions(report, now, site.retention_months)
            _delete_old_logs(report, now, site)
        if not dry_run:
            # Sessions expirées : identifiants de session, secrets d'activation de double authentification abandonnés.
            call_command("clearsessions")
            # Trace des sessions d'agents dont la session n'existe plus (limite de sessions simultanées, chantier F).
            StaffSession.purge_closed()
            logger.info("purge_data : %s", report.counters())
            log_event("purge_data", **report.counters())
    return report


def _held_by_request():
    """Condition sur les rendez-vous des familles qui ont une demande (FamilyRequest) encore en attente. La demande vise
    toute la fiche (les rendez-vous de la même adresse, core/services/family_requests.py) : tous ses rendez-vous sont
    gardés, à l'adresse actuelle du rendez-vous de la demande comme à celle qu'il avait quand elle a été faite."""
    waiting = FamilyRequest.objects.filter(handled_at__isnull=True, booking__anonymized_at__isnull=True)
    return Q(email__in=waiting.values("booking__email")) | Q(email__in=waiting.exclude(email="").values("email"))


def _due_old_bookings(now, retention_months):
    """Rendez-vous que la durée de conservation fait anonymiser (terminés depuis plus de `retention_months` mois)."""
    return Booking.objects.filter(anonymized_at__isnull=True, ends_at__lt=months_before(now, retention_months))


def _due_unconfirmed_bookings(now):
    """Réservations jamais confirmées et annulées depuis plus de UNCONFIRMED_RETENTION_DAYS jours (voir ce délai)."""
    return Booking.objects.filter(
        anonymized_at__isnull=True,
        status=Booking.Status.CANCELLED,
        confirm_by__isnull=False,
        confirmed_at__isnull=True,
        cancelled_at__lt=now - dt.timedelta(days=UNCONFIRMED_RETENTION_DAYS),
    )


def held_for_requests(now=None, site=None):
    """Rendez-vous dont la durée de conservation est passée, mais que la purge de nuit n'anonymise pas encore parce
    qu'une demande de la famille (copie, correction, effacement) attend d'être traitée : celui du lien d'où elle est
    partie et tous ceux de la même fiche (même adresse e-mail).

    Audit RGP-08 : l'anonymisation supprimait la demande avec le rendez-vous, sans réponse ni trace, alors qu'elle
    vise toute la fiche de la famille. Le rendez-vous est anonymisé à la première purge qui suit le traitement de la
    demande (« Marquer comme traitée », extrait, effacement). La page « À traiter » le signale (administration/todo.py).
    """
    now = _now(now)
    site = site or SiteSettings.load()
    due = _due_old_bookings(now, site.retention_months) | _due_unconfirmed_bookings(now)
    return due.filter(_held_by_request())


def _anonymize_old_bookings(report, now, retention_months):
    due = _due_old_bookings(now, retention_months).exclude(_held_by_request())
    # Par identifiant, pas par date : l'ordre des lignes « anonymisé » ne redit pas l'ordre des rendez-vous.
    _anonymize_due(due.order_by("pk"), report, now, retention_months)


def _anonymize_due(due, report, now, retention_months):
    """Anonymise un à un les rendez-vous de `due`, chacun dans sa transaction (une erreur sur l'un n'empêche pas
    d'avoir traité les précédents). Un rendez-vous déjà anonymisé entre-temps, ou qui a reçu une demande de la
    famille depuis la sélection (le verrou du rendez-vous est celui que prend core.services.family_requests.submit),
    est laissé de côté."""
    for booking_id in list(due.values_list("pk", flat=True)):
        with transaction.atomic():
            booking = Booking.objects.select_for_update().filter(pk=booking_id, anonymized_at__isnull=True).first()
            if booking is None:  # déjà anonymisé par une exécution concurrente
                continue
            if Booking.objects.filter(_held_by_request(), pk=booking.pk).exists():
                continue
            _anonymize_booking(booking, report, now, retention_months)


def _delete_old_personal_slots(report, now, retention_months):
    """Créneaux personnels de l'agenda terminés depuis plus de `retention_months` mois : supprimés.

    Même durée que les rendez-vous anciens (anonymisés au même seuil) : leur titre et leur note sont des textes libres
    d'un agent, qui peuvent citer une personne (« Rendez-vous avec la maman de Léa »). Rien n'en est gardé pour les
    statistiques : ils ne comptent dans aucun rapport.
    """
    report.personal_slots = PersonalSlot.objects.filter(ends_at__lt=months_before(now, retention_months)).delete()[0]


def _delete_old_exceptions(report, now, retention_months):
    """Fermetures et créneaux ponctuels (ou prioritaires) terminés depuis plus de `retention_months` mois : supprimés
    (audit RGP-13).

    Même durée que les créneaux personnels : leur motif est un texte libre d'un agent (« Absence de M. X »), et une
    fermeture dit à elle seule quand un professeur était absent. Conséquence : le taux de remplissage d'une période
    plus ancienne que cette durée ne tient plus compte de ses fermetures ni de ses ouvertures ponctuelles
    (reports.queries.occupancy_rows). Les rappels d'agenda qui les visaient disparaissent avec elles (CASCADE).
    """
    cutoff = months_before(now, retention_months)
    deleted = AvailabilityException.objects.filter(ends_at__lt=cutoff).delete()[1]
    report.exceptions = deleted.get(AvailabilityException._meta.label, 0)


def _anonymize_unconfirmed_bookings(report, now, retention_months):
    """Réservations jamais confirmées et annulées depuis plus de UNCONFIRMED_RETENTION_DAYS jours (voir ce délai)."""
    due = _due_unconfirmed_bookings(now).exclude(_held_by_request())
    _anonymize_due(due.order_by("pk"), report, now, retention_months)


def _anonymize_booking(booking, report, now, retention_months, defer_dates=False):
    """Efface les données de la famille sur ce rendez-vous (voir _blur_booking pour `defer_dates`)."""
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

    # Référence d'origine : c'est elle que le reçu du DPO garde (refaire l'effacement après une restauration) et que
    # la commande affiche. Le rendez-vous anonymisé en reçoit une autre (_blur_booking).
    report.references.append(booking.reference)
    _blur_booking(booking, report, timeutils.to_local(now), defer_dates=defer_dates)
    record_event(
        booking,
        Actor.system("Purge automatique"),
        BookingEvent.Action.ANONYMIZED,
        {"conservation_mois": retention_months},
    )
    if not defer_dates:
        BookingEvent.objects.filter(booking=booking, action=BookingEvent.Action.ANONYMIZED).update(
            at=_month_start(now)
        )
    report.bookings += 1


def _month_start(moment):
    """Premier jour du mois de `moment` à 0 h (heure de Paris) ; None reste None."""
    if moment is None:
        return None
    local = timeutils.to_local(moment)
    return timeutils.aware(local.date().replace(day=1), dt.time(0, 0))


def _day_start(moment):
    """Début du jour de `moment` (heure de Paris) ; None reste None."""
    if moment is None:
        return None
    return timeutils.aware(timeutils.to_local(moment).date(), dt.time(0, 0))


def anonymized_reference(prefix=ANONYMIZED_REFERENCE_PREFIX):
    """Nouvelle référence d'un rendez-vous anonymisé : aléatoire, jamais celle d'un autre (voir son préfixe)."""
    while True:
        value = prefix + new_reference()
        if not Booking.objects.filter(reference=value).exists():
            return value


# Lignes d'historique gardées, réduites à leur type et à l'auteur (famille, agent ou système, jamais son nom), datées
# du mois : les rapports en ont besoin (annulations par auteur : reports.queries.cancellations_by_teacher ;
# réservations non confirmées à temps : reports.confirmations). Toutes les autres sont supprimées.
KEPT_EVENT_ACTIONS = (BookingEvent.Action.CANCELLED, BookingEvent.Action.EXPIRED)


def _blur_booking(booking, report, anonymized_on, defer_dates=False):
    """Rend le rendez-vous anonymisé impossible à relier à la famille (audit RGP-06).

    Avant cette règle, il gardait sa référence (connue de la famille, du professeur, des reçus du DPO et du journal
    des consultations), l'heure exacte, la date de création à la seconde et tout son historique horodaté : retrouver
    la référence ou l'heure dans une boîte e-mail suffisait à remettre un nom sur la ligne « anonyme ». Désormais :
    - la référence est remplacée par une valeur aléatoire (ANONYMIZED_REFERENCE_PREFIX) ;
    - le début est ramené au premier jour du mois à 0 h (la durée est gardée) ; l'annulation, la confirmation et
      son échéance, la dernière modification et l'anonymisation, au premier jour de leur mois ; la création, au jour ;
    - l'historique est réduit à une ligne « anonymisé », plus, s'il y en a, la dernière annulation et l'expiration
      faute de confirmation, sans nom ni valeur (voir KEPT_EVENT_ACTIONS) ;
    - le lien « remplacé par un élève prioritaire » est rompu dans les deux sens, et la référence d'origine est
      effacée de l'historique d'un autre rendez-vous qui la cite (« remplacé_par », « remplace ») ;
    - la clé anti-double envoi, les rappels d'agenda des agents et, au journal de sécurité, le numéro du rendez-vous
      et l'adresse IP des actions de la famille sont effacés.
    Restent le professeur, l'instrument (s'il est dans la liste officielle), le statut, la durée, l'origine et le
    mois : ce qu'il faut aux statistiques. `anonymized_on` : instant de l'anonymisation (ramené au mois).

    `defer_dates` (effacement à la demande d'un rendez-vous à venir, dont le professeur attendait l'élève) : la
    référence et les liens sont effacés tout de suite, mais les dates et l'historique (valeurs personnelles effacées)
    restent exacts jusqu'à ce que le récapitulatif quotidien du professeur ait pu dire l'annulation, à la bonne date
    (_recent_changes, DIGEST_WINDOW). La référence prend alors le préfixe DEFERRED_REFERENCE_PREFIX, et la purge de
    nuit finit le travail passé ce délai (_reinforce_old_anonymizations).
    """
    old_reference = booking.reference
    unlink = {
        "reference": anonymized_reference(DEFERRED_REFERENCE_PREFIX if defer_dates else ANONYMIZED_REFERENCE_PREFIX),
        "replaced_by": None,
        # Clé anti-double envoi : « staff-<compte>-<jeton> » dirait quel agent a saisi le rendez-vous.
        "idempotency_key": None,
    }
    duration = booking.ends_at.astimezone(dt.timezone.utc) - booking.starts_at.astimezone(dt.timezone.utc)
    starts_at = _month_start(booking.starts_at)
    fields = unlink if defer_dates else {
        **unlink,
        "starts_at": starts_at,
        "ends_at": starts_at + duration,
        "cancelled_at": _month_start(booking.cancelled_at),
        "confirm_by": _month_start(booking.confirm_by),
        "confirmed_at": _month_start(booking.confirmed_at),
        "created_at": _day_start(booking.created_at),
        # Au mois, et non au jour : la purge de nuit anonymise un rendez-vous le lendemain de son échéance, le jour
        # de l'anonymisation redonnerait donc le jour du rendez-vous (fin + durée de conservation).
        "updated_at": _month_start(anonymized_on),
        "anonymized_at": _month_start(anonymized_on),
    }
    # update() plutôt que save() : created_at et updated_at sont remplis automatiquement par save().
    Booking.objects.filter(pk=booking.pk).update(**fields)
    for name, value in fields.items():
        setattr(booking, name, value)
    Booking.objects.filter(replaced_by=booking).update(replaced_by=None)
    # Un rendez-vous remplacé par celui-ci garde dans son historique la référence d'origine (« remplacé_par ») :
    # elle est effacée, sinon elle relierait les deux familles et redonnerait l'heure exacte.
    # Même chose pour « remplace » dans l'historique du rendez-vous prioritaire qui a pris la place de celui-ci.
    citing = []
    for key in (priority.REPLACED_BY_KEY, priority.REPLACES_KEY):
        for event in BookingEvent.objects.filter(changes__contains={key: old_reference}).exclude(booking=booking):
            event.changes = {**event.changes, key: ERASED}
            citing.append(event)
    BookingEvent.objects.bulk_update(citing, ["changes"])
    # Rappels d'agenda des agents : leur clé porte l'heure exacte du début (core.services.categories, DueReminder.key).
    AgendaReminder.objects.filter(booking=booking).delete()
    AgendaReminderState.objects.filter(key__startswith=f"booking-{booking.pk}-").delete()
    # Journal de sécurité, actions de la famille (réservation, déplacement, annulation par lien) : le numéro du
    # rendez-vous et l'adresse IP sont retirés, sinon l'heure exacte de l'action relie encore la ligne à la famille.
    # Les actions des agents gardent leur détail (trace de sécurité, purgée avec le journal).
    for event in SecurityEvent.without_agent().filter(
        # « contains », et non « detail__booking= » : c'est la forme qui se sert de l'index securityevent_detail_gin.
        Q(detail__contains={"booking": booking.pk})
        | Q(detail__contains={"previous": booking.pk})
        | Q(detail__contains={"replaced": booking.pk})
    ):
        event.detail = {key: value for key, value in event.detail.items() if key not in FAMILY_BOOKING_KEYS}
        event.ip = None
        event.save(update_fields=["detail", "ip"])

    if defer_dates:  # valeurs personnelles de l'historique effacées ; le reste attend la purge de nuit
        changed = []
        for event in BookingEvent.objects.filter(booking=booking):
            cleaned = redact_changes(event.changes)
            if cleaned != event.changes:
                event.changes = cleaned
                changed.append(event)
        BookingEvent.objects.bulk_update(changed, ["changes"])
        report.events += len(changed)
        return

    events = list(BookingEvent.objects.filter(booking=booking).order_by("-at", "-id"))
    kept = {}
    for event in events:  # du plus récent au plus ancien : la dernière annulation compte (rapport des annulations)
        if event.action in KEPT_EVENT_ACTIONS and event.action not in kept:
            kept[event.action] = event
    # Toutes supprimées, et les lignes gardées recréées : leur numéro, attribué dans l'ordre des écritures, situerait
    # sinon l'heure de l'annulation parmi celles des rendez-vous voisins.
    BookingEvent.objects.filter(booking=booking).delete()
    BookingEvent.objects.bulk_create(
        BookingEvent(booking=booking, at=_month_start(event.at), actor_type=event.actor_type, action=event.action)
        for event in kept.values()
    )
    report.events += len(events)


def _reinforce_old_anonymizations(report, now):
    """Rendez-vous anonymisés par une version antérieure à l'audit RGP-06 (référence d'origine, heure exacte,
    historique complet), ou effacés à la demande depuis plus de DIGEST_WINDOW avec `defer_dates` : la purge de nuit
    leur applique la règle complète (_blur_booking), une seule fois.

    Leur ligne « anonymisé » est recréée (datée du mois de l'anonymisation d'origine), les autres lignes réduites.
    """
    ids = list(
        Booking.objects.filter(anonymized_at__isnull=False)
        .exclude(reference__startswith=ANONYMIZED_REFERENCE_PREFIX)
        # Effacement à la demande encore récent : le récapitulatif du professeur peut encore le dire (_blur_booking).
        .exclude(reference__startswith=DEFERRED_REFERENCE_PREFIX, anonymized_at__gt=now - DIGEST_WINDOW)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    for booking_id in ids:
        with transaction.atomic():
            booking = (
                Booking.objects.select_for_update()
                .filter(pk=booking_id, anonymized_at__isnull=False)
                .exclude(reference__startswith=ANONYMIZED_REFERENCE_PREFIX)
                .first()
            )
            if booking is None:
                continue
            anonymized = (
                BookingEvent.objects.filter(booking=booking, action=BookingEvent.Action.ANONYMIZED)
                .order_by("at", "id")
                .first()
            )
            changes = anonymized.changes if anonymized is not None else {}
            # Instant de l'anonymisation d'origine (ramené au mois), pas celui de cette reprise.
            _blur_booking(booking, report, booking.anonymized_at)
            BookingEvent.objects.create(
                booking=booking,
                at=_month_start(booking.anonymized_at),
                actor_type=BookingEvent.ActorType.SYSTEM,
                actor_label="Purge automatique",
                action=BookingEvent.Action.ANONYMIZED,
                changes={key: value for key, value in changes.items() if key == "conservation_mois"},
            )
            report.reinforced += 1


class ErasureError(Exception):
    """Effacement refusé (rien n'est modifié)."""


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
        deferred = set()  # rendez-vous dont les dates restent exactes jusqu'au récapitulatif (_blur_booking)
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
                    # Copie : l'anonymisation ci-dessous ramène le début au premier jour du mois (_blur_booking) ;
                    # l'e-mail au professeur doit annoncer la vraie date.
                    for_teachers.append(copy.copy(booking))
                    deferred.add(booking.pk)
            _anonymize_booking(booking, report, now, site.retention_months, defer_dates=booking.pk in deferred)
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
            # Demande faite à cette adresse depuis un rendez-vous dont l'adresse a été corrigée ensuite.
            FamilyRequest.objects.filter(email__iexact=email.strip()).update(email="")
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
    # Alertes « échecs de connexion inhabituels » déjà vues (constat EXP-10) : gardées aussi longtemps que le journal de
    # sécurité qui en garde la trace (aucune donnée personnelle, seulement des dates).
    LoginFailureAlert.objects.filter(seen_at__lt=months_before(now, site.log_retention_months)).delete()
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
