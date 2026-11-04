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

from core import timeutils
from core.models import (
    AvailabilityException,
    Booking,
    BookingEvent,
    OutboundEmail,
    SiteSettings,
    Teacher,
)
from core.services import availability, blocklist, confirmation, mail, tokens

EDITABLE_FIELDS = ("student_last_name", "student_first_name", "instrument", "class_name", "email", "phone")
CONTACT_FIELDS = ("email", "phone")


class BookingError(Exception):
    code = "invalid"
    message = "Opération impossible."

    def __init__(self, message=None):
        super().__init__(message or self.message)
        self.message = message or self.message


class SlotUnavailable(BookingError):
    code = "slot_unavailable"
    message = "Ce créneau n'est plus disponible. Choisissez-en un autre."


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
    class_name: str = ""
    phone: str = ""


@dataclass
class Actor:
    """Auteur d'une action, pour l'historique."""

    type: str
    user: object = None
    label: str = ""

    @classmethod
    def family(cls):
        return cls(BookingEvent.ActorType.FAMILY, None, "Famille (lien personnel)")

    @classmethod
    def system(cls, label="Système"):
        return cls(BookingEvent.ActorType.SYSTEM, None, label)

    @classmethod
    def staff(cls, user):
        return cls(BookingEvent.ActorType.STAFF, user, user.full_name or user.email)


def record_event(booking, actor, action, changes=None):
    return BookingEvent.objects.create(
        booking=booking,
        actor_type=actor.type,
        actor=actor.user,
        actor_label=actor.label[:150],
        action=action,
        changes=changes or {},
    )


def _constraint_name(error):
    cause = error.__cause__
    diag = getattr(cause, "diag", None)
    return getattr(diag, "constraint_name", "") or ""


def _family_email(kind, booking, key_suffix, **extra):
    """Met en file un e-mail à la famille et retire ceux, plus anciens et pas encore partis, qu'il rend faux.

    Le lien personnel n'est jamais recréé si un agent a révoqué tous les liens (tokens.email_token) : l'e-mail est
    alors envoyé sans lien et renvoie vers le conservatoire.
    """
    token = tokens.email_token(booking)
    link = tokens.link_url(token) if token else ""
    context = mail.booking_context(booking, link=link, **extra)
    email = mail.enqueue(kind, booking.email, context, f"{kind}:{booking.pk}:{key_suffix}", booking=booking)
    mail.supersede(email)
    return email


def _cancel_pending_reminders(booking):
    mail.cancel(
        OutboundEmail.objects.filter(booking=booking, kind="family_reminder", status=OutboundEmail.Status.PENDING)
    )


def _lock(booking_id):
    # of=("self",) : on ne verrouille que la ligne du rendez-vous, pas celle du professeur.
    # Sans cela, une annulation (rendez-vous puis professeur) et une fermeture (professeur puis
    # rendez-vous) pourraient s'attendre mutuellement (interblocage).
    try:
        return Booking.objects.select_for_update(of=("self",)).select_related("teacher").get(pk=booking_id)
    except Booking.DoesNotExist as exc:
        raise BookingError("Rendez-vous introuvable.") from exc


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
    if booking.status == Booking.Status.PENDING:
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

    Les réservations en attente de confirmation comptent aussi : elles bloquent un créneau.
    """
    canonical = blocklist.canonical_address(email)
    if canonical:
        local, _, domain = canonical.rpartition("@")
        same = Q(email=canonical) | Q(email__startswith=f"{local}+", email__endswith=f"@{domain}")
    else:
        same = Q(email=email)
    queryset = Booking.objects.filter(same, status__in=Booking.UPCOMING_STATUSES, starts_at__gt=now)
    if exclude_pk is not None:
        queryset = queryset.exclude(pk=exclude_pk)
    return queryset.count()


def _snapshot(booking):
    return {
        "teacher": booking.teacher.display_name,
        "starts_at": booking.starts_at.isoformat(),
        "ends_at": booking.ends_at.isoformat(),
        "student_last_name": booking.student_last_name,
        "student_first_name": booking.student_first_name,
        "instrument": booking.instrument,
        "class_name": booking.class_name,
        "email": booking.email,
        "phone": booking.phone,
    }


# ---------------------------------------------------------------------------
# Création
# ---------------------------------------------------------------------------


def create_booking(
    *, teacher_id, starts_at, student, idempotency_key=None, actor=None, now=None, email_verified=False
):
    """Réserve un créneau. Renvoie (booking, created).

    Si idempotency_key a déjà servi, renvoie la réservation existante sans en
    créer une autre (double clic, renvoi du formulaire).
    `email_verified` : l'adresse vient d'être prouvée (la famille a ouvert le lien reçu à cette adresse, voir
    rebook_after_expiry) ; la confirmation par e-mail n'est alors pas redemandée.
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
            slot = availability.find_slot(teacher, starts_at, now=now, settings=settings)
            if slot is None:
                raise SlotUnavailable()
            email = blocklist.normalize_email(student.email)
            if settings.max_active_bookings_per_email:
                _lock_address(email)
                if upcoming_for_address(email, now) >= settings.max_active_bookings_per_email:
                    raise LimitReached()
            # Confirmation par e-mail (si l'administrateur l'exige) : réservations en ligne seulement, jamais
            # celles saisies par un agent. Le créneau est bloqué tout de suite, comme une réservation confirmée.
            needs_confirmation = confirmation.required_for(actor, settings) and not email_verified
            booking = Booking.objects.create(
                teacher=teacher,
                starts_at=slot.starts_at,
                ends_at=slot.ends_at,
                student_last_name=student.student_last_name.strip(),
                student_first_name=student.student_first_name.strip(),
                email=email,
                instrument=student.instrument.strip(),
                class_name=student.class_name.strip(),
                phone=student.phone.strip(),
                idempotency_key=idempotency_key or None,
                source=Booking.Source.PUBLIC if actor.type == BookingEvent.ActorType.FAMILY else Booking.Source.STAFF,
                status=Booking.Status.PENDING if needs_confirmation else Booking.Status.CONFIRMED,
                confirm_by=confirmation.deadline_for(now, slot.starts_at, settings) if needs_confirmation else None,
            )
            tokens.issue_link(booking)
            record_event(booking, actor, BookingEvent.Action.CREATED, _snapshot(booking))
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


