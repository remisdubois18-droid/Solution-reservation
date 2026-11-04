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
  À l'annulation d'un rendez-vous, ces annonces pas encore parties sont retirées tout de suite, même quand le
  professeur n'est pas prévenu de l'annulation par un e-mail rattaché au rendez-vous (il en est l'auteur ; annulation
  en masse : un seul récapitulatif, détaché du rendez-vous) : `cancel_teacher_schedule_notices`.

Texte effacé (audit rgpd-donnees#2)
-----------------------------------
Le texte d'un message contient des données personnelles et parfois un lien secret : il est effacé dès que le message
part (notifications.services) ou est annulé (`cancel`, ici), quelle que soit la raison de l'annulation.
"""

import re

from django.conf import settings
from django.template import engines

from core import timeutils
from core.models import OutboundEmail, SiteSettings, StaffUser

# Texte qui remplace celui d'un message parti (notifications.services.SENT_BODY garde son ancien nom).
ERASED_BODY = "[Contenu effacé après envoi : protection des données personnelles]\n"
# Texte qui remplace celui d'un message annulé, jamais parti.
CANCELLED_BODY = "[Contenu effacé : message annulé, jamais envoyé (protection des données personnelles)]\n"
# Un message dont le texte a été effacé ne doit jamais partir (il n'enverrait que ce texte de remplacement).
ERASED_BODIES = (ERASED_BODY, CANCELLED_BODY)

UNSENT_STATUSES = (OutboundEmail.Status.PENDING, OutboundEmail.Status.FAILED)

# Messages à la famille qui décrivent l'état d'un rendez-vous (horaire, professeur, lien personnel).
FAMILY_STATE_KINDS = ("family_confirmation", "family_moved", "family_new_link")
FAMILY_CANCELLED_KIND = "family_cancelled"
TEACHER_EVENT_KIND = "teacher_event"
# Notifications au professeur qui annoncent un rendez-vous de son agenda ou son horaire : fausses dès que le rendez-vous
# est annulé, effacé, parti chez un collègue ou commencé. « cancelled » et « moved_out » restent vraies.
TEACHER_SCHEDULE_EVENTS = ("created", "moved", "moved_in")
# Notifications qui annoncent au professeur un rendez-vous qu'il ne connaissait pas encore.
TEACHER_ANNOUNCEMENT_EVENTS = ("created", "moved_in")
# Clé d'une notification au professeur : « teacher:<événement>:<rendez-vous>:<professeur>:v<n> » (sans professeur
# avant la correction du déplacement vers un collègue).
_TEACHER_KEY = re.compile(r"teacher:(?P<event>[a-z_]+):(?P<booking>\d+):(?:(?P<teacher>\d+):)?v\d+")

# Pour chaque type de message : les types de messages plus anciens, sur le même rendez-vous, qu'il rend faux.
# Une annulation n'est jamais remplacée (un rendez-vous annulé ne redevient pas actif).
SUPERSEDES = {
    "family_confirmation": FAMILY_STATE_KINDS,
    "family_moved": FAMILY_STATE_KINDS,
    "family_new_link": FAMILY_STATE_KINDS,
    FAMILY_CANCELLED_KIND: FAMILY_STATE_KINDS + ("family_reminder", "family_confirm_request"),
    "family_confirm_request": ("family_confirm_request",),
}

SUPERSEDED_REASON = "Un message plus récent sur ce rendez-vous le remplace : non envoyé."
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


def superseding_kinds(kind):
    """Types de messages dont un exemplaire plus récent rend faux un message de type `kind`."""
    return tuple(newer for newer, older in SUPERSEDES.items() if kind in older)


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
    }
    context.update(extra)
    return context


def enqueue(kind, to_address, context, dedupe_key, booking=None):
    """Prépare un e-mail à partir des gabarits emails/<kind>.subject.txt et emails/<kind>.txt."""
    if not to_address:
        return None
    engine = engines["text"]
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
    values = {"status": OutboundEmail.Status.CANCELLED, "body_text": CANCELLED_BODY}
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

    Seul un compte au rôle Professeur représente le professeur (même règle que `is_author`). Un gestionnaire ou un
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


def teacher_address(teacher, site=None):
    """Adresse où envoyer un e-mail à ce professeur, ou "" si rien ne doit partir.

    Rien ne part sans adresse, vers une adresse hors des domaines autorisés (réglage de l'administrateur), ni après
    le départ du professeur (tous ses comptes Professeur désactivés).
    """
    address = teacher.notification_email
    if not address or not domain_allowed(address, notification_domains(site)) or teacher_has_left(teacher):
        return ""
    return address


def is_author(actor, teacher):
    """Vrai si l'action vient du compte Professeur de ce professeur : il n'est pas prévenu de ce qu'il fait lui-même.

    Seul un compte au rôle Professeur représente le professeur. Un gestionnaire ou un administrateur rattaché à un
    professeur (par commodité, ou ancien compte Professeur dont le rôle a changé) reste un tiers : le professeur est
    prévenu de ses actions (audit bugs-fonctionnels#2).
    """
    return (
        actor is not None
        and getattr(actor, "role", None) == StaffUser.Role.PROFESSOR
        and getattr(actor, "teacher_id", None) == teacher.id
    )


def notify_teacher(booking, event, actor=None, extra=None, teacher=None):
    """Prévient un professeur d'un événement, s'il l'a demandé et s'il n'en est pas l'auteur.

    `teacher` : le professeur à prévenir (par défaut celui du rendez-vous) ; un déplacement vers un autre professeur
    prévient aussi celui qui perd le rendez-vous (événement « moved_out »). L'identifiant du professeur entre dans la
    clé : les deux messages d'un même déplacement ne se confondent pas.
    """
    teacher = teacher or booking.teacher
    if not teacher.notify_each_event or is_author(actor, teacher):
        return None
    address = teacher_address(teacher)
    if not address:
        return None
    if event == "moved":
        # Le professeur n'a pas encore reçu l'annonce de ce rendez-vous (panne, deux déplacements de suite) : un
        # « déplacé » lui parlerait d'un ancien horaire qu'il n'a jamais connu. Il reçoit l'annonce, au nouvel horaire,
        # qui remplace l'ancienne (supersede, plus bas).
        event = _unsent_announcement(booking, teacher, address) or event
    context = booking_context(booking, event=event, **(extra or {}))
    context["teacher"] = teacher
    key = f"teacher:{event}:{booking.pk}:{teacher.pk}:v{booking.version}"
    email = enqueue(TEACHER_EVENT_KIND, address, context, key, booking=booking)
    supersede(email)
    return email


def _unsent_announcement(booking, teacher, address):
    """Événement (« created », « moved_in ») de l'annonce de ce rendez-vous à ce professeur pas encore partie, ou None.

    Même destinataire que `supersede` (même adresse, même professeur) : une annonce partie vers une autre adresse n'est
    pas remplacée, le professeur la reçoit et le « déplacé » qui suit reste juste.
    """
    key = (
        _teacher_notices(booking.pk, teacher.pk, TEACHER_ANNOUNCEMENT_EVENTS)
        .filter(to_address__iexact=address, status__in=UNSENT_STATUSES)
        .exclude(body_text__in=ERASED_BODIES)
        .order_by("-pk")
        .values_list("dedupe_key", flat=True)
        .first()
    )
    return _TEACHER_KEY.fullmatch(key).group("event") if key else None
