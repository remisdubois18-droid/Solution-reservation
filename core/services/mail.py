"""Mise en file des e-mails.

Un e-mail est enregistré dans la table OutboundEmail, dans la même transaction
que l'action qui le provoque : si l'action est annulée, l'e-mail aussi ; si le
serveur SMTP est en panne, la réservation reste enregistrée et l'e-mail part
plus tard (commande `run_scheduled`). La clé dedupe_key empêche tout doublon.

Ordre et péremption (audit bugs-fonctionnels#1)
------------------------------------------------
Pendant une panne de messagerie, chaque message est réessayé de plus en plus tard : un message récent pouvait partir
avant un plus ancien. Deux règles empêchent qu'une famille (ou un professeur) reçoive en dernier un message devenu
faux (« confirmé » après « annulé », ancien horaire après le nouveau) :
- à la mise en file d'un message qui décrit l'état d'un rendez-vous, les messages plus anciens du même rendez-vous
  qu'il rend faux et qui ne sont pas encore partis sont annulés (`supersede`, `SUPERSEDES`) ;
- à l'envoi, notifications.services.skip_reason revérifie (rendez-vous annulé, effacé ou commencé, message plus
  récent, adresse corrigée ; pour un professeur, rendez-vous parti chez un collègue) : cela couvre aussi « Renvoyer »
  et « Tout renvoyer » de l'administration. Côté professeur, cette revérification vaut pour les messages qui annoncent
  le rendez-vous ou son horaire (`TEACHER_SCHEDULE_EVENTS`) ; une annulation et un retrait de l'agenda restent vrais.
  Tout message à un professeur (`TEACHER_KINDS`) est aussi revérifié à l'envoi : rien ne part vers une adresse hors
  des domaines autorisés, après son départ, ni vers une adresse qu'il a changée depuis (`teacher_recipient`).
  À l'annulation d'un rendez-vous, ces annonces pas encore parties sont retirées tout de suite, même quand le
  professeur n'est pas prévenu de l'annulation par un e-mail rattaché au rendez-vous (il en est l'auteur ; annulation
  en masse : un seul récapitulatif, détaché du rendez-vous) : `cancel_teacher_schedule_notices`.

Texte effacé (audit rgpd-donnees#2)
-----------------------------------
Le texte d'un message contient des données personnelles et parfois un lien secret : il est effacé dès que le message
part (notifications.services) ou est annulé (`cancel`, ici), quelle que soit la raison de l'annulation.
"""

import datetime as dt
import re

from django.conf import settings
from django.db.models import Max
from django.template import engines

from core import site_texts, timeutils
from core.models import BookingEvent, OutboundEmail, SiteSettings, StaffUser
from core.services import priority

# Texte qui remplace celui d'un message parti (notifications.services.SENT_BODY garde son ancien nom).
ERASED_BODY = "[Contenu effacé après envoi : protection des données personnelles]\n"
# Texte qui remplace celui d'un message annulé, jamais parti.
CANCELLED_BODY = "[Contenu effacé : message annulé, jamais envoyé (protection des données personnelles)]\n"
# Un message dont le texte a été effacé ne doit jamais partir (il n'enverrait que ce texte de remplacement).
ERASED_BODIES = (ERASED_BODY, CANCELLED_BODY)

UNSENT_STATUSES = (OutboundEmail.Status.PENDING, OutboundEmail.Status.FAILED)

