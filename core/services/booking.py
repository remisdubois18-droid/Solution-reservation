"""Opérations sur les rendez-vous.

Chaque opération :
- s'exécute dans une transaction ;
- verrouille la ligne concernée (SELECT … FOR UPDATE) ;
- vérifie le numéro de version attendu (pas d'écrasement silencieux, EF-13) ;
- écrit l'historique et met les e-mails en file dans la même transaction.

La contrainte d'exclusion PostgreSQL `booking_no_overlap` reste la garantie
ultime contre deux rendez-vous simultanés pour un même professeur (ENF-05).
"""

import datetime as dt
import secrets
from dataclasses import dataclass

from django.conf import settings as django_settings
from django.db import IntegrityError, connection, transaction
from django.db.models import Q

from core import site_texts, timeutils
from core.models import (
    AgendaCategory,
    AvailabilityException,
    Booking,
    BookingEvent,
    OutboundEmail,
    PersonalSlot,
    SiteSettings,
    Teacher,
    new_reference,
)
from core.services import availability, blocklist, confirmation, mail, priority, tokens

# Socle partagé avec core/services/confirmation.py (une seule copie, sans boucle d'imports). Les noms restent
# importables d'ici : « from core.services.booking import Actor, BookingError, record_event ».
from core.services.booking_common import Actor, BookingError, lock_booking, queue_family_email, record_event

# Anciens noms privés, gardés (appels internes de ce module et anciens chemins d'import).
_lock = lock_booking
_family_email = queue_family_email

# Champs que les agents (et la famille, pour son adresse) peuvent modifier ; c'est aussi ce qui est historisé.
# La classe n'en fait plus partie : elle n'est plus demandée ni modifiable (Booking.class_name garde les anciennes
# valeurs, visibles dans l'historique et les exports).
# La réponse à la question d'un créneau prioritaire (« Oui » / « Non ») se corrige aussi par un agent (la famille a
# téléphoné) : un rendez-vous « Non » corrigé en « Oui » n'est plus remplaçable.
EDITABLE_FIELDS = ("student_last_name", "student_first_name", "instrument", "email", "phone", "priority_answer")
CONTACT_FIELDS = ("email", "phone")


class SlotUnavailable(BookingError):
    code = "slot_unavailable"
    message = "Ce créneau n'est plus disponible. Choisissez-en un autre."


class ReplacementRefused(SlotUnavailable):
    """Créneau prioritaire déjà réservé avec la réponse « Non » : seul un élève prioritaire (« Oui ») peut le prendre.

    Sous-classe de SlotUnavailable : un appelant qui ne la distingue pas propose simplement d'autres créneaux.
    """

    code = "replacement_refused"
    message = (
        "Ce créneau est déjà réservé : il reste possible seulement pour un élève prioritaire. "
        "Choisissez un autre créneau."
    )


class PendingCannotReplace(ReplacementRefused):
    """Un agent déplace une réservation EN ATTENTE de confirmation vers un créneau « Déjà réservé » avec « Oui ».

    Refusé : la famille « Non » perdrait sa place tout de suite, alors que la réservation déplacée peut encore expirer
    faute de confirmation (et un rendez-vous remplacé ne revient jamais). Une famille prioritaire qui réserve en ligne
    passe par une demande prioritaire (statut CLAIM), qui ne prend la place qu'à sa confirmation.
    """

    code = "pending_cannot_replace"
    message = (
        "Cette réservation n'est pas encore confirmée par la famille : elle ne peut pas prendre la place d'un "
        "rendez-vous « Non ». Attendez sa confirmation ou choisissez un créneau libre."
    )


class PersonalSlotConflict(SlotUnavailable):
    """Un agent place un rendez-vous sur un créneau bloqué par un créneau personnel, sans l'avoir confirmé.

    Rien n'est enregistré : la page de l'agent le prévient (titres et horaires dans `blocks`) et lui propose de
    confirmer (allow_personal=True). Sous-classe de SlotUnavailable : un appelant qui ne la distingue pas propose
    simplement d'autres créneaux. Une famille ne voit jamais ces créneaux (core/services/availability.py).
    """

    code = "personal_slot"
    message = "Ce créneau est bloqué dans l'agenda par un créneau personnel."

    def __init__(self, blocks, message=None):
        super().__init__(message)
        self.blocks = blocks


class PriorityAnswerRequired(BookingError):
    """Créneau prioritaire réservé par une famille sans réponse à la question (formulaire modifié ou ancien)."""

    code = "priority_answer_required"
    message = "Répondez à la question posée pour ce créneau prioritaire."


class VersionConflict(BookingError):
    code = "booking_changed"
    message = "Ce rendez-vous a été modifié entre-temps. Rechargez la page pour voir sa version à jour."


class InvalidStatus(BookingError):
    code = "invalid_status"
    message = "Cette action n'est pas possible pour un rendez-vous dans cet état."


class PastCutoff(BookingError):
    code = "past_cutoff"
    message = "Le délai pour modifier ou annuler ce rendez-vous en ligne est dépassé. Contactez le conservatoire."


class LimitReached(BookingError):
    code = "limit_reached"
    message = "Le nombre maximal de rendez-vous à venir pour cette adresse e-mail est atteint."


class CorrectionRefused(BookingError):
    """La famille a déjà corrigé l'adresse le nombre de fois permis (voir correct_family_email)."""

    code = "correction_refused"
    message = "L'adresse ne peut plus être corrigée en ligne. Contactez le conservatoire."


class EmailAlreadyVerified(CorrectionRefused):
    """L'adresse a déjà été prouvée (réservation confirmée depuis le lien reçu) : la famille ne la corrige plus seule.

    Relecture du correctif ux-familles#2 : sans ce refus, la page « merci » restée ouverte permettait, après la
    confirmation, de basculer la réservation vers une adresse jamais vérifiée (confirmation par e-mail contournée, ou
    rendez-vous d'un mineur repris depuis un ordinateur partagé).
    """

    code = "email_verified"
    message = "Cette adresse a déjà été vérifiée. Pour la changer, contactez le conservatoire."


class ConfirmationOverdue(InvalidStatus):
    """Réservation en attente dont l'échéance de confirmation est passée, alors que le minuteur ne l'a pas encore
    annulée. Une correction d'adresse ne la prolonge pas (deadline_after_correction redonnerait un délai court) : la
    page appelle confirmation.expire_if_overdue et affiche « Le délai de confirmation est dépassé »."""

    code = "confirmation_overdue"
    message = "Le délai de confirmation est dépassé. Vous pouvez réserver de nouveau."


class AddressBlocked(BookingError):
    """Adresse ou domaine de la liste de blocage (EF-24). Le message ne dit pas que l'adresse est bloquée."""

    code = "blocked"
    message = "Réservation impossible en ligne. Contactez le conservatoire."

    def __init__(self, rule, message=None):
        super().__init__(message)
        self.rule = rule


@dataclass
class StudentInput:
    student_last_name: str
    student_first_name: str
    email: str
    instrument: str
    # Classe : n'est plus demandée et n'est plus enregistrée (create_booking l'ignore). Le champ reste à sa place
    # pour les appels par position, StudentInput(nom, prénom, e-mail, instrument, classe, téléphone) : sans lui, le
    # téléphone passé en sixième position deviendrait la classe.
    class_name: str = ""
    phone: str = ""


def _constraint_name(error):
    cause = error.__cause__
    diag = getattr(cause, "diag", None)
    return getattr(diag, "constraint_name", "") or ""


def _cancel_pending_reminders(booking):
    mail.cancel(
        OutboundEmail.objects.filter(booking=booking, kind="family_reminder", status=OutboundEmail.Status.PENDING)
    )


def _check_blocklist(email, actor, message=None):
    """Refuse une adresse de la liste de blocage, pour les familles seulement (un agent peut saisir le rendez-vous)."""
    if actor.type != BookingEvent.ActorType.FAMILY:
        return
    rule = blocklist.find_rule(email)
    if rule is not None:
        raise AddressBlocked(rule, message)


def _check_version(booking, expected_version):
    if expected_version is not None and int(expected_version) != booking.version:
        raise VersionConflict()


def _check_family_cutoff(booking, now, settings=None):
    settings = settings or SiteSettings.load()
    limit = booking.starts_at - dt.timedelta(hours=settings.family_cutoff_hours)
    if now >= limit:
        raise PastCutoff()


def _family_email_or_confirmation_request(kind, booking, key_suffix, **extra):
    """E-mail à la famille, ou demande de confirmation si la réservation attend encore sa confirmation.

    Une réservation en attente n'a pas d'adresse vérifiée : on ne lui envoie que la demande de confirmation
    (core/services/confirmation.py), jamais une confirmation, un déplacement ou un nouveau lien.
    """
    if booking.status in Booking.AWAITING_STATUSES:
        return confirmation.queue_request(booking, key_suffix)
    return _family_email(kind, booking, key_suffix, **extra)


def family_can_change(booking, now=None, settings=None):
    """Vrai si la famille peut encore déplacer ou annuler en ligne."""
    now = now or timeutils.now()
    if booking.status != Booking.Status.CONFIRMED:
        return False
    try:
        _check_family_cutoff(booking, now, settings)
    except PastCutoff:
        return False
    return True


# Espace des verrous consultatifs PostgreSQL « par adresse e-mail » (forme à deux clés : il ne recoupe pas les verrous
# à une clé des tâches planifiées, notifications/services.py).
ADDRESS_LOCK_SPACE = 7_240_100


def _lock_address(email):
    """Verrou consultatif, jusqu'à la fin de la transaction, sur la boîte aux lettres d'une adresse.

    Le plafond « rendez-vous à venir par adresse » était compté sous le verrou du SEUL professeur demandé : deux
    réservations simultanées chez deux professeurs comptaient toutes deux « 0 » et passaient (audit
    bugs-fonctionnels#7). Pris APRÈS le verrou du professeur, et seulement par create_booking et
    correct_family_email : aucun interblocage possible.
    """
    key = blocklist.canonical_address(email) or email
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, hashtext(%s))", [ADDRESS_LOCK_SPACE, key])


def upcoming_for_address(email, now, exclude_pk=None):
    """Rendez-vous à venir d'une même boîte aux lettres, variantes « +… » comprises (jean+1@x.fr = jean@x.fr).

    Les réservations en attente de confirmation comptent aussi : elles bloquent un créneau. Une demande prioritaire à
    confirmer compte aussi : confirmée, elle deviendrait un rendez-vous de plus.
    """
    canonical = blocklist.canonical_address(email)
    if canonical:
        local, _, domain = canonical.rpartition("@")
        same = Q(email=canonical) | Q(email__startswith=f"{local}+", email__endswith=f"@{domain}")
    else:
        same = Q(email=email)
    queryset = Booking.objects.filter(
        same, status__in=(*Booking.UPCOMING_STATUSES, Booking.Status.CLAIM), starts_at__gt=now
    )
    if exclude_pk is not None:
        queryset = queryset.exclude(pk=exclude_pk)
    return queryset.count()