def move_booking(*, booking_id, new_starts_at, expected_version, actor, new_teacher_id=None, now=None):
    """Déplace un rendez-vous vers un créneau libre, en conservant sa durée."""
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
                duration=booking.duration,
                now=now,
                exclude_booking_id=booking.pk,
                enforce_horizon=by_family,
            )
            if slot is None:
                raise SlotUnavailable()
            before = {
                "teacher": booking.teacher.display_name,
                "starts_at": booking.starts_at.isoformat(),
                "ends_at": booking.ends_at.isoformat(),
            }
            # Ancien horaire, rappelé dans l'e-mail à la famille : elle sait quel horaire oublier.
            previous = mail.previous_labels(booking.starts_at, booking.ends_at, booking.teacher.display_name)
            old_teacher = booking.teacher
            booking.teacher = target
            booking.starts_at = slot.starts_at
            booking.ends_at = slot.ends_at
            if pending:
                # L'échéance de confirmation ne dépasse jamais le début du rendez-vous.
                booking.confirm_by = min(booking.confirm_by, slot.starts_at)
            booking.version += 1
            booking.save()
            record_event(
                booking,
                actor,
                BookingEvent.Action.MOVED,
                {
                    "avant": before,
                    "après": {
                        "teacher": target.display_name,
                        "starts_at": slot.starts_at.isoformat(),
                        "ends_at": slot.ends_at.isoformat(),
                    },
                },
            )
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
            family_previous = mail.moved_context(booking, mail.family_known_schedule(booking), previous)
            _family_email("family_moved", booking, f"v{booking.version}", **family_previous)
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
):
    """Annule un rendez-vous DÉJÀ verrouillé et vérifié (statut, version) : historique, rappels, e-mails.

    `withdraw_teacher_notices` : retirer ici les annonces au professeur encore en file ; l'annulation en masse le fait
    une seule fois pour tout le lot (une requête au lieu d'une par rendez-vous).
    """
    if booking.status == Booking.Status.PENDING:
        # Réservation jamais confirmée : l'adresse n'est pas vérifiée et le professeur n'a jamais été prévenu.
        # Personne n'est donc averti, et la demande de confirmation qui n'est pas encore partie est retirée.
        notify_family = notify_teacher = False
        confirmation.cancel_queued_requests(booking)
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
        mail.notify_teacher(booking, "cancelled", actor=actor.user)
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
        if booking.status not in Booking.UPCOMING_STATUSES:
            raise InvalidStatus()
        if booking.status == Booking.Status.PENDING:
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
            class_name=old.class_name,
            phone=old.phone,
        ),
        idempotency_key=key,
        actor=Actor.family(),
        now=now,
        email_verified=True,
    )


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


