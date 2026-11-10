"""Lien avec Outlook, dans un seul sens (Rendevo vers Outlook) : abonnement d'agenda et invitations jointes.

Décision du propriétaire (version 0.6.0) : la collectivité utilise Exchange 2013 sur site ; aucune bibliothèque, aucun
accès à Exchange. Deux moyens, activés séparément par l'administrateur (page « Paramètres », rubrique « Lien avec
Outlook »), désactivés par défaut :

1. Abonnement d'agenda (RFC 5545) : chaque professeur a une adresse secrète (/calendrier/<jeton>.ics), qu'il ajoute
   dans Outlook (« Ajouter un calendrier », « À partir d'Internet »). Outlook la relit de lui-même. Elle contient les
   rendez-vous à venir et ceux des FEED_PAST_DAYS derniers jours ; un rendez-vous annulé en est retiré. Si le
   professeur le choisit, ses créneaux personnels y sont aussi (titre et catégorie seulement, jamais la note).
   - Jeton de 256 bits, recalculable (HMAC du sel avec une clé du serveur, comme les liens des familles) : le
     professeur peut revoir son adresse ; la base seule ne la donne pas.
   - Abonnement désactivé dans les Paramètres, professeur parti (tous ses comptes Professeur désactivés) ou adresse
     désactivée : la page répond « introuvable », aussitôt (aucun cache partagé : « Cache-Control: private »).
2. Invitation (iTIP, RFC 5546) jointe à l'e-mail que le professeur reçoit déjà pour un nouveau rendez-vous, un
   déplacement ou une annulation (core.services.mail.notify_teacher) : METHOD:REQUEST (SEQUENCE = version du
   rendez-vous, qui augmente à chaque déplacement : Outlook met à jour l'élément), METHOD:CANCEL à l'annulation et
   quand le rendez-vous part chez un collègue. Le texte est préparé à la mise en file (OutboundEmail.calendar_text) et
   effacé avec celui du message. Aucun e-mail en plus : un professeur qui n'est pas prévenu (il a fait l'action
   lui-même, ou il ne veut pas d'e-mail à chaque événement) ne reçoit pas d'invitation ; l'abonnement, lui, est
   toujours à jour.

Contenu (les deux moyens) : « Rendez-vous – <instrument> » et l'heure ; le prénom et le nom de l'élève seulement si
l'administrateur a coché « Nom de l'élève dans Outlook ». Jamais l'e-mail ni le téléphone de la famille, ni la
référence du rendez-vous. Un lien vers la fiche dans l'espace agents (connexion exigée) complète la description.

Identifiant (UID) d'un rendez-vous : « rendez-vous-<n° du rendez-vous>-<n° du professeur>@<site> » : il est stable,
et un rendez-vous déplacé chez un collègue est un autre élément pour chacun (deux professeurs qui partagent une boîte
reçoivent l'annulation de l'un et l'invitation de l'autre sans qu'elles se confondent).
"""

import base64
import datetime as dt
import hashlib
import hmac
import secrets
from email.utils import parseaddr
from urllib.parse import urlsplit

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.urls import reverse

from core import icalendar, timeutils
from core.models import Booking, CalendarFeed, PersonalSlot, SiteSettings

# Rendez-vous passés gardés dans l'abonnement : assez pour retrouver la semaine dernière, pas plus.
FEED_PAST_DAYS = 30
# Délai de relecture conseillé à Outlook, et durée pendant laquelle il peut garder sa copie.
FEED_REFRESH_MINUTES = 60
FEED_CACHE_SECONDS = 15 * 60
# Dernière lecture de l'adresse : notée à l'heure près (une écriture en base par heure au plus).
LAST_USED_PRECISION = dt.timedelta(hours=1)

REQUEST = "REQUEST"
CANCEL = "CANCEL"
# Événement d'un e-mail au professeur (core.services.mail.TEACHER_EVENTS) → méthode de l'invitation jointe.
EVENT_METHODS = {"created": REQUEST, "moved": REQUEST, "moved_in": REQUEST, "moved_out": CANCEL, "cancelled": CANCEL}