def _snapshot(booking):
    values = {
        "teacher": booking.teacher.display_name,
        "starts_at": booking.starts_at.isoformat(),
        "ends_at": booking.ends_at.isoformat(),
        "student_last_name": booking.student_last_name,
        "student_first_name": booking.student_first_name,
        "instrument": booking.instrument,
        "email": booking.email,
        "phone": booking.phone,
    }
    if booking.priority_reason:
        # Réponse de la famille : clé non sûre, effacée par l'anonymisation comme les noms.
        values["priority_answer"] = booking.priority_answer
    return values


# ---------------------------------------------------------------------------
# Créneaux prioritaires : réponse, remplacement d'un rendez-vous « Non » (core/services/priority.py)
# ---------------------------------------------------------------------------


def _checked_answer(slot, answer, by_family):
    """Réponse gardée sur le rendez-vous pour ce créneau : « yes », « no » ou "".

    Créneau ordinaire : aucune réponse. Créneau prioritaire : la famille doit répondre (PriorityAnswerRequired) ;
    un agent peut laisser la réponse vide.
    """
    if not slot.priority:
        return ""
    answer = (answer or "").strip()
    if answer in priority.ANSWERS:
        return answer
    if by_family:
        raise PriorityAnswerRequired()
    return ""


def _take_over(slot, now):
    """Verrouille et revérifie le rendez-vous « Non » que `slot` peut remplacer. Le professeur est DÉJÀ verrouillé.

    Renvoie ce rendez-vous, ou None s'il a été annulé entre-temps (le créneau est alors simplement libre : aucun autre
    rendez-vous ne peut s'y glisser tant que le verrou du professeur est tenu). Refuse (ReplacementRefused) s'il n'est
    plus remplaçable : réponse corrigée en « Oui », date limite passée, rendez-vous effacé…
    """
    old = _lock(slot.replaces)
    if old.status in Booking.FREEING_STATUSES:
        return None
    still_there = old.starts_at < slot.ends_at and slot.starts_at < old.ends_at
    if not still_there or not priority.is_replaceable(old, slot.replace_hours, now):
        raise ReplacementRefused()
    return old


def _replace_locked(old, *, by_reference, actor, now):
    """Annule le rendez-vous « Non » DÉJÀ verrouillé et revérifié (_take_over) : un élève prioritaire prend sa place.

    Même annulation que celle d'un agent (historique, rappels retirés, professeur prévenu), avec le motif
    REPLACED_REASON et la référence du rendez-vous qui le remplace ; la famille reçoit l'e-mail « family_replaced »
    (lien pour choisir un autre créneau chez le même professeur) au lieu de l'annulation ordinaire. Une réservation en
    attente de confirmation (adresse jamais vérifiée) est annulée sans e-mail, comme toute annulation. À appeler AVANT
    d'enregistrer le rendez-vous prioritaire : la contrainte booking_no_overlap refuse deux rendez-vous à la même heure.
    """
    unverified = old.status == Booking.Status.PENDING
    _apply_cancel(
        old,
        actor,
        priority.REPLACED_REASON,
        now,
        notify_family=False,
        changes={priority.REPLACED_BY_KEY: by_reference},
        teacher_extra={"replaced": True},
    )
    if not unverified:
        _family_email(
            "family_replaced",
            old,
            f"v{old.version}",
            priority_someone=priority.someone(old.priority_reason),
            priority_offered_to=priority.offered_to(old.priority_reason),
        )
    return old


def _link_replacement(old, new):
    """« Qui remplace qui » : le rendez-vous remplacé garde la trace de celui qui a pris sa place."""
    if old is not None:
        Booking.objects.filter(pk=old.pk).update(replaced_by=new)
        old.replaced_by = new


def _replacing_actor(actor):
    """Auteur noté dans l'historique du rendez-vous remplacé : l'agent, ou « Réservation d'un élève prioritaire ».

    Jamais « Famille (lien personnel) » : ce n'est pas la famille de ce rendez-vous qui l'a annulé.
    """
    if actor.type == BookingEvent.ActorType.STAFF:
        return actor
    return Actor.system("Réservation d'un élève prioritaire")


# ---------------------------------------------------------------------------
# Création
# ---------------------------------------------------------------------------


def create_booking(
    *,
    teacher_id,
    starts_at,
    student,
    idempotency_key=None,
    actor=None,
    now=None,
    email_verified=False,
    priority_answer=None,
    allow_personal=False,
    allow_replace=True,
):
    """Réserve un créneau. Renvoie (booking, created).

    Si idempotency_key a déjà servi, renvoie la réservation existante sans en
    créer une autre (double clic, renvoi du formulaire).
    `email_verified` : l'adresse vient d'être prouvée (la famille a ouvert le lien reçu à cette adresse, voir
    rebook_after_expiry) ; la confirmation par e-mail n'est alors pas redemandée.
    `priority_answer` (« yes » / « no ») : réponse à la question d'un créneau prioritaire, obligatoire pour une
    famille sur un tel créneau. Créneau prioritaire déjà réservé avec « Non » et encore remplaçable : seul « yes » est
    accepté ; le rendez-vous « Non » est alors annulé et remplacé dans la même transaction (sous le verrou du
    professeur, puis celui de ce rendez-vous). Si la confirmation par e-mail est exigée, rien n'est retiré à la première
    famille : une demande prioritaire (statut CLAIM, sans occuper le créneau) attend la confirmation (confirm_claim).
    Créneau bloqué par un créneau personnel : jamais pour une famille (il ne lui est pas proposé : SlotUnavailable) ;
    un agent y place le rendez-vous seulement avec `allow_personal` (sinon PersonalSlotConflict, rien n'est créé).
    `allow_replace` faux (agent qui consulte l'agenda sans le gérer, version 0.7.0-rc3) : un créneau occupé par un
    rendez-vous « Non » remplaçable est refusé comme un créneau pris (SlotUnavailable) ; rien n'est retiré à personne.
    """
    now = now or timeutils.now()
    actor = actor or Actor.family()
    settings = SiteSettings.load()
    if idempotency_key:
        existing = Booking.objects.select_related("teacher").filter(idempotency_key=idempotency_key).first()
        if existing:
            return existing, False
    _check_blocklist(student.email, actor)
    try:
        with transaction.atomic():
            # Verrou par professeur : les réservations d'un même professeur passent une par une.
            teacher = Teacher.objects.select_for_update().filter(pk=teacher_id, active=True).first()
            if teacher is None:
                raise SlotUnavailable("Ce professeur ne propose plus de rendez-vous en ligne.")
            by_staff = actor.type == BookingEvent.ActorType.STAFF
            slot = availability.find_slot(
                teacher,
                starts_at,
                now=now,
                settings=settings,
                include_replaceable=True,
                include_personal=by_staff,
                # Délai minimal avant le rendez-vous (audit MET-03) : réservation EN LIGNE seulement (une famille, y
                # compris par son lien personnel) ; une saisie d'un agent n'y est pas soumise.
                family=actor.type == BookingEvent.ActorType.FAMILY,
            )
            if slot is None:
                raise SlotUnavailable()
            if slot.replaces is not None and not allow_replace:
                raise SlotUnavailable()
            if slot.personal and not allow_personal:
                raise PersonalSlotConflict(slot.personal)
            answer = _checked_answer(slot, priority_answer, actor.type == BookingEvent.ActorType.FAMILY)
            old = None
            if slot.replaces is not None:
                if answer != priority.YES:
                    raise ReplacementRefused()
                # Verrou du rendez-vous « Non » AVANT celui de l'adresse : même ordre que correct_family_email.
                old = _take_over(slot, now)
            email = blocklist.normalize_email(student.email)
            if settings.max_active_bookings_per_email:
                _lock_address(email)
                if upcoming_for_address(email, now) >= settings.max_active_bookings_per_email:
                    raise LimitReached()
            # Confirmation par e-mail (si l'administrateur l'exige) : réservations en ligne seulement, jamais
            # celles saisies par un agent. Le créneau est bloqué tout de suite, comme une réservation confirmée.
            needs_confirmation = confirmation.required_for(actor, settings) and not email_verified
            # Remplacement à confirmer par e-mail : demande prioritaire, le rendez-vous « Non » reste en place.
            claim = old is not None and needs_confirmation
            if claim:
                status = Booking.Status.CLAIM
            else:
                status = Booking.Status.PENDING if needs_confirmation else Booking.Status.CONFIRMED
            reference = new_reference()
            if old is not None and not claim:
                _replace_locked(old, by_reference=reference, actor=_replacing_actor(actor), now=now)
            booking = Booking.objects.create(
                reference=reference,
                teacher=teacher,
                starts_at=slot.starts_at,
                ends_at=slot.ends_at,
                student_last_name=student.student_last_name.strip(),
                student_first_name=student.student_first_name.strip(),
                email=email,
                instrument=student.instrument.strip(),
                phone=student.phone.strip(),
                idempotency_key=idempotency_key or None,
                source=Booking.Source.PUBLIC if actor.type == BookingEvent.ActorType.FAMILY else Booking.Source.STAFF,
                status=status,
                confirm_by=confirmation.deadline_for(now, slot.starts_at, settings) if needs_confirmation else None,
                priority_reason=slot.priority_reason if slot.priority else "",
                priority_answer=answer,
            )
            if not claim:
                _link_replacement(old, booking)
            tokens.issue_link(booking)
            changes = _snapshot(booking)
            if old is not None and not claim:
                changes[priority.REPLACES_KEY] = old.reference
            record_event(booking, actor, BookingEvent.Action.CREATED, changes)
            if needs_confirmation:
                # Demande de confirmation seulement : le professeur ne sera prévenu qu'à la confirmation.
                confirmation.queue_request(booking, "v1")
            else:
                _family_email("family_confirmation", booking, "v1")
                mail.notify_teacher(booking, "created", actor=actor.user)
            return booking, True
    except IntegrityError as exc:
        name = _constraint_name(exc)
        if idempotency_key and "idempotency" in name:
            existing = Booking.objects.select_related("teacher").filter(idempotency_key=idempotency_key).first()
            if existing:
                return existing, False
        if name == "booking_no_overlap" or "idempotency" in name:
            raise SlotUnavailable() from exc
        raise


# ---------------------------------------------------------------------------
# Déplacement, annulation, modification, présence
# ---------------------------------------------------------------------------


# Clé de l'historique d'un déplacement fait sans prévenir la famille (case « Prévenir la famille » décochée).
FAMILY_NOT_NOTIFIED_KEY = "famille_non_prevenue"