# Messages à la famille qui décrivent l'état d'un rendez-vous (horaire, professeur, lien personnel).
# « family_link_resent » : lien renvoyé à la demande de la famille (core/services/link_resend.py, audit UTI-05).
FAMILY_STATE_KINDS = ("family_confirmation", "family_moved", "family_new_link", "family_link_resent")
# Messages à la famille qui lui donnent l'horaire du rendez-vous : une fois partis, elle connaît cet horaire.
FAMILY_SCHEDULE_KINDS = FAMILY_STATE_KINDS + ("family_reminder", "family_confirm_request")
FAMILY_CANCELLED_KIND = "family_cancelled"
# Annulation parce qu'un élève prioritaire a pris la place (core.services.booking._replace_locked) : une annulation,
# avec un lien pour choisir un autre créneau. Elle se traite partout comme FAMILY_CANCELLED_KIND.
FAMILY_REPLACED_KIND = "family_replaced"
FAMILY_CANCELLATION_KINDS = (FAMILY_CANCELLED_KIND, FAMILY_REPLACED_KIND)
# Date limite de remplacement repoussée par un agent (ouverture prioritaire modifiée), ou réponse passée à « Non » par
# un agent sur un rendez-vous encore remplaçable (core.services.booking.warn_answer_no).
FAMILY_PRIORITY_DEADLINE_KIND = "family_priority_deadline"
TEACHER_EVENT_KIND = "teacher_event"
# Alerte de sécurité aux administrateurs (core/security_alerts.py) : l'administration ne peut pas l'annuler (un compte
# d'administrateur détourné ne doit pas faire taire l'alerte qui le concerne).
SECURITY_ALERT_KIND = "staff_security_alert"
# Messages que l'administration ne peut pas annuler : l'alerte de sécurité, et les deux avis d'un changement d'adresse
# d'agent (accounts/services.py, constat DRO-02) ; celui qui change l'adresse d'un collègue pourrait sinon les annuler
# avant leur départ, et personne ne serait prévenu.
UNCANCELLABLE_KINDS = (SECURITY_ALERT_KIND, "staff_email_changed", "staff_admin_email_change_alert")
# Notifications au professeur qui annoncent un rendez-vous de son agenda ou son horaire : fausses dès que le rendez-vous
# est annulé, effacé, parti chez un collègue ou commencé. « cancelled » et « moved_out » restent vraies.
TEACHER_SCHEDULE_EVENTS = ("created", "moved", "moved_in")
# Notifications qui annoncent au professeur un rendez-vous qu'il ne connaissait pas encore.
TEACHER_ANNOUNCEMENT_EVENTS = ("created", "moved_in")
# Tous les événements d'une notification au professeur.
TEACHER_EVENTS = ("created", "moved", "moved_in", "moved_out", "cancelled")
# Clé d'une notification au professeur : « teacher:<événement>:<rendez-vous>:<professeur>:v<n> » (sans professeur
# avant la correction du déplacement vers un collègue).
_TEACHER_KEY = re.compile(r"teacher:(?P<event>[a-z_]+):(?P<booking>\d+):(?:(?P<teacher>\d+):)?v\d+")
# Tous les messages adressés à un professeur, et la forme de leur clé, qui donne l'identifiant du professeur
# (notifications.services.digest_key, core.services.booking.notify_teachers_of_bulk et notify_teachers_of_erasure).
TEACHER_RECIPIENT_KEYS = {
    "teacher_digest": re.compile(r"digest:(?P<teacher>\d+):.+"),
    "teacher_bulk_cancelled": re.compile(r"teacher:bulk:.+:(?P<teacher>\d+)"),
    "teacher_erasure_cancelled": re.compile(r"teacher_erasure_cancelled:(?P<teacher>\d+):.+"),
}
TEACHER_KINDS = (TEACHER_EVENT_KIND, *TEACHER_RECIPIENT_KEYS)

# Pour chaque type de message : les types de messages plus anciens, sur le même rendez-vous, qu'il rend faux.
# Une annulation n'est jamais remplacée (un rendez-vous annulé ne redevient pas actif).
SUPERSEDES = {
    "family_confirmation": FAMILY_STATE_KINDS,
    "family_moved": FAMILY_STATE_KINDS,
    "family_new_link": FAMILY_STATE_KINDS,
    FAMILY_CANCELLED_KIND: FAMILY_STATE_KINDS + ("family_reminder", "family_confirm_request"),
    FAMILY_REPLACED_KIND: FAMILY_STATE_KINDS
    + ("family_reminder", "family_confirm_request", FAMILY_PRIORITY_DEADLINE_KIND),
    "family_confirm_request": ("family_confirm_request",),
    # Deux demandes de renvoi du lien : seule la plus récente part si la précédente attend encore.
    "family_link_resent": ("family_link_resent",),
    FAMILY_PRIORITY_DEADLINE_KIND: (FAMILY_PRIORITY_DEADLINE_KIND,),
}