DASH = "–"


# ---------------------------------------------------------------------------
# Réglages
# ---------------------------------------------------------------------------


def feed_enabled(site=None):
    return bool((site or SiteSettings.load()).outlook_feed_enabled)


def invitations_enabled(site=None):
    return bool((site or SiteSettings.load()).outlook_invitations_enabled)


def any_enabled(site=None):
    site = site or SiteSettings.load()
    return feed_enabled(site) or invitations_enabled(site)


# ---------------------------------------------------------------------------
# Adresse secrète de l'abonnement
# ---------------------------------------------------------------------------


def _key():
    secret = settings.RESCO_LINK_KEY or settings.SECRET_KEY
    return hashlib.sha256(("resco-calendar-feed:" + secret).encode("utf-8")).digest()


def hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _token_for(salt):
    digest = hmac.new(_key(), salt.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def feed_of(teacher):
    return CalendarFeed.objects.filter(teacher=teacher).first()


def issue_feed(teacher):
    """Crée l'adresse du professeur, ou la remplace (l'ancienne ne répond plus). Garde le choix des créneaux
    personnels. Renvoie l'abonnement."""
    salt = secrets.token_hex(16)
    with transaction.atomic():
        feed, created = CalendarFeed.objects.select_for_update().get_or_create(
            teacher=teacher, defaults={"salt": salt, "token_hash": hash_token(_token_for(salt))}
        )
        if not created:
            feed.salt = salt
            feed.token_hash = hash_token(_token_for(salt))
            feed.created_at = timeutils.now()
            feed.last_used_at = None
            feed.save(update_fields=["salt", "token_hash", "created_at", "last_used_at"])
    return feed


def revoke_feed(teacher):
    """Désactive l'adresse du professeur. Renvoie True si elle existait."""
    deleted, _ = CalendarFeed.objects.filter(teacher=teacher).delete()
    return bool(deleted)


def feed_url(feed):
    """Adresse complète de l'abonnement (à copier dans Outlook)."""
    return settings.RESCO_SITE_URL + reverse("calendar_feed", kwargs={"token": _token_for(feed.salt)})


def resolve(token):
    """Abonnement correspondant au jeton (professeur chargé), ou None. Ne regarde pas les réglages."""
    if not token or len(token) > 100:
        return None
    return CalendarFeed.objects.select_related("teacher").filter(token_hash=hash_token(token)).first()


def note_use(feed, now=None):
    """Note la lecture de l'adresse, à l'heure près (pas d'écriture à chaque lecture d'Outlook)."""
    now = now or timeutils.now()
    if feed.last_used_at is None or now - feed.last_used_at >= LAST_USED_PRECISION:
        CalendarFeed.objects.filter(pk=feed.pk).update(last_used_at=now)


# ---------------------------------------------------------------------------
# Contenu commun : un rendez-vous, un créneau personnel
# ---------------------------------------------------------------------------


def _site_host():
    return urlsplit(settings.RESCO_SITE_URL).hostname or "localhost"


def booking_uid(booking_id, teacher_id):
    return f"rendez-vous-{booking_id}-{teacher_id}@{_site_host()}"


def personal_uid(slot_id):
    return f"creneau-personnel-{slot_id}@{_site_host()}"


def booking_summary(booking, with_names):
    """« Rendez-vous – Piano » ; avec le nom : « Rendez-vous – Léa Martin – Piano »."""
    parts = ["Rendez-vous"]
    if with_names and booking.student_name:
        parts.append(booking.student_name)
    if booking.instrument:
        parts.append(booking.instrument)
    summary = f" {DASH} ".join(parts)
    if booking.status in Booking.AWAITING_STATUSES:
        summary += " (en attente de confirmation)"
    return summary


def _category_name(item, teacher_id, base_name):
    """Nom de la catégorie de l'élément (commune, ou de cet agenda) ; sinon sa catégorie de base."""
    category = item.category
    if category is not None and category.teacher_id in (None, teacher_id):
        return category.name
    return base_name


def booking_description(booking, with_names):
    lines = []
    if with_names and booking.student_name:
        lines.append(f"Élève : {booking.student_name}")
    if booking.instrument:
        lines.append(f"Instrument : {booking.instrument}")
    if booking.status in Booking.AWAITING_STATUSES:
        lines.append("La famille n'a pas encore confirmé sa réservation.")
    lines.append(f"Détails dans l'espace agents : {_booking_url(booking)}")
    return "\n".join(lines)


def _booking_url(booking):
    return settings.RESCO_SITE_URL + reverse("staff:booking_detail", kwargs={"pk": booking.pk})


def booking_event(booking, *, teacher_id, with_names, dtstamp, start=None, end=None, cancelled=False):
    """VEVENT d'un rendez-vous (dictionnaire pour core.icalendar)."""
    if cancelled:
        status = "CANCELLED"
    elif booking.status in Booking.AWAITING_STATUSES:
        status = "TENTATIVE"
    else:
        status = "CONFIRMED"
    return {
        "uid": booking_uid(booking.pk, teacher_id),
        "dtstamp": dtstamp,
        "start": start or booking.starts_at,
        "end": end or booking.ends_at,
        "sequence": booking.version,
        "summary": booking_summary(booking, with_names),
        "description": booking_description(booking, with_names),
        "url": _booking_url(booking),
        "categories": [_category_name(booking, teacher_id, "Rendez-vous")],
        "status": status,
    }


def personal_event(slot):
    """VEVENT d'un créneau personnel : titre et catégorie, jamais la note (texte libre qui peut citer une personne)."""
    url = settings.RESCO_SITE_URL + reverse("staff:personal_slot_detail", kwargs={"pk": slot.pk})
    return {
        "uid": personal_uid(slot.pk),
        # Abonnement (sans METHOD) : DTSTAMP = dernière modification de l'élément (RFC 5545, §3.8.7.2), stable.
        "dtstamp": slot.updated_at,
        "last_modified": slot.updated_at,
        "start": slot.starts_at,
        "end": slot.ends_at,
        "summary": slot.title,
        "description": f"Créneau personnel. Détails dans l'espace agents : {url}",
        "url": url,
        "categories": [_category_name(slot, slot.teacher_id, "Personnel")],
        "status": "CONFIRMED",
        # Une simple note (qui ne bloque pas les réservations) n'occupe pas le professeur.
        "transparent": not slot.blocks_bookings,
    }


# ---------------------------------------------------------------------------
# Abonnement
# ---------------------------------------------------------------------------


def feed_bookings(teacher, now):
    """Rendez-vous de l'abonnement : à venir et des FEED_PAST_DAYS derniers jours, ni annulés, ni effacés.

    Une demande prioritaire pas encore confirmée (CLAIM) n'occupe pas le créneau : absente. Une réservation en
    attente de confirmation par la famille occupe le créneau : présente, « provisoire ».
    """
    return (
        Booking.objects.filter(
            teacher=teacher,
            starts_at__gte=now - dt.timedelta(days=FEED_PAST_DAYS),
            anonymized_at__isnull=True,
        )
        .exclude(status__in=Booking.FREEING_STATUSES)
        .select_related("category")
        .order_by("starts_at", "pk")
    )


def feed_personal_slots(teacher, now):
    return (
        PersonalSlot.objects.filter(teacher=teacher, starts_at__gte=now - dt.timedelta(days=FEED_PAST_DAYS))
        .select_related("category")
        .order_by("starts_at", "pk")
    )


def feed_text(feed, now=None, site=None):
    """Texte iCalendar de l'abonnement d'un professeur. Identique d'une lecture à l'autre tant que rien ne change
    (DTSTAMP = dernière modification) : la vue en tire son ETag."""
    now = now or timeutils.now()
    site = site or SiteSettings.load()
    teacher = feed.teacher
    with_names = site.outlook_student_names
    events = [
        booking_event(booking, teacher_id=teacher.pk, with_names=with_names, dtstamp=booking.updated_at)
        | {"last_modified": booking.updated_at}
        for booking in feed_bookings(teacher, now)
    ]
    if feed.include_personal:
        events.extend(personal_event(slot) for slot in feed_personal_slots(teacher, now))
        events.sort(key=lambda event: (event["start"], event["uid"]))
    name = f"{site.service_name} {DASH} {teacher.display_name}"
    return icalendar.calendar(events, name=name, refresh_minutes=FEED_REFRESH_MINUTES)


# ---------------------------------------------------------------------------
# Invitations
# ---------------------------------------------------------------------------


def organizer():
    """(nom, adresse) de l'organisateur des invitations : l'expéditeur des e-mails du site."""
    name, address = parseaddr(settings.DEFAULT_FROM_EMAIL)
    return (name or SiteSettings.load().service_name, address or "noreply@" + _site_host())


def invitation_text(booking, teacher, event, address, *, previous_span=None, now=None, site=None):
    """Texte iCalendar de l'invitation jointe à l'e-mail `event` au professeur, ou "" si rien n'est à joindre.

    `previous_span` : (début, fin) que le professeur connaissait, pour l'annulation d'un rendez-vous parti chez un
    collègue (« moved_out ») : l'élément retiré d'Outlook est celui de l'ancien horaire.
    """
    site = site or SiteSettings.load()
    method = EVENT_METHODS.get(event)
    if not method or not invitations_enabled(site) or not address:
        return ""
    start, end = previous_span if (method == CANCEL and previous_span) else (None, None)
    vevent = booking_event(
        booking,
        teacher_id=teacher.pk,
        with_names=site.outlook_student_names,
        dtstamp=now or timeutils.now(),
        start=start,
        end=end,
        cancelled=method == CANCEL,
    )
    vevent["organizer"] = organizer()
    vevent["attendee"] = (teacher.display_name, address)
    return icalendar.calendar([vevent], method=method)


def invitation_method(calendar_text):
    """Méthode (REQUEST, CANCEL) lue dans le texte d'une invitation, ou "" si elle est absente."""
    for line in (calendar_text or "").split(icalendar.CRLF):
        if line.startswith("METHOD:"):
            return line.removeprefix("METHOD:").strip()
    return ""


class InvitationEmail(EmailMultiAlternatives):
    """E-mail au professeur avec son invitation d'agenda, sous la forme qu'Outlook et Exchange reconnaissent.

    - multipart/mixed
      - multipart/alternative : le texte habituel, puis « text/calendar; method=REQUEST » (ou CANCEL) : Exchange en
        fait une demande de réunion (boutons Accepter, Supprimer du calendrier…) ;
      - invitation.ics (application/ics) en pièce jointe : une autre messagerie peut l'ouvrir ou l'importer.
    La partie calendrier est encodée en base64 : ses fins de ligne CRLF arrivent intactes.
    """

    def __init__(self, *, calendar_text, **kwargs):
        super().__init__(**kwargs)
        self.calendar_text = calendar_text
        self.calendar_method = invitation_method(calendar_text) or REQUEST
        self.attach_alternative(calendar_text, "text/calendar")
        self.attach("invitation.ics", calendar_text.encode("utf-8"), "application/ics")

    def message(self, *args, **kwargs):
        msg = super().message(*args, **kwargs)
        for part in msg.walk():
            if part.get_content_type() == "text/calendar":
                part.set_param("method", self.calendar_method, requote=False)
                payload = self.calendar_text.encode("utf-8")
                del part["Content-Transfer-Encoding"]
                part.set_payload(base64.encodebytes(payload).decode("ascii"))
                part["Content-Transfer-Encoding"] = "base64"
        return msg