def update_booking(*, booking_id, expected_version, actor, changes, allow_contacts, keep_deadline=False):
    """Modifie les informations de l'élève (et les coordonnées si l'agent y est habilité).

    `keep_deadline` (correction d'adresse par la famille) : une réservation en attente garde son échéance de
    confirmation (confirmation.deadline_after_correction) au lieu de recevoir le délai entier.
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
                raise BookingError("Vous n'êtes pas habilité à modifier les coordonnées.")
            value = (value or "").strip()
            if field == "email":
                # Même forme que l'adresse saisie à la réservation (minuscules, Unicode normalisé, domaine accentué en
                # ASCII) : sinon la recherche d'effacement par adresse ne la retrouve pas (audit rgpd-donnees#7).
                value = blocklist.normalize_email(value)
            old = getattr(booking, field)
            if value != old:
                diff[field] = [old, value]
                setattr(booking, field, value)
        if not diff:
            return booking, {}
        booking.version += 1
        booking.save()
        record_event(booking, actor, BookingEvent.Action.UPDATED, diff)
        if "email" in diff:
            # Aucun message pas encore parti (en attente, ou en échec qu'un administrateur pourrait renvoyer) ne doit
            # plus partir vers l'ANCIENNE adresse : faute de frappe, adresse d'un tiers (audit bugs-fonctionnels#5).
            mail.cancel_unsent(
                OutboundEmail.objects.filter(
                    booking=booking, kind__startswith="family_", to_address__iexact=diff["email"][0]
                ),
                mail.ADDRESS_CHANGED_REASON,
            )
        if "email" in diff and booking.status in Booking.UPCOMING_STATUSES:
            # Un rappel déjà en attente partirait à l'ANCIENNE adresse avec un lien désormais révoqué.
            _cancel_pending_reminders(booking)
            if booking.status == Booking.Status.PENDING:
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
        or (booking.idempotency_key or "").startswith(REBOOK_KEY_PREFIX)
    )



def correct_family_email(*, booking_id, expected_version, new_email, now=None):
    """La famille corrige l'adresse e-mail mal tapée, depuis la page « merci » (audit ux-familles#2).

    Renvoie (booking, changed). La page « merci » n'est consultable que par le navigateur qui vient de réserver
    (session ou jeton signé et court), pendant quelques minutes : c'est la même personne qui a saisi l'adresse.
    - Mêmes refus qu'une réservation : liste de blocage, plafond de rendez-vous à venir par adresse (s'il est réglé).
    - Au plus MAX_FAMILY_EMAIL_CORRECTIONS corrections par réservation (compte durable, dans l'historique).
    - Jamais une adresse déjà prouvée (family_email_verified, EmailAlreadyVerified) : une fois la réservation
      confirmée depuis le lien reçu, seul le conservatoire peut changer l'adresse.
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
            booking.status not in Booking.UPCOMING_STATUSES
            or booking.anonymized_at
            or booking.source != Booking.Source.PUBLIC
            or booking.starts_at <= now
        ):
            raise InvalidStatus()
        if family_email_verified(booking):
            raise EmailAlreadyVerified()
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
        if booking.status in (Booking.Status.CANCELLED, Booking.Status.PENDING):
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


def revoke_link(*, booking_id, actor, send_new=False):
    with transaction.atomic():
        booking = _lock(booking_id)
        tokens.revoke_links(booking)
        record_event(booking, actor, BookingEvent.Action.LINK_REVOKED)
        if send_new:
            tokens.issue_link(booking)
            record_event(booking, actor, BookingEvent.Action.LINK_SENT)
            nonce = BookingEvent.objects.filter(booking=booking).count()
            if booking.status == Booking.Status.PENDING:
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


def create_closure(*, teacher_id, starts_at, ends_at, reason, actor, cancel_bookings, now=None):
    """Crée une fermeture. Si demandé, annule les rendez-vous concernés et prévient les familles."""
    now = now or timeutils.now()
    with transaction.atomic():
        closure = AvailabilityException.objects.create(
            teacher_id=teacher_id,
            kind=AvailabilityException.Kind.CLOSED,
            starts_at=starts_at,
            ends_at=ends_at,
            reason=(reason or "").strip()[:200],
            created_by=actor.user,
        )
        cancelled = []
        if cancel_bookings:
            for booking in bookings_in_period(teacher_id, starts_at, ends_at):
                if booking.starts_at <= now:
                    continue
                try:
                    cancelled.append(
                        cancel_booking(
                            booking_id=booking.pk,
                            expected_version=None,
                            actor=actor,
                            reason=reason or "Absence du professeur",
                            now=now,
                        )
                    )
                except InvalidStatus:
                    # Annulé entre la lecture et le verrou (par exemple une réservation non confirmée que le
                    # minuteur vient d'annuler) : rien à faire. Tout autre refus fait échouer la fermeture, comme avant.
                    if Booking.objects.filter(pk=booking.pk, status=Booking.Status.CANCELLED).exists():
                        continue
                    raise
        return closure, cancelled