SUPERSEDED_REASON = "Un message plus récent sur ce rendez-vous le remplace : non envoyé."
AUTHOR_REASON = "Le professeur a lui-même déplacé ou annulé ce rendez-vous depuis : message périmé, non envoyé."
ADDRESS_CHANGED_REASON = "Adresse de la famille corrigée depuis : non envoyé à l'ancienne adresse."
CANCELLED_BOOKING_REASON = "Rendez-vous annulé depuis : message périmé, non envoyé."


def teacher_event(email):
    """(événement, identifiant du professeur) lus dans la clé d'une notification au professeur.

    (None, None) pour une clé d'une autre forme ; identifiant None pour une clé ancienne, sans professeur.
    """
    match = _TEACHER_KEY.fullmatch(email.dedupe_key or "")
    if match is None:
        return None, None
    teacher = match.group("teacher")
    return match.group("event"), int(teacher) if teacher else None


def teacher_recipient(email):
    """Identifiant du professeur à qui s'adresse ce message, lu dans sa clé ; None si ce n'est pas un message à un
    professeur ou si on ne peut pas le savoir.

    Ancienne forme de clé d'une notification (sans professeur) : le professeur du rendez-vous, seulement si le message
    part bien à son adresse de notification actuelle (sinon on ne sait pas à qui il était destiné).
    """
    if email.kind == TEACHER_EVENT_KIND:
        event, teacher_id = teacher_event(email)
        if event is None:
            return None
        if teacher_id is None:
            booking = email.booking
            if booking is None or (booking.teacher.notification_email or "").lower() != email.to_address.lower():
                return None
            teacher_id = booking.teacher_id
        return teacher_id
    pattern = TEACHER_RECIPIENT_KEYS.get(email.kind)
    match = pattern.fullmatch(email.dedupe_key or "") if pattern else None
    return int(match.group("teacher")) if match else None


def superseding_kinds(kind):
    """Types de messages dont un exemplaire plus récent rend faux un message de type `kind`."""
    return tuple(newer for newer, older in SUPERSEDES.items() if kind in older)