def move_booking(
    *,
    booking_id,
    new_starts_at,
    expected_version,
    actor,
    new_teacher_id=None,
    now=None,
    priority_answer=None,
    allow_personal=False,
    notify_family=True,
    keep_duration=True,
):
    """Déplace un rendez-vous vers un créneau libre.

    `keep_duration` (version 0.7.0-rc2, durées différentes selon les heures) : vrai (glisser-déposer de l'agenda, qui
    déplace une case telle qu'elle est), le rendez-vous garde sa durée, découpée depuis le début du bloc d'arrivée
    comme avant ; faux (choix dans la liste des créneaux : famille, page « Déplacer » d'un agent), il prend le créneau
    choisi tel qu'il est proposé, début ET fin de la grille d'arrivée (15 minutes le mardi matin, 1 heure l'après-midi).

    `notify_family` (agent seulement ; case « Prévenir la famille » du glisser-déposer et de la page « Déplacer ») :
    faux, la famille ne reçoit pas l'e-mail du déplacement (le professeur est prévenu comme d'habitude, et
    l'historique le dit). Une réservation en attente de confirmation reçoit toujours sa nouvelle demande de
    confirmation : sans elle, la famille ne pourrait pas confirmer le nouvel horaire. Le prochain e-mail à la famille
    citera l'horaire qu'elle connaît (mail.family_known_schedule). Un e-mail à la famille encore en file qui citait
    l'ancien horaire (confirmation juste après la réservation, panne de messagerie) part au nouvel horaire à sa place
    (_refresh_unsent_family_email ; `family_email_refreshed` du rendez-vous renvoyé).

    Créneau prioritaire : `priority_answer` (« yes » / « no ») est obligatoire pour la famille ; un agent peut la
    laisser vide (None garde la réponse déjà donnée si le rendez-vous était sur un créneau prioritaire). Créneau
    prioritaire déjà réservé avec « Non » et encore remplaçable : seul « yes » est accepté, et le rendez-vous « Non »
    est annulé et remplacé dans la même transaction. Une réservation en attente de confirmation (déplacée par un
    agent) ne remplace jamais personne : PendingCannotReplace. Créneau bloqué par un créneau personnel : jamais pour
    la famille ; un agent seulement avec `allow_personal` (sinon PersonalSlotConflict, rien n'est modifié).
    """
    now = now or timeutils.now()
    by_family = actor.type == BookingEvent.ActorType.FAMILY
    try:
        with transaction.atomic():
            # Ordre des verrous : PROFESSEUR(S) puis rendez-vous, comme la fermeture avec annulation groupée
            # (administration). L'ordre inverse permettrait un interblocage entre un déplacement et une fermeture.
            known_teacher = Booking.objects.filter(pk=booking_id).values_list("teacher_id", flat=True).first()
            if known_teacher is None:
                raise BookingError("Rendez-vous introuvable.")
            wanted = {known_teacher, new_teacher_id or known_teacher}
            list(Teacher.objects.select_for_update().filter(pk__in=wanted).order_by("pk"))
            booking = _lock(booking_id)
            if booking.teacher_id != known_teacher:  # déplacé par quelqu'un d'autre entre-temps
                raise VersionConflict()
            _check_version(booking, expected_version)
            # Un agent peut déplacer une réservation en attente de confirmation ; la famille, non
            # (family_can_change exige une réservation confirmée).
            pending = booking.status == Booking.Status.PENDING and not by_family
            if (booking.status != Booking.Status.CONFIRMED and not pending) or booking.anonymized_at:
                raise InvalidStatus()
            if booking.starts_at <= now:
                raise InvalidStatus("Ce rendez-vous a déjà commencé : il ne peut plus être déplacé.")
            if by_family:
                _check_family_cutoff(booking, now)
                _check_blocklist(booking.email, actor, "Modification impossible en ligne. Contactez le conservatoire.")
                new_teacher_id = None
            target_id = new_teacher_id or booking.teacher_id
            target = Teacher.objects.select_for_update().filter(pk=target_id).first()
            if target is None or (by_family and not target.active):
                raise SlotUnavailable()
            slot = availability.find_slot(
                target,
                new_starts_at,
                duration=booking.duration if keep_duration else None,
                now=now,
                exclude_booking_id=booking.pk,
                enforce_horizon=by_family,
                include_replaceable=True,
                include_personal=not by_family,
                family=by_family,
            )
            if slot is None:
                raise SlotUnavailable()
            if slot.personal and not allow_personal:
                raise PersonalSlotConflict(slot.personal)
            if slot.priority and priority_answer is None and not by_family and booking.priority_reason:
                answer = booking.priority_answer  # agent : la réponse déjà donnée est gardée
            else:
                answer = _checked_answer(slot, priority_answer, by_family)
            replaced = None
            if slot.replaces is not None:
                if answer != priority.YES:
                    raise ReplacementRefused()
                replaced = _take_over(slot, now)
                if replaced is not None and pending:
                    # Réservation pas encore confirmée : elle ne retire pas sa place à une famille « Non » (elle peut
                    # encore expirer, et un rendez-vous remplacé ne revient jamais). Rien n'est modifié.
                    raise PendingCannotReplace()
            before = {
                "teacher": booking.teacher.display_name,
                "starts_at": booking.starts_at.isoformat(),
                "ends_at": booking.ends_at.isoformat(),
            }
            # Ancien horaire, rappelé dans l'e-mail à la famille : elle sait quel horaire oublier.
            previous = mail.previous_labels(booking.starts_at, booking.ends_at, booking.teacher.display_name)
            old_teacher = booking.teacher
            if replaced is not None:
                # Avant l'enregistrement : la contrainte booking_no_overlap refuse deux rendez-vous à la même heure.
                _replace_locked(replaced, by_reference=booking.reference, actor=_replacing_actor(actor), now=now)
            booking.teacher = target
            if target.pk != known_teacher and booking.category_id is not None:
                # Catégorie propre à l'agenda de l'ancien professeur : elle n'existe pas dans celui du nouveau. Le
                # rendez-vous reprend sa catégorie de base (une catégorie commune reste).
                category_teacher = (
                    AgendaCategory.objects.filter(pk=booking.category_id).values_list("teacher_id", flat=True).first()
                )
                if category_teacher is not None:
                    booking.category = None
            booking.starts_at = slot.starts_at
            booking.ends_at = slot.ends_at
            booking.priority_reason = slot.priority_reason if slot.priority else ""
            booking.priority_answer = answer
            if pending:
                # L'échéance de confirmation ne dépasse jamais le début du rendez-vous.
                booking.confirm_by = min(booking.confirm_by, slot.starts_at)
            booking.version += 1
            booking.save()
            _link_replacement(replaced, booking)
            changes = {
                "avant": before,
                "après": {
                    "teacher": target.display_name,
                    "starts_at": slot.starts_at.isoformat(),
                    "ends_at": slot.ends_at.isoformat(),
                },
            }
            if slot.priority:
                changes["priority_answer"] = answer
            if replaced is not None:
                changes[priority.REPLACES_KEY] = replaced.reference
            silent = not notify_family and not by_family and not pending
            if silent:
                changes[FAMILY_NOT_NOTIFIED_KEY] = True
            record_event(booking, actor, BookingEvent.Action.MOVED, changes)
            _cancel_pending_reminders(booking)
            if pending:
                # Adresse non vérifiée : pas d'e-mail de déplacement, et rien au professeur (jamais prévenu).
                # La demande de confirmation est refaite avec le nouvel horaire (celle pas encore partie est retirée).
                confirmation.cancel_queued_requests(booking)
                confirmation.queue_request(booking, f"v{booking.version}")
                return booking
            # L'ancien horaire cité est celui que la famille connaît : si l'avis d'un déplacement précédent n'est pas
            # encore parti (deux déplacements dans la même minute, panne), ce n'est pas l'horaire intermédiaire.
            # Revenu à l'horaire qu'elle connaît : l'e-mail dit que rien ne change (relecture de
            # bugs-fonctionnels#1). Le professeur n'est cité que s'il a changé.
            if not silent:
                family_previous = mail.moved_context(booking, mail.family_known_schedule(booking), previous)
                _family_email("family_moved", booking, f"v{booking.version}", **family_previous)
            else:
                booking.family_email_refreshed = _refresh_unsent_family_email(booking, previous)
            if target.pk == known_teacher:
                mail.notify_teacher(booking, "moved", actor=actor.user, extra=previous)
            else:
                # Vers un autre professeur (audit bugs-fonctionnels#3) : celui qui perd le rendez-vous est prévenu
                # que son créneau est libéré ; pour celui qui le reçoit, c'est un nouveau rendez-vous.
                mail.notify_teacher(booking, "moved_out", actor=actor.user, extra=previous, teacher=old_teacher)
                mail.notify_teacher(booking, "moved_in", actor=actor.user, extra=previous)
            return booking
    except IntegrityError as exc:
        if _constraint_name(exc) == "booking_no_overlap":
            raise SlotUnavailable() from exc
        raise


def _refresh_unsent_family_email(booking, previous):
    """Déplacement « sans prévenir la famille » : un e-mail à la famille encore en file (confirmation, déplacement
    précédent, nouveau lien), qui cite l'ancien horaire, ne doit pas partir tel quel.

    Il est remplacé par le même e-mail au nouvel horaire (supersede retire l'ancien) : la famille n'a encore rien
    reçu, et ce message lui donne l'horaire juste et son lien personnel. Sans lui, une confirmation à une heure fausse
    partirait (après une panne de messagerie, ou un déplacement juste après la réservation). Renvoie le type de
    l'e-mail remplacé, ou None s'il n'y en avait aucun (rien ne part alors, comme l'agent l'a choisi).
    """
    waiting = (
        OutboundEmail.objects.filter(
            booking=booking, kind__in=mail.FAMILY_STATE_KINDS, status__in=mail.UNSENT_STATUSES
        )
        .exclude(body_text__in=mail.ERASED_BODIES)
        .order_by("-pk")
        .values_list("kind", flat=True)
        .first()
    )
    if waiting is None:
        return None
    extra = {}
    if waiting == "family_moved":
        extra = mail.moved_context(booking, mail.family_known_schedule(booking), previous)
    _family_email(waiting, booking, f"v{booking.version}", **extra)
    return waiting


# ---------------------------------------------------------------------------
# Durée d'un rendez-vous (version 0.6.1)
# ---------------------------------------------------------------------------

# Décision du propriétaire : « Étirer la durée d'un rendez-vous : oui si personne n'a réservé là où l'étirement va, il
# ne faut pas de chevauchement. » Durée de 15 minutes au moins, 4 heures au plus ; la nouvelle fin tombe sur un quart
# d'heure de l'horloge (comme la poignée de l'agenda), le jour même.
DURATION_STEP_MINUTES = 15
MIN_DURATION_MINUTES = 15
MAX_DURATION_MINUTES = 240
# Clé de l'historique d'un changement de durée (action « moved », avec « avant » / « après » comme un déplacement :
# les e-mails qui citent l'horaire connu du destinataire, mail.state_at, s'en servent tels quels).
DURATION_CHANGED_KEY = "duree_changee"


@dataclass(frozen=True)
class DurationObstacle:
    """Ce qui occupe déjà les heures où le rendez-vous s'étendrait."""

    kind: str  # « booking », « pending », « claim », « personal », « closure »
    starts_at: dt.datetime
    ends_at: dt.datetime
    title: str = ""

    @property
    def text(self):
        """« un autre rendez-vous (15:00 – 15:30) », « le créneau personnel « Réunion » (…) »…"""
        span = _span_text(self.starts_at, self.ends_at)
        if self.kind == "pending":
            return f"une réservation en attente de confirmation ({span})"
        if self.kind == "claim":
            return f"une demande prioritaire en attente ({span})"
        if self.kind == "personal":
            return f"le créneau personnel «\u00a0{self.title}\u00a0» ({span})"
        if self.kind == "closure":
            return f"une fermeture ({span})"
        return f"un autre rendez-vous ({span})"


def minutes_text(minutes):
    """« 45 min », « 1 h », « 1 h 30 »."""
    hours, rest = divmod(int(minutes), 60)
    if not hours:
        return f"{rest}\u00a0min"
    return f"{hours}\u00a0h" + (f"\u00a0{rest:02d}" if rest else "")


def _span_text(starts_at, ends_at):
    start, end = timeutils.to_local(starts_at), timeutils.to_local(ends_at)
    if start.date() == end.date():
        return f"{start:%H:%M} – {end:%H:%M}"
    return f"du {start:%d/%m} {start:%H:%M} au {end:%d/%m} {end:%H:%M}"


class DurationRefused(BookingError):
    """Nouvelle durée refusée : elle chevaucherait `obstacles`, ou elle n'est pas valable (message)."""

    message = "Cette durée n'est pas possible."

    def __init__(self, message=None, obstacles=()):
        self.obstacles = tuple(obstacles)
        if message is None and self.obstacles:
            listed = ", ".join(item.text for item in self.obstacles)
            message = (
                f"Le rendez-vous chevaucherait {listed}. Sa durée n'a pas changé : choisissez une fin plus tôt, ou "
                "libérez d'abord ces heures."
            )
        super().__init__(message)


def duration_problem(booking, new_ends_at):
    """Message si la nouvelle fin n'est pas une durée permise (trop courte, trop longue, hors quart d'heure, autre
    jour) ; "" sinon. Le chevauchement est vérifié à part (duration_obstacles)."""
    utc = dt.timezone.utc
    start, end = booking.starts_at.astimezone(utc), new_ends_at.astimezone(utc)
    minutes = (end - start).total_seconds() / 60
    if timeutils.to_local(new_ends_at).date() != timeutils.to_local(booking.starts_at).date() or minutes <= 0:
        return "La fin doit être après le début du rendez-vous, le même jour."
    if minutes < MIN_DURATION_MINUTES:
        return f"Un rendez-vous dure au moins {MIN_DURATION_MINUTES}\u00a0minutes."
    if minutes > MAX_DURATION_MINUTES:
        return f"Un rendez-vous dure au plus {MAX_DURATION_MINUTES // 60}\u00a0heures."
    local_end = timeutils.to_local(new_ends_at)
    if local_end.minute % DURATION_STEP_MINUTES or local_end.second or local_end.microsecond:
        return "Choisissez une fin au quart d'heure près (par exemple 15:00, 15:15, 15:30 ou 15:45)."
    return ""


def duration_obstacles(booking, new_ends_at):
    """Ce qui occupe déjà les heures ajoutées [fin actuelle, nouvelle fin) chez ce professeur : autres rendez-vous
    (en attente de confirmation et demandes prioritaires compris), créneaux personnels « Bloquer les réservations »,
    fermetures. Liste vide pour un raccourcissement. Trois requêtes."""
    utc = dt.timezone.utc
    added_start = max(booking.ends_at, booking.starts_at).astimezone(utc)
    added_end = new_ends_at.astimezone(utc)
    if added_end <= added_start:
        return []
    overlapping = {"teacher_id": booking.teacher_id, "starts_at__lt": added_end, "ends_at__gt": added_start}
    found = []
    others = (
        Booking.objects.filter(**overlapping)
        .exclude(pk=booking.pk)
        .exclude(status=Booking.Status.CANCELLED)
        .values_list("status", "starts_at", "ends_at")
    )
    kinds = {Booking.Status.PENDING: "pending", Booking.Status.CLAIM: "claim"}
    for status, starts_at, ends_at in others:
        found.append(DurationObstacle(kinds.get(status, "booking"), starts_at, ends_at))
    for title, starts_at, ends_at in PersonalSlot.objects.filter(blocks_bookings=True, **overlapping).values_list(
        "title", "starts_at", "ends_at"
    ):
        found.append(DurationObstacle("personal", starts_at, ends_at, title))
    for starts_at, ends_at in AvailabilityException.objects.filter(
        kind=AvailabilityException.Kind.CLOSED, **overlapping
    ).values_list("starts_at", "ends_at"):
        found.append(DurationObstacle("closure", starts_at, ends_at))
    return sorted(found, key=lambda item: item.starts_at.astimezone(utc))


def outside_opening_hours(booking, new_ends_at):
    """Vrai si [début, nouvelle fin) dépasse les heures d'ouverture du professeur ce jour-là (horaires de la semaine
    et ouvertures ponctuelles). C'est permis si rien ne chevauche : l'agent décide, la page l'avertit seulement."""
    utc = dt.timezone.utc
    day = timeutils.to_local(booking.starts_at).date()
    ranges = availability.opening_hours_by_day(booking.teacher, day, day)[day]
    start, end = booking.starts_at.astimezone(utc), new_ends_at.astimezone(utc)
    return not any(first <= start and end <= last for first, last in ranges)


def change_duration(*, booking_id, new_ends_at, expected_version, actor, notify_family=True, now=None):
    """Change la durée d'un rendez-vous (agent seulement) : même début, nouvelle fin. Renvoie le rendez-vous.

    Refusé (DurationRefused) si la durée n'est pas permise (duration_problem) ou si le rendez-vous chevaucherait un
    autre rendez-vous (en attente de confirmation et demande prioritaire compris), un créneau personnel bloquant ou
    une fermeture (duration_obstacles). Tout est revérifié sous le verrou du professeur, puis du rendez-vous (même
    ordre que move_booking) ; la contrainte booking_no_overlap reste la garantie ultime. Hors des heures d'ouverture :
    permis (le rendez-vous renvoyé porte `outside_hours`, que la page dit à l'agent).

    E-mails : ceux d'un déplacement. La famille reçoit l'avis de changement d'horaire (« family_moved »), sauf si
    `notify_family` est faux (case « Prévenir la famille » décochée ; un e-mail à la famille encore en file part au
    nouvel horaire à sa place, comme pour un déplacement) ; une réservation en attente reçoit sa nouvelle demande de
    confirmation. Le professeur est prévenu comme d'habitude.
    Les créneaux libres recouverts ne sont plus proposés aux familles : le moteur de disponibilités retire tout créneau
    qui chevauche un rendez-vous.
    """
    now = now or timeutils.now()
    if actor.type != BookingEvent.ActorType.STAFF:
        raise InvalidStatus("Seul un agent peut changer la durée d'un rendez-vous.")
    try:
        with transaction.atomic():
            teacher_id = Booking.objects.filter(pk=booking_id).values_list("teacher_id", flat=True).first()
            if teacher_id is None:
                raise BookingError("Rendez-vous introuvable.")
            Teacher.objects.select_for_update().filter(pk=teacher_id).first()
            booking = _lock(booking_id)
            if booking.teacher_id != teacher_id:  # déplacé chez un autre professeur entre-temps
                raise VersionConflict()
            _check_version(booking, expected_version)
            pending = booking.status == Booking.Status.PENDING
            if booking.status not in Booking.UPCOMING_STATUSES or booking.anonymized_at:
                raise InvalidStatus()
            if booking.starts_at <= now:
                raise InvalidStatus("Ce rendez-vous a déjà commencé : sa durée ne peut plus changer.")
            problem = duration_problem(booking, new_ends_at)
            if problem:
                raise DurationRefused(problem)
            utc = dt.timezone.utc
            if new_ends_at.astimezone(utc) == booking.ends_at.astimezone(utc):
                raise DurationRefused("C'est déjà la durée de ce rendez-vous.")
            obstacles = duration_obstacles(booking, new_ends_at)
            if obstacles:
                raise DurationRefused(obstacles=obstacles)
            before_minutes = booking.duration
            before = {
                "teacher": booking.teacher.display_name,
                "starts_at": booking.starts_at.isoformat(),
                "ends_at": booking.ends_at.isoformat(),
            }
            previous = mail.previous_labels(booking.starts_at, booking.ends_at, booking.teacher.display_name)
            booking.ends_at = new_ends_at
            booking.version += 1
            booking.save()
            changes = {
                "avant": before,
                "après": {
                    "teacher": booking.teacher.display_name,
                    "starts_at": booking.starts_at.isoformat(),
                    "ends_at": booking.ends_at.isoformat(),
                },
                DURATION_CHANGED_KEY: {"avant": before_minutes, "après": booking.duration},
            }
            silent = not notify_family and not pending
            if silent:
                changes[FAMILY_NOT_NOTIFIED_KEY] = True
            record_event(booking, actor, BookingEvent.Action.MOVED, changes)
            _cancel_pending_reminders(booking)
            booking.outside_hours = outside_opening_hours(booking, booking.ends_at)
            booking.family_email_refreshed = None
            if pending:
                # Adresse non vérifiée : la demande de confirmation est refaite avec le nouvel horaire ; le professeur
                # n'est pas prévenu (il ne l'est qu'à la confirmation).
                confirmation.cancel_queued_requests(booking)
                confirmation.queue_request(booking, f"v{booking.version}")
                return booking
            if silent:
                booking.family_email_refreshed = _refresh_unsent_family_email(booking, previous)
            else:
                family_previous = mail.moved_context(booking, mail.family_known_schedule(booking), previous)
                _family_email("family_moved", booking, f"v{booking.version}", **family_previous)
            mail.notify_teacher(booking, "moved", actor=actor.user, extra=previous)
            return booking
    except IntegrityError as exc:
        if _constraint_name(exc) == "booking_no_overlap":
            raise DurationRefused(
                "Ces heures viennent d'être réservées. La durée du rendez-vous n'a pas changé : vérifiez l'agenda."
            ) from exc
        raise