def previous_labels(starts_at, ends_at, teacher_name):
    """Ancien horaire tel que le citent les avis de déplacement (« Ancien horaire, annulé : … »).

    `previous_minutes` : durée de l'ancien horaire. Depuis la version 0.7.0-rc2, un rendez-vous déplacé par la liste
    des créneaux prend la durée du créneau d'arrivée : l'avis au professeur qui perd le rendez-vous cite l'ancien
    horaire avec SA durée, pas celle du rendez-vous déplacé. Calculée en UTC, comme Booking.duration.
    """
    utc = dt.timezone.utc
    return {
        "previous_day_label": timeutils.format_day(timeutils.to_local(starts_at).date()),
        "previous_start_label": timeutils.format_time(starts_at),
        "previous_end_label": timeutils.format_time(ends_at),
        "previous_minutes": int((ends_at.astimezone(utc) - starts_at.astimezone(utc)).total_seconds() // 60),
        "previous_teacher": teacher_name,
    }


# Avis de déplacement sans ligne « Ancien horaire » : on ne sait pas quel horaire le destinataire connaît.
NO_PREVIOUS = {
    "previous_day_label": "",
    "previous_start_label": "",
    "previous_end_label": "",
    "previous_minutes": "",
    "previous_teacher": "",
}


def state_at(booking, since):
    """(professeur, début, fin) du rendez-vous à l'instant `since` (None : à sa création), lu dans son historique.

    C'est l'état « avant » du premier déplacement qui suit cet instant ; None s'il n'y en a aucun (ou si l'historique
    est illisible).
    """
    moves = BookingEvent.objects.filter(booking=booking, action=BookingEvent.Action.MOVED)
    if since is not None:
        moves = moves.filter(at__gt=since)
    event = moves.order_by("at", "pk").first()
    before = event.changes.get("avant") if event is not None and isinstance(event.changes, dict) else None
    try:
        return (
            before["teacher"],
            dt.datetime.fromisoformat(before["starts_at"]),
            dt.datetime.fromisoformat(before["ends_at"]),
        )
    except (TypeError, KeyError, ValueError):
        return None


def family_known_schedule(booking):
    """Horaire du rendez-vous que la famille connaît : (professeur, début, fin), ou None si c'est l'horaire actuel.

    Relecture de bugs-fonctionnels#1 : quand un avis de déplacement en remplace un autre pas encore parti (deux
    déplacements dans la même minute, panne), l'ancien horaire à citer n'est pas l'horaire intermédiaire, que la famille
    n'a jamais reçu, mais celui qu'elle connaît : celui du dernier message parti à son adresse qui donnait l'horaire,
    ou celui qu'elle a vu en agissant elle-même (réservation, déplacement, confirmation…), le plus récent des deux.
    """
    sent = OutboundEmail.objects.filter(
        booking=booking,
        kind__in=FAMILY_SCHEDULE_KINDS,
        status=OutboundEmail.Status.SENT,
        to_address__iexact=booking.email,
    ).aggregate(last=Max("created_at"))["last"]
    own = BookingEvent.objects.filter(booking=booking, actor_type=BookingEvent.ActorType.FAMILY).aggregate(
        last=Max("at")
    )["last"]
    return state_at(booking, max((moment for moment in (sent, own) if moment is not None), default=None))


def moved_context(booking, known, fallback):
    """Ancien horaire à citer dans un avis de déplacement (« previous_… »), et `unchanged` si le rendez-vous est revenu
    à l'horaire que le destinataire connaît (l'e-mail dit alors que rien ne change pour lui).

    `known` : (professeur, début, fin) que le destinataire connaît ; None : `fallback` est gardé. Le professeur n'est
    cité que s'il a changé.
    """
    if known is None:
        context = dict(fallback)
    else:
        name, starts_at, ends_at = known
        context = previous_labels(starts_at, ends_at, name)
        if starts_at == booking.starts_at and ends_at == booking.ends_at and name == booking.teacher.display_name:
            context["unchanged"] = True
    if context.get("previous_teacher") == booking.teacher.display_name:
        context["previous_teacher"] = ""
    return context


def booking_context(booking, **extra):
    site = SiteSettings.load()
    local_start = timeutils.to_local(booking.starts_at)
    context = {
        "site": site,
        "site_url": settings.RESCO_SITE_URL,
        "booking": booking,
        "teacher": booking.teacher,
        "day_label": timeutils.format_day(local_start.date()),
        "start_label": timeutils.format_time(booking.starts_at),
        "end_label": timeutils.format_time(booking.ends_at),
        # Créneau prioritaire (core/services/priority.py) : motif, réponse, date limite de remplacement d'un « Non ».
        "priority": priority.priority_of(booking),
    }
    context.update(extra)
    return context


def enqueue(kind, to_address, context, dedupe_key, booking=None):
    """Prépare un e-mail à partir des gabarits emails/<kind>.subject.txt et emails/<kind>.txt.

    Texte seul : aucune pièce jointe (OutboundEmail.calendar_text reste vide ; le lien avec Outlook, qui y mettait une
    invitation d'agenda, est retiré en version 0.7.0-rc2).
    """
    if not to_address:
        return None
    engine = engines["text"]
    with site_texts.shared():  # objet et texte : textes du site lus une seule fois
        subject = " ".join(engine.get_template(f"emails/{kind}.subject.txt").render(context).split())
        body = engine.get_template(f"emails/{kind}.txt").render(context).strip() + "\n"
    # Les blocs inclus (emails/_details.txt…) finissent par un saut de ligne : jamais plus d'une ligne vide de suite.
    body = re.sub(r"\n{3,}", "\n\n", body)
    email, _ = OutboundEmail.objects.get_or_create(
        dedupe_key=dedupe_key[:200],
        defaults={
            "kind": kind,
            "to_address": to_address,
            "subject": subject[:250],
            "body_text": body,
            "booking": booking,
        },
    )
    return email


def cancel(queryset, reason=None):
    """Annule les messages de `queryset` et efface leur texte. `reason` (facultatif) remplace la dernière erreur.

    L'appelant choisit les états visés (en attente seulement, ou en attente et en échec : `cancel_unsent`). Un
    message en cours d'envoi à cet instant part quand même (son texte est déjà lu) : il est alors noté « envoyé ».
    """
    # `calendar_text` : invitation d'agenda d'un message mis en file avant la version 0.7.0-rc2 (lien avec Outlook,
    # retiré) ; elle cite l'horaire et parfois le nom de l'élève : effacée avec le texte.
    values = {"status": OutboundEmail.Status.CANCELLED, "body_text": CANCELLED_BODY, "calendar_text": ""}
    if reason is not None:
        values["last_error"] = reason[:500]
    return queryset.update(**values)


def cancel_unsent(queryset, reason=None):
    """Annule les messages de `queryset` qui ne sont pas partis (en attente ou en échec) et efface leur texte."""
    return cancel(queryset.filter(status__in=UNSENT_STATUSES), reason)


def _same_recipient(email):
    """Messages du même rendez-vous qui décrivent la même chose au même destinataire que `email`.

    - famille : les types que SUPERSEDES relie à celui de `email` (dans un sens ou dans l'autre, voir l'appelant) ;
    - professeur : ses notifications sur ce rendez-vous, à la même adresse ET pour le même professeur (deux
      professeurs qui partagent une adresse reçoivent chacun le message d'un déplacement de l'un vers l'autre). Le
      professeur est lu dans la clé « teacher:<événement>:<rendez-vous>:<professeur>:v<n> » ; une clé d'avant cette
      règle, sans professeur, compte pour tous.
    """
    same = OutboundEmail.objects.filter(booking_id=email.booking_id)
    if email.kind != TEACHER_EVENT_KIND:
        return same
    same = same.filter(kind=TEACHER_EVENT_KIND, to_address__iexact=email.to_address)
    match = re.fullmatch(r"teacher:[a-z_]+:\d+:(\d+):v\d+", email.dedupe_key)
    if match:
        same = same.filter(dedupe_key__regex=rf"^teacher:[a-z_]+:{email.booking_id}:({match.group(1)}:)?v[0-9]+$")
    return same


def supersede(email):
    """Annule les messages plus anciens du même rendez-vous que `email` rend faux et qui ne sont pas encore partis.

    - famille : selon SUPERSEDES (confirmation, déplacement, nouveau lien, annulation) ;
    - professeur : ses notifications plus anciennes sur ce rendez-vous (« nouveau rendez-vous » remplacé par
      « annulé », ancien horaire par le nouveau).
    """
    if email is None or email.booking_id is None:
        return 0
    if email.kind == TEACHER_EVENT_KIND:
        older = _same_recipient(email)
    elif email.kind in SUPERSEDES:
        older = _same_recipient(email).filter(kind__in=SUPERSEDES[email.kind])
    else:
        return 0
    return cancel_unsent(older.filter(pk__lt=email.pk), SUPERSEDED_REASON)


def _teacher_notices(booking_id, teacher_id, events):
    """Notifications de ce professeur sur ce rendez-vous pour ces événements (clé avec ou sans professeur)."""
    pattern = "|".join(re.escape(event) for event in events)
    return OutboundEmail.objects.filter(
        booking_id=booking_id,
        kind=TEACHER_EVENT_KIND,
        dedupe_key__regex=rf"^teacher:({pattern}):{booking_id}:({teacher_id}:)?v[0-9]+$",
    )


def cancel_teacher_schedule_notices(booking_ids, reason=CANCELLED_BOOKING_REASON):
    """Retire les annonces au professeur (nouveau rendez-vous, déplacement) pas encore parties de rendez-vous annulés.

    Appelée à chaque annulation (core.services.booking : _apply_cancel, et une seule fois par lot pour l'annulation en
    masse) : un « Nouveau rendez-vous » resté en file pendant une panne ne part pas après l'annulation, même quand
    aucun e-mail d'annulation ne le remplace (le professeur a annulé lui-même, annulation en masse prévenue par un seul
    récapitulatif, professeur qui ne reçoit plus d'e-mail à chaque événement). Le retrait vers un collègue
    (« moved_out ») et l'annulation restent.
    """
    pattern = "|".join(TEACHER_SCHEDULE_EVENTS)
    notices = OutboundEmail.objects.filter(
        booking_id__in=list(booking_ids),
        kind=TEACHER_EVENT_KIND,
        dedupe_key__regex=rf"^teacher:({pattern}):[0-9]+:",
    )
    return cancel_unsent(notices, reason)


def superseded(email):
    """Vrai si un message plus récent du même rendez-vous rend `email` faux (qu'il soit parti, en file ou annulé)."""
    if email.booking_id is None:
        return False
    if email.kind == TEACHER_EVENT_KIND:
        newer = _same_recipient(email)
    else:
        kinds = superseding_kinds(email.kind)
        if not kinds:
            return False
        newer = _same_recipient(email).filter(kind__in=kinds)
    return newer.filter(pk__gt=email.pk).exists()


def superseded_among(email, siblings):
    """Même règle que superseded, sans requête : `siblings` sont les messages du même rendez-vous déjà lus (page
    « E-mails » de l'administration, audit MET-06 ; notifications.services.SkipContext). Comparaisons identiques à
    _same_recipient : adresse sans tenir compte des majuscules (UPPER, comme iexact), clé lue comme dans la base."""
    if email.booking_id is None:
        return False
    if email.kind == TEACHER_EVENT_KIND:
        address = email.to_address.upper()
        match = re.fullmatch(r"teacher:[a-z_]+:\d+:(\d+):v\d+", email.dedupe_key)
        key = re.compile(rf"teacher:[a-z_]+:{email.booking_id}:({match.group(1)}:)?v[0-9]+") if match else None

        def same(other):
            return (
                other.kind == TEACHER_EVENT_KIND
                and other.to_address.upper() == address
                and (key is None or key.fullmatch(other.dedupe_key or "") is not None)
            )

    else:
        kinds = superseding_kinds(email.kind)
        if not kinds:
            return False

        def same(other):
            return other.kind in kinds

    return any(other.booking_id == email.booking_id and other.pk > email.pk and same(other) for other in siblings)


# ---------------------------------------------------------------------------
# Notifications aux professeurs (EF-17)
# ---------------------------------------------------------------------------


_DOMAIN_PATTERN = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}$")