def _apply_cancel(
    booking,
    actor,
    reason,
    now,
    notify_family=True,
    notify_teacher=True,
    changes=None,
    hide_reason=False,
    withdraw_teacher_notices=True,
    teacher_extra=None,
):
    """Annule un rendez-vous DÉJÀ verrouillé et vérifié (statut, version) : historique, rappels, e-mails.

    `withdraw_teacher_notices` : retirer ici les annonces au professeur encore en file ; l'annulation en masse le fait
    une seule fois pour tout le lot (une requête au lieu d'une par rendez-vous).
    `teacher_extra` : précisions pour l'e-mail au professeur (remplacement par un élève prioritaire).
    """
    if booking.status in Booking.AWAITING_STATUSES:
        # Réservation jamais confirmée : l'adresse n'est pas vérifiée et le professeur n'a jamais été prévenu.
        # Personne n'est donc averti, et la demande de confirmation qui n'est pas encore partie est retirée.
        notify_family = notify_teacher = False
        confirmation.cancel_queued_requests(booking)
    if booking.status == Booking.Status.CLAIM:
        # Demande prioritaire : elle n'occupait pas le créneau (historique et pages de la famille, priority.was_claim).
        changes = {**(changes or {}), priority.CLAIM_KEY: True}
    booking.status = Booking.Status.CANCELLED
    booking.cancelled_at = now
    booking.cancellation_reason = (reason or "").strip()[:300]
    booking.version += 1
    booking.save()
    record_event(
        booking, actor, BookingEvent.Action.CANCELLED, {"motif": booking.cancellation_reason, **(changes or {})}
    )
    _cancel_pending_reminders(booking)
    if notify_family:
        # hide_reason : l'e-mail ne cite pas le motif (« réservation frauduleuse » n'est pas à écrire à une
        # personne dont l'adresse a peut-être été usurpée).
        _family_email("family_cancelled", booking, f"v{booking.version}", hide_reason=hide_reason)
    if notify_teacher:
        mail.notify_teacher(booking, "cancelled", actor=actor.user, extra=teacher_extra)
    if withdraw_teacher_notices:
        # Annonce au professeur (« Nouveau rendez-vous », « déplacé ») encore en file : elle ne part plus, même quand
        # aucun e-mail d'annulation ne la remplace (professeur auteur de l'annulation, effacement…).
        mail.cancel_teacher_schedule_notices([booking.pk])
    return booking


def cancel_booking(*, booking_id, expected_version, actor, reason="", notify_family=True, now=None):
    now = now or timeutils.now()
    with transaction.atomic():
        booking = _lock(booking_id)
        _check_version(booking, expected_version)
        by_family = actor.type == BookingEvent.ActorType.FAMILY
        if booking.status not in (*Booking.UPCOMING_STATUSES, Booking.Status.CLAIM):
            raise InvalidStatus()
        if booking.status in Booking.AWAITING_STATUSES:
            # Demande prioritaire à confirmer (CLAIM) : traitée comme une réservation en attente de confirmation.
            # Réservation en attente de confirmation : un agent (ou une fermeture) peut l'annuler, et la famille aussi
            # depuis le lien reçu, avant l'échéance (une famille qui s'est trompée de créneau le libère tout de suite
            # au lieu de le bloquer jusqu'à l'échéance). Personne n'est prévenu (_apply_cancel). Pas de délai limite :
            # le professeur n'a jamais été prévenu de cette réservation.
            if by_family and confirmation.is_overdue(booking, now):
                raise InvalidStatus("Le délai pour confirmer cette réservation est dépassé : elle est déjà annulée.")
        elif by_family:
            _check_family_cutoff(booking, now)
        return _apply_cancel(booking, actor, reason, now, notify_family=notify_family)


# Clé d'idempotence des réservations refaites depuis le lien d'une réservation expirée (rebook_after_expiry).
REBOOK_KEY_PREFIX = "rebook-"


def rebookings_of(booking):
    """Réservations refaites depuis le lien de cette réservation expirée, la plus récente d'abord."""
    key = f"{REBOOK_KEY_PREFIX}{booking.pk}"
    return (
        Booking.objects.select_related("teacher")
        .filter(Q(idempotency_key=key) | Q(idempotency_key__startswith=f"{key}-"))
        .order_by("-created_at", "-pk")
    )


def rebook_after_expiry(*, booking_id, now=None):
    """« Réserver de nouveau ce créneau » depuis le lien d'une réservation annulée faute de confirmation.

    Renvoie (réservation, créée ?). Mêmes élève, adresse et créneau, sans rien ressaisir. Ouvrir le lien
    reçu à cette adresse vient de prouver qu'elle fonctionne : la nouvelle réservation est donc confirmée tout de
    suite (e-mail de confirmation avec un nouveau lien, professeur prévenu). Toutes les règles d'une réservation en
    ligne s'appliquent (créneau libre et revérifié, liste de blocage, plafond par adresse).
    - Une réservation déjà refaite depuis ce lien et toujours active (double clic, ancien e-mail rouvert) est
      renvoyée telle quelle, avec « créée ? » faux, même si elle a été déplacée depuis.
    - Si la dernière réservation refaite a été annulée, une nouvelle est créée, avec une clé suffixée par un
      compteur (relecture du correctif ux-familles#7 : la clé unique renvoyait la réservation annulée, et la page
      annonçait « réservé et confirmé » alors que rien n'était réservé). Deux envois simultanés calculent la même
      clé : un seul crée la réservation.
    L'ancienne réservation, annulée, n'est que lue (jamais verrouillée) : create_booking prend le verrou du
    professeur, et l'ordre « professeur puis rendez-vous » est ainsi respecté.
    """
    now = now or timeutils.now()
    old = Booking.objects.select_related("teacher").filter(pk=booking_id).first()
    if (
        old is None
        or old.status != Booking.Status.CANCELLED
        or old.anonymized_at
        or old.source != Booking.Source.PUBLIC
        or confirmation.outcome_of(old) != confirmation.EXPIRED
    ):
        raise InvalidStatus()
    previous = list(rebookings_of(old))
    if previous and previous[0].status != Booking.Status.CANCELLED:
        return previous[0], False
    key = f"{REBOOK_KEY_PREFIX}{old.pk}" + (f"-{len(previous) + 1}" if previous else "")
    return create_booking(
        teacher_id=old.teacher_id,
        starts_at=old.starts_at,
        student=StudentInput(
            student_last_name=old.student_last_name,
            student_first_name=old.student_first_name,
            email=old.email,
            instrument=old.instrument,
            phone=old.phone,
        ),
        idempotency_key=key,
        actor=Actor.family(),
        now=now,
        email_verified=True,
        # Même créneau : la réponse déjà donnée à la question d'un créneau prioritaire est reprise.
        priority_answer=old.priority_answer or None,
    )


# ---------------------------------------------------------------------------
# Créneaux prioritaires : confirmation d'une demande, autre créneau après un remplacement, date limite modifiée
# ---------------------------------------------------------------------------

# Clé d'idempotence d'un rendez-vous pris depuis le lien d'un rendez-vous remplacé (ou d'une demande prioritaire qui
# n'a pas abouti) : « autre-<identifiant>[-n] ».
ELSEWHERE_KEY_PREFIX = "autre-"


def confirm_reservation(*, booking_id, now=None):
    """« Confirmer ma réservation » (lien personnel) : réservation en attente, ou demande prioritaire (confirm_claim).

    Renvoie (booking, résultat), comme confirmation.confirm. Le statut lu avant les verrous suffit à choisir : une
    réservation ne devient jamais une demande prioritaire, et confirm_claim revérifie tout sous ses verrous.
    """
    status = Booking.objects.filter(pk=booking_id).values_list("status", flat=True).first()
    if status == Booking.Status.CLAIM:
        return confirm_claim(booking_id=booking_id, now=now)
    return confirmation.confirm(booking_id=booking_id, now=now)


def _fail_claim(claim, now):
    """Demande prioritaire DÉJÀ verrouillée qui ne peut plus aboutir : elle est annulée, personne n'est prévenu.

    La famille est sur la page de son lien personnel quand cela arrive : la page explique et propose d'autres créneaux.
    """
    claim.status = Booking.Status.CANCELLED
    claim.cancelled_at = now
    claim.cancellation_reason = priority.CLAIM_FAILED_REASON
    claim.version += 1
    claim.save(update_fields=["status", "cancelled_at", "cancellation_reason", "version", "updated_at"])
    record_event(
        claim,
        Actor.system("Demande prioritaire"),
        BookingEvent.Action.CANCELLED,
        {"motif": priority.CLAIM_FAILED_REASON, priority.CLAIM_FAILED_KEY: True},
    )
    confirmation.cancel_queued_requests(claim)


def confirm_claim(*, booking_id, now=None):
    """La famille prioritaire confirme sa demande : le remplacement a lieu maintenant, s'il est encore possible.

    Verrous : PROFESSEUR, puis la demande, puis le rendez-vous « Non » (ordre de toute l'application). Sous ces
    verrous, le créneau est recalculé :
    - libre (le rendez-vous « Non » a été annulé ou déplacé entre-temps) : la demande devient un rendez-vous ;
    - encore occupé par un rendez-vous « Non » remplaçable : il est annulé (famille et professeur prévenus), puis la
      demande devient un rendez-vous, dans la même transaction ;
    - sinon (date limite passée, autre élève prioritaire arrivé avant, fermeture…) : la demande est annulée, résultat
      CLAIM_FAILED ; la page du lien personnel propose d'autres créneaux.
    Échéance de confirmation passée : expiration, comme une réservation en attente. Renvoie (booking, résultat).
    """
    now = now or timeutils.now()
    teacher_id = Booking.objects.filter(pk=booking_id).values_list("teacher_id", flat=True).first()
    if teacher_id is None:
        raise BookingError("Rendez-vous introuvable.")
    try:
        with transaction.atomic():
            teacher = Teacher.objects.select_for_update().filter(pk=teacher_id).first()
            claim = _lock(booking_id)
            if claim.status != Booking.Status.CLAIM:
                return claim, confirmation.outcome_of(claim)
            if claim.anonymized_at is not None:
                return claim, confirmation.CANCELLED
            if confirmation.is_overdue(claim, now):
                confirmation.expire_locked(claim, now)
                return claim, confirmation.EXPIRED
            slot = availability.find_slot(
                teacher,
                claim.starts_at,
                duration=claim.duration,
                now=now,
                enforce_horizon=False,
                include_replaceable=True,
            )
            old = None
            if slot is not None and slot.replaces is not None:
                try:
                    old = _take_over(slot, now)
                except ReplacementRefused:
                    slot = None
            if slot is None:
                _fail_claim(claim, now)
                return claim, CLAIM_FAILED
            if old is not None:
                _replace_locked(old, by_reference=claim.reference, actor=_replacing_actor(Actor.family()), now=now)
            claim.status = Booking.Status.CONFIRMED
            claim.confirmed_at = now
            if slot.priority:
                claim.priority_reason = slot.priority_reason
            claim.version += 1
            claim.save(update_fields=["status", "confirmed_at", "priority_reason", "version", "updated_at"])
            _link_replacement(old, claim)
            record_event(
                claim,
                Actor.family(),
                BookingEvent.Action.CONFIRMED,
                {priority.REPLACES_KEY: old.reference} if old is not None else {},
            )
            confirmation.cancel_queued_requests(claim)
            _family_email("family_confirmation", claim, "confirmed")
            mail.notify_teacher(claim, "created")
            return claim, confirmation.CONFIRMED
    except IntegrityError as exc:
        # Garde-fou : la contrainte booking_no_overlap refuse le rendez-vous (cas imprévu) ; rien n'est modifié.
        if _constraint_name(exc) == "booking_no_overlap":
            raise SlotUnavailable() from exc
        raise