def normalize_domain(text):
    """Nom de domaine comparable (minuscules, forme ASCII), ou None si ce n'est pas un nom de domaine.

    Accepte « montlucon.fr », « @montlucon.fr », « Montlucon.FR », et les domaines accentués (« mairie-montluçon.fr »).
    """
    domain = (text or "").strip().lstrip("@").strip().rstrip(".").lower()
    if not domain:
        return None
    try:
        domain = domain.encode("idna").decode("ascii")
    except UnicodeError:
        return None
    return domain if _DOMAIN_PATTERN.match(domain) else None


def notification_domains(site=None):
    """Domaines autorisés pour les adresses de notification des professeurs (liste vide : toutes acceptées).

    Réglage de l'administrateur (Paramètres). Vide par défaut : le comportement d'avant ce réglage est gardé.
    """
    site = site or SiteSettings.load()
    return site.notification_domain_list()


def domain_allowed(address, domains):
    """Vrai si l'adresse appartient à un des domaines (ou à un de leurs sous-domaines) ; toujours vrai sans liste."""
    if not domains:
        return True
    domain = normalize_domain((address or "").rpartition("@")[2]) or ""
    for allowed in domains:
        allowed = normalize_domain(allowed)
        if allowed and (domain == allowed or domain.endswith("." + allowed)):
            return True
    return False