# Résultat de confirm_claim : la demande prioritaire n'a pas abouti (créneau plus remplaçable).
CLAIM_FAILED = "claim_failed"


def rebookings_elsewhere_of(booking):
    """Rendez-vous pris depuis le lien de ce rendez-vous remplacé (ou de cette demande non aboutie), le plus récent
    d'abord."""
    key = f"{ELSEWHERE_KEY_PREFIX}{booking.pk}"
    return (
        Booking.objects.select_related("teacher")
        .filter(Q(idempotency_key=key) | Q(idempotency_key__startswith=f"{key}-"))
        .order_by("-created_at", "-pk")
    )


def can_rebook_elsewhere(booking):
    """Vrai si ce rendez-vous annulé permet de choisir un autre créneau sans rien ressaisir (lien personnel).

    Rendez-vous remplacé par un élève prioritaire, ou demande prioritaire qui n'a pas abouti à sa confirmation.
    """
    return (
        booking.status == Booking.Status.CANCELLED
        and booking.anonymized_at is None
        and (priority.was_replaced(booking) or priority.claim_failed(booking))
    )


def rebook_elsewhere(*, booking_id, starts_at, priority_answer=None, now=None):
    """Nouveau rendez-vous, chez le même professeur, depuis le lien d'un rendez-vous remplacé ou d'une demande
    prioritaire qui n'a pas abouti. Renvoie (rendez-vous, créé ?).

    Mêmes élève et adresse, sans rien ressaisir. Ouvrir le lien reçu à cette adresse vient de la prouver : le
    rendez-vous est confirmé tout de suite (comme rebook_after_expiry). Toutes les règles d'une réservation en ligne
    s'appliquent (créneau revérifié, question d'un créneau prioritaire, liste de blocage, plafond par adresse). Un
    rendez-vous déjà pris depuis ce lien et toujours actif (double clic) est renvoyé tel quel, « créé ? » faux.
    """
    now = now or timeutils.now()
    old = Booking.objects.select_related("teacher").filter(pk=booking_id).first()
    if old is None or not can_rebook_elsewhere(old):
        raise InvalidStatus()
    previous = list(rebookings_elsewhere_of(old))
    if previous and previous[0].status != Booking.Status.CANCELLED:
        return previous[0], False
    key = f"{ELSEWHERE_KEY_PREFIX}{old.pk}" + (f"-{len(previous) + 1}" if previous else "")
    return create_booking(
        teacher_id=old.teacher_id,
        starts_at=starts_at,
        student=StudentInput(
            student_last_name=old.student_last_name,
            student_first_name=old.student_first_name,
            email=old.email,
            instrument=old.instrument,
            phone=old.phone,
        ),
        idempotency_key=key,
        actor=Actor.family(),
        now=now,
        email_verified=True,
        priority_answer=priority_answer,
    )


def replaceable_deadlines(teacher_id, starts_at, ends_at, replace_hours, now):
    """{rendez-vous: date limite} des rendez-vous « Non » à venir qui commencent dans [starts_at, ends_at) et qu'un
    élève prioritaire pourrait remplacer avec ce délai (None : aucun).

    Ne regarde que le délai donné, pas l'ouverture qui s'applique vraiment : pour l'ajout, la modification ou la
    suppression d'une ouverture, utilisez current_deadlines (ouvertures qui se chevauchent comprises).
    """
    if replace_hours is None:
        return {}
    candidates = Booking.objects.filter(
        teacher_id=teacher_id,
        starts_at__gte=starts_at,
        starts_at__lt=ends_at,
        priority_answer=priority.NO,
        status__in=Booking.UPCOMING_STATUSES,
        anonymized_at__isnull=True,
    )
    return {
        booking.pk: priority.replace_deadline(booking.starts_at, replace_hours)
        for booking in candidates
        if priority.is_replaceable(booking, replace_hours, now)
    }


def current_deadlines(teacher_id, ranges, now):
    """{rendez-vous: date limite} des rendez-vous « Non » à venir de ce professeur qui commencent dans une des plages
    `ranges` ([(début, fin), …]) et qu'un élève prioritaire peut remplacer MAINTENANT.

    La date limite est celle de l'ouverture prioritaire qui contient le rendez-vous (priority.opening_at : même règle
    que le calcul des créneaux et les écrans, ouvertures qui se chevauchent comprises). À calculer avant puis après
    l'ajout, la modification ou la suppression d'une ouverture, sous le verrou du professeur, pour
    notify_postponed_deadlines.
    """
    if not ranges:
        return {}
    query = Q()
    for start, end in ranges:
        query |= Q(starts_at__gte=start, starts_at__lt=end)
    candidates = list(
        Booking.objects.filter(
            query,
            teacher_id=teacher_id,
            priority_answer=priority.NO,
            status__in=Booking.UPCOMING_STATUSES,
            anonymized_at__isnull=True,
        )
    )
    if not candidates:
        return {}
    openings = priority.openings_between(
        {teacher_id}, min(b.starts_at for b in candidates), max(b.ends_at for b in candidates)
    )
    deadlines = {}
    for booking in candidates:
        opening = priority.opening_at(openings, teacher_id, booking.starts_at)
        hours = opening.replace_hours if opening is not None else None
        if priority.is_replaceable(booking, hours, now):
            deadlines[booking.pk] = priority.replace_deadline(booking.starts_at, hours)
    return deadlines


def _answer_change_unsent(booking):
    """Vrai si l'e-mail « réponse passée à « Non » » (warn_answer_no) de ce rendez-vous n'est pas encore parti.

    Un nouvel e-mail de date limite le remplace (mail.SUPERSEDES) : il doit alors le dire aussi, sinon la famille, qui
    avait répondu « Oui », lirait « La date limite a changé » sans savoir que sa réponse est devenue « Non ». Les clés
    de ces e-mails commencent par « answer: » (warn_answer_no, et notify_postponed_deadlines quand il le reprend).
    """
    kind = mail.FAMILY_PRIORITY_DEADLINE_KIND
    return OutboundEmail.objects.filter(
        booking=booking,
        kind=kind,
        status__in=mail.UNSENT_STATUSES,
        to_address__iexact=booking.email,
        dedupe_key__startswith=f"{kind}:{booking.pk}:answer:",
    ).exists()


def notify_postponed_deadlines(before, after):
    """Prévient les familles « Non » dont la date limite de remplacement est repoussée (ou vient d'apparaître).

    `before` et `after` : current_deadlines avant et après l'ajout, la modification ou la suppression d'une ouverture
    prioritaire. Une date limite avancée ou supprimée ne demande aucun e-mail (la famille le voit sur la page de son
    lien personnel) ; une réservation en attente de confirmation (adresse jamais vérifiée) n'en reçoit pas. Si
    l'e-mail « réponse passée à « Non » » n'est pas encore parti, celui-ci le remplace et le dit aussi
    (answer_changed). Renvoie le nombre d'e-mails.
    """
    postponed = [pk for pk, deadline in after.items() if pk not in before or deadline > before[pk]]
    queued = 0
    for booking in Booking.objects.select_related("teacher").filter(
        pk__in=postponed, status=Booking.Status.CONFIRMED
    ).order_by("pk"):
        deadline = after[booking.pk]
        answer_changed = _answer_change_unsent(booking)
        email = _family_email(
            mail.FAMILY_PRIORITY_DEADLINE_KIND,
            booking,
            f"{'answer:' if answer_changed else ''}deadline:{deadline.isoformat()}",
            answer_changed=answer_changed,
            new_deadline=priority.deadline_text(deadline),
            priority_someone=priority.someone(booking.priority_reason),
            priority_offered_to=priority.offered_to(booking.priority_reason),
        )
        queued += email is not None
    return queued


# ---------------------------------------------------------------------------
# Annulation en masse (EF-23)
# ---------------------------------------------------------------------------

BULK_BATCH_SIZE = 100


@dataclass
class BulkResult:
    cancelled: list  # identifiants des rendez-vous annulés par CETTE opération
    skipped: list  # identifiants demandés mais non annulés (déjà annulés, commencés, modifiés entre-temps…)


def _cancellable(queryset, now):
    """Rendez-vous qu'une annulation en masse peut annuler : à venir, confirmés ou en attente de confirmation
    (réservations parasites typiques), non anonymisés."""
    return queryset.filter(status__in=Booking.UPCOMING_STATUSES, starts_at__gt=now, anonymized_at__isnull=True)


def cancel_many(
    *,
    booking_ids,
    allowed_teacher_ids,
    actor,
    reason,
    notify_family,
    hide_reason=False,
    still_matching=None,
    operation_id=None,
    now=None,
    batch_size=BULK_BATCH_SIZE,
    on_batch=None,
):
    """Annule une liste de rendez-vous en une opération (réservations parasites, par exemple).

    - Par lots de `batch_size`, chacun dans sa transaction : les verrous ne sont jamais gardés longtemps
      (les familles peuvent continuer à réserver chez les autres professeurs, puis chez ceux-ci).
    - Ordre des verrous : PROFESSEURS (par identifiant croissant) puis RENDEZ-VOUS, comme move_booking et
      la fermeture : pas d'interblocage avec un déplacement ou une réservation simultanés.
    - Une fois les verrous pris, on ne retient que les rendez-vous encore annulables (confirmés, à venir, non
      anonymisés), encore chez un professeur de `allowed_teacher_ids` (périmètre de l'agent) et encore
      conformes aux critères de recherche (`still_matching`, un objet Q) : un rendez-vous déplacé ou modifié
      entre-temps hors des critères n'est pas annulé, il est compté dans `skipped`.
    - Idempotent : un rendez-vous déjà annulé est simplement ignoré.
    - `on_batch(ids)` est appelé après chaque lot validé (suivi de l'avancement par la vue).
    - Pour chaque rendez-vous : historique (avec le numéro de l'opération), liens personnels révoqués, e-mails
      encore en attente pour la famille annulés (confirmation, rappel…), e-mail d'annulation seulement si
      `notify_family` (sans citer le motif si `hide_reason`). Les professeurs ne reçoivent pas un e-mail par
      rendez-vous : la vue leur envoie un seul message récapitulatif (voir notify_teachers_of_bulk). Leurs annonces
      encore en file pour ces rendez-vous (« Nouveau rendez-vous », « déplacé ») sont retirées, une fois par lot :
      elles ne partent pas après le récapitulatif.
    """
    now = now or timeutils.now()
    allowed = set(allowed_teacher_ids)
    wanted = sorted({int(pk) for pk in booking_ids})
    cancelled = []
    changes = {"operation": operation_id} if operation_id else {}
    # Textes des e-mails aux familles (core/site_texts.py) : lus une seule fois pour toute l'opération.
    with site_texts.shared():
        for start in range(0, len(wanted), batch_size):
            chunk = wanted[start : start + batch_size]
            with transaction.atomic():
                teacher_ids = sorted(
                    set(Booking.objects.filter(pk__in=chunk).values_list("teacher_id", flat=True)) & allowed
                )
                list(Teacher.objects.select_for_update().filter(pk__in=teacher_ids).order_by("pk"))
                queryset = _cancellable(Booking.objects.filter(pk__in=chunk, teacher_id__in=teacher_ids), now)
                if still_matching is not None:
                    queryset = queryset.filter(still_matching)
                bookings = list(queryset.select_for_update(of=("self",)).select_related("teacher").order_by("pk"))
                if not bookings:
                    continue
                ids = [booking.pk for booking in bookings]
                # E-mails encore en attente pour ces familles (confirmation, rappel, nouveau lien…) : on ne les
                # envoie plus. Les adresses peuvent être fausses : l'application ne doit pas servir de relais.
                mail.cancel(
                    OutboundEmail.objects.filter(booking_id__in=ids, status=OutboundEmail.Status.PENDING).exclude(
                        kind__startswith="teacher_"
                    ),
                    "Annulation en masse du rendez-vous",
                )
                for booking in bookings:
                    _apply_cancel(
                        booking,
                        actor,
                        reason,
                        now,
                        notify_family=notify_family,
                        notify_teacher=False,
                        hide_reason=hide_reason,
                        changes=changes,
                        withdraw_teacher_notices=False,
                    )
                    if tokens.revoke_links(booking):
                        record_event(booking, actor, BookingEvent.Action.LINK_REVOKED, changes)
                # Annonces aux professeurs encore en file pour ces rendez-vous : le récapitulatif ne les remplace pas.
                mail.cancel_teacher_schedule_notices(ids)
            cancelled.extend(ids)
            if on_batch is not None:
                on_batch(ids)
    done = set(cancelled)
    return BulkResult(cancelled=cancelled, skipped=[pk for pk in wanted if pk not in done])


def notify_teachers_of_bulk(*, operation_id, booking_ids, reason, actor=None):
    """Un seul e-mail par professeur concerné (s'il le souhaite) au lieu d'un par rendez-vous annulé."""
    counts = {}
    # Réservation jamais confirmée par e-mail : jamais annoncée au professeur, elle n'entre pas dans le compte.
    announced = Booking.objects.filter(pk__in=booking_ids).exclude(confirm_by__isnull=False, confirmed_at__isnull=True)
    for teacher_id in announced.values_list("teacher_id", flat=True):
        counts[teacher_id] = counts.get(teacher_id, 0) + 1
    site = SiteSettings.load()
    for teacher in Teacher.objects.filter(pk__in=counts).order_by("pk"):
        if not teacher.notify_each_event or mail.is_author(actor, teacher):
            continue
        address = mail.teacher_address(teacher, site)
        if not address:
            continue
        context = {
            "site": site,
            "site_url": django_settings.RESCO_SITE_URL,
            "teacher": teacher,
            "count": counts[teacher.pk],
            "reason": reason,
        }
        mail.enqueue("teacher_bulk_cancelled", address, context, f"teacher:bulk:{operation_id}:{teacher.pk}")


# ---------------------------------------------------------------------------
# Effacement à la demande (EF-25) : annulation des rendez-vous à venir
# ---------------------------------------------------------------------------

ERASURE_TEACHER_KIND = "teacher_erasure_cancelled"


def cancel_before_erasure(booking, actor, now):
    """Annule un rendez-vous à venir DÉJÀ verrouillé, juste avant l'effacement de ses données (EF-25).

    Même annulation que celle d'un agent (statut, historique, rappels et demandes de confirmation retirés), sans
    e-mail rattaché au rendez-vous : l'effacement supprime ces e-mails. Le motif n'est pas conservé. La famille
    (récapitulatif facultatif) et le professeur (notify_teachers_of_erasure) sont prévenus par des e-mails sans nom
    d'élève, détachés du rendez-vous.
    """
    return _apply_cancel(
        booking, actor, "", now, notify_family=False, notify_teacher=False, changes={"motif": "[effacé]"}
    )


def notify_teachers_of_erasure(bookings):
    """Prévient chaque professeur concerné que des rendez-vous de son agenda sont annulés par un effacement.

    Audit bugs-fonctionnels#4 : l'effacement annulait sans rien dire au professeur, qui attendait l'élève. Un seul
    e-mail par professeur (s'il reçoit un e-mail à chaque événement), qui ne cite ni le nom de l'élève ni la référence
    et n'est rattaché à aucun rendez-vous (il survit à l'anonymisation). Une réservation jamais confirmée n'avait
    jamais été annoncée au professeur : elle n'est pas citée. Renvoie le nombre d'e-mails mis en file.
    """
    by_teacher = {}
    for booking in bookings:
        if booking.never_confirmed:
            continue
        local_start = timeutils.to_local(booking.starts_at)
        by_teacher.setdefault(booking.teacher_id, (booking.teacher, []))[1].append(
            {
                "day_label": timeutils.format_day(local_start.date()),
                "start_label": timeutils.format_time(booking.starts_at),
                "end_label": timeutils.format_time(booking.ends_at),
            }
        )
    site = SiteSettings.load()
    queued = 0
    for teacher, lines in by_teacher.values():
        if not teacher.notify_each_event:
            continue
        address = mail.teacher_address(teacher, site)
        if not address:
            continue
        context = {
            "site": site,
            "site_url": django_settings.RESCO_SITE_URL,
            "teacher": teacher,
            "lines": lines,
            "first": lines[0],
        }
        # Clé aléatoire : l'e-mail n'est rattaché à aucun rendez-vous (ils sont anonymisés dans la même transaction).
        key = f"{ERASURE_TEACHER_KIND}:{teacher.pk}:{secrets.token_hex(16)}"
        if mail.enqueue(ERASURE_TEACHER_KIND, address, context, key) is not None:
            queued += 1
    return queued


def warn_answer_no(booking, now):
    """Un agent vient de passer la réponse à « Non » : prévient la famille si le rendez-vous devient remplaçable.

    Sans cet e-mail, la famille perdrait sa place sans avoir été avertie : son e-mail de confirmation ne parlait pas de
    remplacement (la réponse n'était pas « Non »). Le même principe que notify_postponed_deadlines : e-mail
    `family_priority_deadline`, avec la date limite écrite, seulement pour un rendez-vous CONFIRMÉ et encore
    remplaçable. Une réservation en attente de confirmation (adresse jamais vérifiée) n'en reçoit pas : l'e-mail de
    confirmation, envoyé quand la famille confirme, le dit déjà (emails/_priority.txt), comme la page de son lien.
    Renvoie la date limite annoncée, ou None si aucun e-mail n'est parti.
    """
    if booking.status != Booking.Status.CONFIRMED or booking.priority_answer != priority.NO:
        return None
    deadline = priority.deadline_if_no(booking, now)
    if deadline is None:
        return None
    email = _family_email(
        mail.FAMILY_PRIORITY_DEADLINE_KIND,
        booking,
        f"answer:v{booking.version}",
        answer_changed=True,
        new_deadline=priority.deadline_text(deadline),
        priority_someone=priority.someone(booking.priority_reason),
        priority_offered_to=priority.offered_to(booking.priority_reason),
    )
    return deadline if email is not None else None


def update_booking(*, booking_id, expected_version, actor, changes, allow_contacts, keep_deadline=False):
    """Modifie les informations de l'élève (et les coordonnées si l'agent y est habilité).

    `keep_deadline` (correction d'adresse par la famille) : une réservation en attente garde son échéance de
    confirmation (confirmation.deadline_after_correction) au lieu de recevoir le délai entier.
    Réponse d'un créneau prioritaire passée à « Non » sur un rendez-vous encore remplaçable : la famille en est
    prévenue par e-mail (warn_answer_no) ; `booking.answer_warning` donne alors la date limite annoncée (None sinon).
    """
    with transaction.atomic():
        booking = _lock(booking_id)
        _check_version(booking, expected_version)
        if booking.status == Booking.Status.CANCELLED or booking.anonymized_at:
            raise InvalidStatus()
        diff = {}
        for field, value in changes.items():
            if field not in EDITABLE_FIELDS:
                raise BookingError("Champ non modifiable.")
            if field in CONTACT_FIELDS and not allow_contacts:
                raise BookingError("Vous n'avez pas le droit de modifier les coordonnées.")
            value = (value or "").strip()
            if field == "priority_answer" and value not in ("", *priority.ANSWERS):
                raise BookingError("Réponse non valable.")
            claim = booking.status == Booking.Status.CLAIM
            if field == "priority_answer" and claim and value != booking.priority_answer:
                # Une demande prioritaire n'existe que par sa réponse « Oui » : changée, elle prendrait la place d'un
                # rendez-vous « Non » à sa confirmation sans y avoir droit.
                raise BookingError(
                    "La réponse d'une demande prioritaire à confirmer ne se modifie pas. Annulez la demande et "
                    "saisissez le rendez-vous si besoin."
                )
            if field == "email":
                # Même forme que l'adresse saisie à la réservation (minuscules, Unicode normalisé, domaine accentué en
                # ASCII) : sinon la recherche d'effacement par adresse ne la retrouve pas (audit rgpd-donnees#7).
                value = blocklist.normalize_email(value)
            old = getattr(booking, field)
            if value != old:
                diff[field] = [old, value]
                setattr(booking, field, value)
        booking.answer_warning = None
        if not diff:
            return booking, {}
        booking.version += 1
        booking.save()
        record_event(booking, actor, BookingEvent.Action.UPDATED, diff)
        if "priority_answer" in diff and "email" not in diff:
            # Adresse changée en même temps : la nouvelle confirmation, envoyée plus bas, le dit déjà
            # (emails/_priority.txt).
            booking.answer_warning = warn_answer_no(booking, timeutils.now())
        if "email" in diff:
            # Aucun message pas encore parti (en attente, ou en échec qu'un administrateur pourrait renvoyer) ne doit
            # plus partir vers l'ANCIENNE adresse : faute de frappe, adresse d'un tiers (audit bugs-fonctionnels#5).
            mail.cancel_unsent(
                OutboundEmail.objects.filter(
                    booking=booking, kind__startswith="family_", to_address__iexact=diff["email"][0]
                ),
                mail.ADDRESS_CHANGED_REASON,
            )
        if "email" in diff and booking.status in (*Booking.UPCOMING_STATUSES, Booking.Status.CLAIM):
            # Un rappel déjà en attente partirait à l'ANCIENNE adresse avec un lien désormais révoqué.
            _cancel_pending_reminders(booking)
            if booking.status in Booking.AWAITING_STATUSES:
                # Idem pour une demande de confirmation pas encore partie ; la nouvelle adresse a droit au délai entier.
                confirmation.cancel_queued_requests(booking)
                site_settings = SiteSettings.load()
                if keep_deadline:
                    booking.confirm_by = confirmation.deadline_after_correction(booking, timeutils.now(), site_settings)
                else:
                    booking.confirm_by = confirmation.deadline_for(timeutils.now(), booking.starts_at, site_settings)
                booking.save(update_fields=["confirm_by", "updated_at"])
            # Nouvelle adresse : on lui envoie la confirmation (ou la demande de confirmation) et un nouveau lien.
            tokens.issue_link(booking)
            _family_email_or_confirmation_request("family_confirmation", booking, f"v{booking.version}")
        return booking, diff