def domains_label(domains):
    """« @montlucon.fr ou @agglo-montlucon.fr » : les domaines acceptés, à citer dans un message."""
    return " ou ".join(f"@{domain}" for domain in domains)


def teacher_has_left(teacher, deactivating=None):
    """Vrai si ce professeur a des comptes Professeur et qu'ils sont tous désactivés (départ).

    Seul un compte au rôle Professeur compte : un départ coupe toutes les notifications, il doit donc être sans
    ambiguïté (`is_author` reconnaît en plus un compte rattaché qui utilise l'adresse de notification du professeur,
    mais ne pas prévenir quelqu'un de sa propre action ne coupe rien d'autre). Un gestionnaire ou un
    administrateur rattaché « par commodité » ne compte pas : son départ ne coupe pas les notifications du professeur.
    Un professeur sans compte Professeur (adresse renseignée par l'administrateur) reste donc prévenu.
    `deactivating` : compte compté comme désactivé (page de confirmation de la désactivation, avant d'agir).
    """
    states = [
        active and pk != deactivating
        for pk, active in StaffUser.objects.filter(teacher=teacher, role=StaffUser.Role.PROFESSOR).values_list(
            "pk", "is_active"
        )
    ]
    return bool(states) and not any(states)


def teachers_who_left(teacher_ids):
    """Identifiants, parmi `teacher_ids`, des professeurs partis (même règle que teacher_has_left), en une requête."""
    states = {}
    for teacher_id, active in StaffUser.objects.filter(
        teacher_id__in=list(teacher_ids), role=StaffUser.Role.PROFESSOR
    ).values_list("teacher_id", "is_active"):
        states[teacher_id] = states.get(teacher_id, False) or active
    return {teacher_id for teacher_id, any_active in states.items() if not any_active}


def teacher_address(teacher, site=None):
    """Adresse où envoyer un e-mail à ce professeur, ou "" si rien ne doit partir.

    Rien ne part sans adresse, vers une adresse hors des domaines autorisés (réglage de l'administrateur), ni après
    le départ du professeur (tous ses comptes Professeur désactivés).
    """
    address = teacher.notification_email
    if not address or not domain_allowed(address, notification_domains(site)) or teacher_has_left(teacher):
        return ""
    return address


def _same_person(account, teacher):
    """Vrai si ce compte est celui du professeur lui-même (qu'il soit actif ou non).

    - un compte Professeur rattaché à ce professeur ;
    - un autre compte rattaché à ce professeur (administrateur ou gestionnaire) qui utilise l'adresse de notification
      du professeur, sans tenir compte des majuscules : une directrice qui enseigne, avec un seul compte Administrateur
      rattaché à son propre agenda (relecture de bugs-fonctionnels#2). Un gestionnaire rattaché « par commodité », dont
      l'adresse est autre, reste un tiers.
    """
    if account is None or getattr(account, "teacher_id", None) != teacher.id:
        return False
    if getattr(account, "role", None) == StaffUser.Role.PROFESSOR:
        return True
    address = (teacher.notification_email or "").strip().lower()
    return bool(address) and (getattr(account, "email", "") or "").strip().lower() == address


def is_author(actor, teacher):
    """Vrai si l'action vient du professeur lui-même : il n'est pas prévenu de ce qu'il fait.

    L'auteur est un compte actif qui représente ce professeur (`_same_person`) : son compte Professeur, ou un compte
    Administrateur ou Gestionnaire rattaché à lui et qui utilise son adresse de notification. Un gestionnaire ou un
    administrateur rattaché avec une autre adresse (par commodité, ou ancien compte Professeur dont le rôle a changé)
    reste un tiers : le professeur est prévenu de ses actions (audit bugs-fonctionnels#2).
    """
    return actor is not None and getattr(actor, "is_active", True) and _same_person(actor, teacher)