# Corrections d'adresse permises à la famille pour une même réservation (page « merci »).
MAX_FAMILY_EMAIL_CORRECTIONS = 2


def family_email_verified(booking):
    """Vrai si l'adresse de cette réservation est déjà prouvée : la famille ne peut plus la corriger seule.

    - confirmée par la famille depuis le lien reçu (confirmed_at) ;
    - soumise à la confirmation puis confirmée par un agent (statut confirmé, échéance renseignée) ;
    - refaite depuis le lien d'une réservation expirée (rebook_after_expiry : le lien ouvert prouvait l'adresse).
    Une réservation qui n'a jamais demandé de confirmation reste corrigeable pendant que la page « merci » est
    consultable (30 minutes, 10 dans la version intégrée).
    """
    return (
        booking.confirmed_at is not None
        or (booking.confirm_by is not None and booking.status == Booking.Status.CONFIRMED)
        or (booking.idempotency_key or "").startswith((REBOOK_KEY_PREFIX, ELSEWHERE_KEY_PREFIX))
    )



def correct_family_email(*, booking_id, expected_version, new_email, now=None):
    """La famille corrige l'adresse e-mail mal tapée, depuis la page « merci » (audit ux-familles#2).

    Renvoie (booking, changed). La page « merci » n'est consultable que par le navigateur qui vient de réserver
    (session ou jeton signé et court), pendant quelques minutes : c'est la même personne qui a saisi l'adresse.
    - Mêmes refus qu'une réservation : liste de blocage, plafond de rendez-vous à venir par adresse (s'il est réglé).
    - Au plus MAX_FAMILY_EMAIL_CORRECTIONS corrections par réservation (compte durable, dans l'historique).
    - Jamais une adresse déjà prouvée (family_email_verified, EmailAlreadyVerified) : une fois la réservation
      confirmée depuis le lien reçu, seul le conservatoire peut changer l'adresse.
    - Jamais une réservation en attente dont l'échéance de confirmation est passée, même si le minuteur ne l'a pas
      encore annulée (ConfirmationOverdue) : la correction ne prolonge pas un créneau que la famille n'a pas confirmé.
    - Les e-mails pas encore partis vers l'ancienne adresse sont retirés ; l'ancien lien personnel est révoqué ; la
      nouvelle adresse reçoit la confirmation (ou la demande de confirmation) avec un nouveau lien (update_booking).
      Une réservation en attente garde son échéance (au plus un délai court de plus, deadline_after_correction).
    - L'ancienne adresse reçoit un court avis, sans nom ni horaire : si quelqu'un d'autre a changé l'adresse depuis
      un ordinateur partagé, la famille le saura et pourra appeler le conservatoire.
    """
    now = now or timeutils.now()
    actor = Actor.family()
    new_email = blocklist.normalize_email(new_email)
    _check_blocklist(new_email, actor)
    with transaction.atomic():
        booking = _lock(booking_id)
        _check_version(booking, expected_version)
        if (
            booking.status not in (*Booking.UPCOMING_STATUSES, Booking.Status.CLAIM)
            or booking.anonymized_at
            or booking.source != Booking.Source.PUBLIC
            or booking.starts_at <= now
        ):
            raise InvalidStatus()
        if family_email_verified(booking):
            raise EmailAlreadyVerified()
        if booking.status in Booking.AWAITING_STATUSES and confirmation.is_overdue(booking, now):
            # Vérifié sous le verrou : l'échéance a pu passer pendant que la famille tapait la nouvelle adresse.
            raise ConfirmationOverdue()
        old_email = booking.email
        if new_email == old_email:
            return booking, False
        done = BookingEvent.objects.filter(
            booking=booking, action=BookingEvent.Action.UPDATED, actor_type=BookingEvent.ActorType.FAMILY
        ).count()
        if done >= MAX_FAMILY_EMAIL_CORRECTIONS:
            raise CorrectionRefused()
        settings = SiteSettings.load()
        if settings.max_active_bookings_per_email:
            _lock_address(new_email)
            if upcoming_for_address(new_email, now, exclude_pk=booking.pk) >= settings.max_active_bookings_per_email:
                raise LimitReached()
        mail.cancel(
            OutboundEmail.objects.filter(
                booking=booking, status=OutboundEmail.Status.PENDING, to_address=old_email
            ).exclude(kind__startswith="teacher_"),
            "Adresse corrigée par la famille",
        )
        booking, _ = update_booking(
            booking_id=booking.pk,
            expected_version=booking.version,
            actor=actor,
            changes={"email": new_email},
            allow_contacts=True,
            keep_deadline=True,
        )
        mail.enqueue(
            "family_email_changed",
            old_email,
            mail.booking_context(booking, masked_email=_mask_email(new_email)),
            f"family_email_changed:{booking.pk}:v{booking.version}",
            booking=booking,
        )
        return booking, True


def _mask_email(address):
    """« lea.martin@exemple.fr » → « l***@exemple.fr » : l'ancienne adresse reconnaît le domaine, pas la personne."""
    local, _, domain = address.rpartition("@")
    return f"{local[:1]}***@{domain}"


def set_attendance(*, booking_id, expected_version, actor, status, now=None):
    now = now or timeutils.now()
    allowed = {Booking.Status.ATTENDED, Booking.Status.ABSENT, Booking.Status.CONFIRMED}
    if status not in allowed:
        raise BookingError("Statut de présence invalide.")
    with transaction.atomic():
        booking = _lock(booking_id)
        _check_version(booking, expected_version)
        # Une réservation en attente n'a jamais été confirmée : « À renseigner » la confirmerait en douce.
        if booking.status in (Booking.Status.CANCELLED, *Booking.AWAITING_STATUSES):
            raise InvalidStatus()
        if booking.starts_at > now:
            raise InvalidStatus("La présence se renseigne une fois le rendez-vous commencé.")
        if booking.status == status:
            return booking
        before = booking.status
        booking.status = status
        booking.version += 1
        booking.save()
        record_event(booking, actor, BookingEvent.Action.ATTENDANCE, {"avant": before, "après": status})
        return booking


def set_agenda_look(*, booking_id, category_id, color):
    """Catégorie et couleur propre d'un rendez-vous dans l'agenda des agents (core/services/categories.py).

    Ce n'est qu'une présentation de l'agenda : ni la famille ni le professeur ne sont prévenus, l'historique du
    rendez-vous n'est pas touché et son numéro de version ne change pas (un collègue qui modifie l'élève au même
    moment n'est pas gêné). Seuls ces deux champs sont écrits, sous le verrou du rendez-vous. La catégorie doit être
    commune ou propre à l'agenda du professeur du rendez-vous (categories.CategoryError sinon). Renvoie
    (rendez-vous, champs modifiés).
    """
    from core.services import categories  # import tardif : categories importe déjà les modèles de ce module

    with transaction.atomic():
        booking = _lock(booking_id)
        category = categories.category_for(category_id, booking.teacher_id)
        color = categories.clean_color(color)
        fields = []
        if booking.category_id != (category.pk if category else None):
            booking.category = category
            fields.append("category")
        if booking.color != color:
            booking.color = color
            fields.append("color")
        if fields:
            booking.save(update_fields=fields)
        return booking, fields


def revoke_link(*, booking_id, actor, send_new=False):
    with transaction.atomic():
        booking = _lock(booking_id)
        tokens.revoke_links(booking)
        record_event(booking, actor, BookingEvent.Action.LINK_REVOKED)
        if send_new:
            tokens.issue_link(booking)
            record_event(booking, actor, BookingEvent.Action.LINK_SENT)
            nonce = BookingEvent.objects.filter(booking=booking).count()
            if booking.status in Booking.AWAITING_STATUSES:
                # L'ancienne demande de confirmation contient le lien révoqué : on ne l'envoie plus.
                confirmation.cancel_queued_requests(booking)
            _family_email_or_confirmation_request("family_new_link", booking, f"link{nonce}")
        return booking


# ---------------------------------------------------------------------------
# Fermetures (absence d'un professeur, EF-15)
# ---------------------------------------------------------------------------


def bookings_in_period(teacher_id, starts_at, ends_at):
    return list(
        Booking.objects.select_related("teacher")
        .filter(
            teacher_id=teacher_id,
            # Les réservations en attente de confirmation occupent aussi le créneau : une fermeture les annule.
            status__in=Booking.UPCOMING_STATUSES,
            starts_at__lt=ends_at,
            ends_at__gt=starts_at,
        )
        .order_by("starts_at")
    )


def create_closure(*, teacher_id, starts_at, ends_at, reason, actor, cancel_bookings, now=None, school_closure=None):
    """Crée une fermeture. Si demandé, annule les rendez-vous concernés et prévient les familles.

    `school_closure` : identifiant commun des fermetures de l'établissement (core/services/school_closure.py)."""
    now = now or timeutils.now()
    with transaction.atomic():
        closure = AvailabilityException.objects.create(
            teacher_id=teacher_id,
            kind=AvailabilityException.Kind.CLOSED,
            starts_at=starts_at,
            ends_at=ends_at,
            reason=(reason or "").strip()[:200],
            created_by=actor.user,
            school_closure=school_closure,
        )
        cancelled = []
        if cancel_bookings:
            cancelled = cancel_in_period(
                teacher_id, starts_at, ends_at, reason=reason or "Absence du professeur", actor=actor, now=now
            )
        return closure, cancelled


def cancel_in_period(teacher_id, starts_at, ends_at, *, reason, actor, now):
    """Annule les rendez-vous à venir du professeur pendant la période et prévient les familles (fermeture)."""
    cancelled = []
    for booking in bookings_in_period(teacher_id, starts_at, ends_at):
        if booking.starts_at <= now:
            continue
        try:
            cancelled.append(
                cancel_booking(
                    booking_id=booking.pk,
                    expected_version=None,
                    actor=actor,
                    reason=reason,
                    now=now,
                )
            )
        except InvalidStatus:
            # Annulé entre la lecture et le verrou (par exemple une réservation non confirmée que le
            # minuteur vient d'annuler) : rien à faire. Tout autre refus fait échouer la fermeture, comme avant.
            if Booking.objects.filter(pk=booking.pk, status=Booking.Status.CANCELLED).exists():
                continue
            raise
    return cancelled