def notify_teacher(booking, event, actor=None, extra=None, teacher=None):
    """Prévient un professeur d'un événement, s'il l'a demandé et s'il n'en est pas l'auteur.

    `teacher` : le professeur à prévenir (par défaut celui du rendez-vous) ; un déplacement vers un autre professeur
    prévient aussi celui qui perd le rendez-vous (événement « moved_out »). L'identifiant du professeur entre dans la
    clé : les deux messages d'un même déplacement ne se confondent pas.
    Un déplacement fait « sans prévenir la famille » prévient quand même le professeur. Texte seul : aucune invitation
    d'agenda n'est jointe (lien avec Outlook retiré en version 0.7.0-rc2, même si un ancien réglage vaut « activé »).
    """
    teacher = teacher or booking.teacher
    if is_author(actor, teacher):
        # Il voit l'état actuel du rendez-vous en agissant : ses avis sur ce rendez-vous pas encore partis sont
        # périmés (« Nouveau rendez-vous » ou ancien horaire après qu'il l'a lui-même déplacé).
        cancel_unsent(_teacher_notices(booking.pk, teacher.pk, TEACHER_EVENTS), AUTHOR_REASON)
        return None
    if not teacher.notify_each_event:
        return None
    address = teacher_address(teacher)
    if not address:
        return None
    extra = dict(extra or {})
    if event == "moved":
        # Le professeur n'a pas encore reçu l'annonce de ce rendez-vous (panne, deux déplacements de suite) : un
        # « déplacé » lui parlerait d'un ancien horaire qu'il n'a jamais connu. Il reçoit l'annonce, au nouvel horaire,
        # qui remplace l'ancienne (supersede, plus bas).
        announcement = _unsent_announcement(booking, teacher, address)
        if announcement:
            event = announcement
        elif _unsent_notices(booking, teacher, address, TEACHER_EVENTS).exists():
            # Un « déplacé » pas encore parti est remplacé : l'ancien horaire à citer est celui que le professeur
            # connaît, pas l'horaire intermédiaire (relecture de bugs-fonctionnels#1) ; inconnu : pas de ligne.
            extra.update(moved_context(booking, _teacher_known_schedule(booking, teacher, address), NO_PREVIOUS))
    elif event == "moved_in" and _unsent_notices(booking, teacher, address, ("moved_out",)).exists():
        # Aller-retour (A → B → A) avant que le retrait ne parte : si le professeur connaissait ce rendez-vous, ce
        # n'est pas un nouveau rendez-vous pour lui mais un déplacement depuis l'horaire qu'il connaît (ou rien ne
        # change). Il ne le connaissait pas : il reçoit l'annonce « Nouveau rendez-vous dans votre agenda ».
        known = _teacher_known_schedule(booking, teacher, address)
        if known is not None:
            event = "moved"
            extra.update(moved_context(booking, known, NO_PREVIOUS))
    elif event == "moved_out" and _unsent_announcement(booking, teacher, address):
        # L'annonce de ce rendez-vous ne lui est pas encore parvenue : l'avis de retrait le dit.
        extra["unannounced"] = True
    context = booking_context(booking, event=event, **extra)
    context["teacher"] = teacher
    key = f"teacher:{event}:{booking.pk}:{teacher.pk}:v{booking.version}"
    email = enqueue(TEACHER_EVENT_KIND, address, context, key, booking=booking)
    supersede(email)
    return email


def _unsent_notices(booking, teacher, address, events):
    """Notifications de ce professeur sur ce rendez-vous pour ces événements, à cette adresse, pas encore parties."""
    return (
        _teacher_notices(booking.pk, teacher.pk, events)
        .filter(to_address__iexact=address, status__in=UNSENT_STATUSES)
        .exclude(body_text__in=ERASED_BODIES)
    )


def _teacher_known_schedule(booking, teacher, address):
    """Horaire de ce rendez-vous que le professeur connaît : (professeur, début, fin), ou None s'il ne le connaît pas.

    Il le connaît depuis la dernière notification partie à son adresse, si elle le plaçait dans son agenda (nouveau
    rendez-vous, déplacé) et non si elle l'en retirait (retrait, annulation), ou depuis sa dernière action sur ce
    rendez-vous (il l'a vu en agissant), la plus récente des deux. Sans l'une ni l'autre : None (il n'a reçu aucun
    message sur ce rendez-vous).
    """
    points = []
    last_sent = (
        _teacher_notices(booking.pk, teacher.pk, TEACHER_EVENTS)
        .filter(to_address__iexact=address, status=OutboundEmail.Status.SENT)
        .order_by("-created_at", "-pk")
        .values_list("created_at", "dedupe_key")
        .first()
    )
    if last_sent is not None:
        match = _TEACHER_KEY.fullmatch(last_sent[1])
        points.append((last_sent[0], match is not None and match.group("event") in TEACHER_SCHEDULE_EVENTS))
    own = [
        event.at
        for event in BookingEvent.objects.filter(booking=booking, actor__teacher=teacher).select_related("actor")
        if _same_person(event.actor, teacher)
    ]
    if own:
        points.append((max(own), True))
    if not points:
        return None
    since, knows = max(points, key=lambda point: point[0])
    return state_at(booking, since) if knows else None


def _unsent_announcement(booking, teacher, address):
    """Événement (« created », « moved_in ») de l'annonce de ce rendez-vous à ce professeur pas encore partie, ou None.

    Même destinataire que `supersede` (même adresse, même professeur) : une annonce partie vers une autre adresse n'est
    pas remplacée, le professeur la reçoit et le « déplacé » qui suit reste juste.
    """
    key = (
        _unsent_notices(booking, teacher, address, TEACHER_ANNOUNCEMENT_EVENTS)
        .order_by("-pk")
        .values_list("dedupe_key", flat=True)
        .first()
    )
    return _TEACHER_KEY.fullmatch(key).group("event") if key else None
