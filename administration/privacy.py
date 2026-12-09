"""Demandes des personnes (RGPD) traitées depuis l'administration : aperçu, extrait, reçu.

Ce fichier PRÉPARE ce que les pages montrent ; il ne modifie rien. L'effacement lui-même est fait par
notifications.services.erase_personal_data, le même service que la commande `erase_personal_data` : la sélection
des rendez-vous (`erasure_queryset`) et les entrées de la liste de blocage (`blocked_address_entries`) viennent
aussi de là, pour que l'aperçu montre exactement ce que l'exécution traitera.

- `preview()` : ce qui sera effacé ou anonymisé (rendez-vous passés et à venir, e-mails en file, liens personnels,
  historique, liste de blocage, critères d'annulations en masse) ;
- `extract()` : l'extrait des données d'une personne (droit d'accès, RGPD art. 15), en dictionnaire prêt pour la
  page lisible et pour le fichier JSON ;
- `counts_for_receipt()` : les nombres du reçu (jamais de donnée personnelle).
"""

import datetime as dt
from dataclasses import dataclass, field

from django.db.models import Count, Q

from administration.views_journal import event_label
from core import retention, timeutils
from core.models import (
    Booking,
    BookingEvent,
    BulkCancellation,
    DataAccessLog,
    FamilyRequest,
    OutboundEmail,
    PersonalLink,
    PersonalSlot,
    SecurityEvent,
    SiteSettings,
)
from core.services import priority
from notifications.services import (
    DIGEST_KIND,
    ERASURE_NOTICE_KIND,
    ERASURE_UPCOMING_STATUSES,
    blocked_address_entries,
    erasure_queryset,
)

PENDING = OutboundEmail.Status.PENDING


@dataclass
class Criterion:
    """Critère de recherche validé : une référence OU une adresse e-mail exacte."""

    reference: str = ""
    email: str = ""

    @property
    def search_by(self):
        return "reference" if self.reference else "email"

    def as_kwargs(self):
        return {"reference": self.reference or None, "email": self.email or None}


@dataclass
class Preview:
    criterion: Criterion
    bookings: list = field(default_factory=list)  # rendez-vous non anonymisés (Booking, professeur chargé)
    upcoming: list = field(default_factory=list)  # parmi eux, ceux encore à venir (seront annulés)
    pending_emails: list = field(default_factory=list)  # [(type d'e-mail, nombre)] en attente, liés aux rendez-vous
    sent_emails: int = 0  # e-mails déjà envoyés ou annulés liés aux rendez-vous (supprimés aussi)
    digests: int = 0  # récapitulatifs de professeur en attente (annulés : ils citent le nom de l'élève)
    links: int = 0  # liens personnels (supprimés)
    active_links: int = 0
    events: int = 0  # lignes d'historique (valeurs personnelles effacées)
    blocked: list = field(default_factory=list)  # entrées « adresse » de la liste de blocage (recherche par adresse)
    bulk_operations: int = 0  # annulations en masse dont un critère cite l'adresse (recherche par adresse)
    same_address: int = 0  # recherche par référence : AUTRES rendez-vous de la même adresse (non effacés)
    # Créneaux personnels de l'agenda de ces professeurs dont le titre ou la note contiennent le prénom ou le nom d'un
    # élève : l'effacement ne les touche pas (textes libres des agents), l'administrateur les vérifie (simple indice).
    personal_slots: list = field(default_factory=list)

    @property
    def found(self):
        return bool(self.bookings)

    @property
    def past(self):
        return [booking for booking in self.bookings if booking not in self.upcoming]

    @property
    def references(self):
        return [booking.reference for booking in self.bookings]

    @property
    def teachers_notified(self):
        """Vrai si un rendez-vous à venir CONFIRMÉ sera annulé : son professeur en est prévenu. Une réservation en
        attente ou une demande prioritaire n'a jamais été annoncée au professeur (erase_personal_data, `unverified`).
        """
        return any(booking.status not in Booking.AWAITING_STATUSES for booking in self.upcoming)

    @property
    def personal_slots_shown(self):
        return self.personal_slots[:PERSONAL_SLOTS_SHOWN]

    @property
    def more_personal_slots(self):
        """Vrai si d'autres créneaux personnels contiennent ces noms (liste coupée à PERSONAL_SLOTS_SHOWN)."""
        return len(self.personal_slots) > PERSONAL_SLOTS_SHOWN


def upcoming_of(bookings, now):
    # Même règle que erase_personal_data (même ensemble de statuts) : confirmé, en attente de confirmation par e-mail
    # (EF-27) ou demande prioritaire à confirmer, et pas encore terminé. Une réservation en attente oubliée ici ferait
    # refuser l'effacement à chaque essai ; une demande prioritaire oubliée serait annulée sans avoir été annoncée.
    return [b for b in bookings if b.status in ERASURE_UPCOMING_STATUSES and b.ends_at > now]


# Au-delà, la liste des créneaux personnels à vérifier est coupée (la page le dit) : un prénom courant peut en citer
# beaucoup, et la recherche n'est qu'un indice.
PERSONAL_SLOTS_SHOWN = 30
# Un prénom ou un nom plus court (« Al ») se retrouverait dans presque tous les textes.
NAME_MIN_LENGTH = 3


def personal_slots_citing(bookings):
    """Créneaux personnels de l'agenda des professeurs de ces rendez-vous dont le titre ou la note contiennent le
    prénom ou le nom d'un élève (sans tenir compte des majuscules).

    Le titre et la note sont des textes libres des agents (« Rendez-vous avec la maman de Léa ») : ni l'anonymisation
    ni l'effacement à la demande ne les modifient. La page de l'aperçu les signale, pour que l'administrateur les
    corrige ou les supprime AVANT l'effacement (après, le nom de l'élève n'est plus connu). Simple indice : un nom
    courant peut désigner quelqu'un d'autre, et une autre orthographe (sans accent) échappe à la recherche.
    """
    words = {
        word
        for booking in bookings
        for word in (booking.student_first_name.strip(), booking.student_last_name.strip())
        if len(word) >= NAME_MIN_LENGTH
    }
    if not words:
        return []
    matches = Q()
    for word in sorted(words):
        matches |= Q(title__icontains=word) | Q(note__icontains=word)
    teacher_ids = {booking.teacher_id for booking in bookings}
    return list(
        PersonalSlot.objects.filter(matches, teacher_id__in=teacher_ids)
        .select_related("teacher")
        .order_by("starts_at", "pk")[: PERSONAL_SLOTS_SHOWN + 1]
    )


def preview(criterion, now=None):
    """Ce que l'effacement traiterait maintenant (aucune modification)."""
    now = now or timeutils.now()
    bookings = list(
        erasure_queryset(**criterion.as_kwargs()).select_related("teacher").order_by("starts_at", "pk")
    )
    result = Preview(criterion=criterion, bookings=bookings, upcoming=upcoming_of(bookings, now))
    if not bookings:
        return result
    ids = [booking.pk for booking in bookings]
    emails = OutboundEmail.objects.filter(booking_id__in=ids)
    result.pending_emails = list(
        emails.filter(status=PENDING).order_by("kind").values_list("kind").annotate(total=Count("id"))
    )
    result.sent_emails = emails.exclude(status=PENDING).count()
    teacher_ids = {booking.teacher_id for booking in bookings}
    result.digests = OutboundEmail.objects.filter(
        kind=DIGEST_KIND,
        status=PENDING,
        dedupe_key__regex=r"^digest:(%s):" % "|".join(str(pk) for pk in sorted(teacher_ids)),
    ).count()
    links = PersonalLink.objects.filter(booking_id__in=ids)
    result.links = links.count()
    result.active_links = links.filter(revoked_at__isnull=True).count()
    result.events = BookingEvent.objects.filter(booking_id__in=ids).count()
    result.personal_slots = personal_slots_citing(bookings)
    if criterion.email:
        result.blocked = list(blocked_address_entries(criterion.email))
        line = BulkCancellation.EMAIL_CRITERION + criterion.email
        result.bulk_operations = BulkCancellation.objects.filter(criteria__contains=[line]).count()
    else:
        address = bookings[0].email
        result.same_address = (
            Booking.objects.filter(anonymized_at__isnull=True, email=address).exclude(pk__in=ids).count()
        )
    return result


def counts_for_receipt(report):
    """Nombres d'un effacement (notifications.services.PurgeReport) pour le reçu et le journal."""
    return {
        "bookings": report.bookings,
        "cancelled": report.cancelled,
        "notices": report.notices,
        "teacher_notices": report.teacher_notices,
        "events": report.events,
        "links": report.links,
        "family_emails": report.family_emails,
        "blocked_entries": report.blocked_entries,
        "bulk_criteria": report.bulk_criteria,
    }


# Libellés des nombres du reçu (dans l'ordre d'affichage).
RECEIPT_LABELS = [
    ("bookings", "Rendez-vous anonymisés"),
    ("cancelled", "Rendez-vous à venir annulés"),
    ("notices", "E-mails d'annulation envoyés à la famille"),
    ("teacher_notices", "E-mails d'annulation envoyés aux professeurs (sans nom d'élève)"),
    ("events", "Lignes d'historique expurgées"),
    ("links", "Liens personnels supprimés"),
    ("family_emails", "E-mails liés supprimés de la file"),
    ("blocked_entries", "Entrées retirées de la liste de blocage"),
    ("bulk_criteria", "Annulations en masse dont l'adresse a été effacée"),
    # Droit d'accès
    ("extract_bookings", "Rendez-vous figurant dans l'extrait"),
]


def receipt_lines(counts):
    return [(label, counts[key]) for key, label in RECEIPT_LABELS if key in counts]


# ---------------------------------------------------------------------------
# Droit d'accès (RGPD art. 15)
# ---------------------------------------------------------------------------


def _iso(value):
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return timeutils.to_local(value).isoformat(timespec="minutes")
    return value.isoformat()


# Libellés des rubriques de l'historique, pour la page lisible (le fichier JSON garde les noms techniques).
CHANGE_LABELS = {
    "teacher": "Professeur",
    "starts_at": "Début",
    "ends_at": "Fin",
    "student_last_name": "Nom de l'élève",
    "student_first_name": "Prénom de l'élève",
    "instrument": "Instrument",
    "class_name": "Classe",
    "email": "E-mail",
    "phone": "Téléphone",
    "motif": "Motif",
    "avant": "Avant",
    "après": "Après",
    "operation": "Annulation en masse n°",
    # Créneaux prioritaires (core/services/priority.py).
    "priority_answer": "Réponse à la question du créneau prioritaire",
    "remplace": "Remplace le rendez-vous",
    "remplacé_par": "Remplacé par le rendez-vous",
    "demande_non_aboutie": "Demande prioritaire non aboutie",
    "demande_prioritaire": "Demande prioritaire annulée avant sa confirmation",
}


def _answer_text(value):
    """Réponse à la question d'un créneau prioritaire en clair : « Oui », « Non », « Non renseignée ».

    Le fichier JSON garde la valeur enregistrée (« yes », « no ») ; la page lisible l'écrit comme le haut de l'extrait.
    Une modification ([ancienne, nouvelle]) s'écrit « Oui → Non ».
    """
    if isinstance(value, (list, tuple)):
        return " → ".join(_answer_text(item) for item in value)
    return priority.answer_label(value) if isinstance(value, str) else _change_text(value)


def _change_text(value):
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, dict):
        return " → ".join(_change_text(value[key]) for key in ("avant", "après") if key in value) or ", ".join(
            f"{CHANGE_LABELS.get(key, key)}\u00a0: {_change_text(item)}" for key, item in value.items()
        )
    if isinstance(value, list):
        return ", ".join(_change_text(item) for item in value)
    return "" if value is None else str(value)


def change_lines(changes):
    """Lignes « Libellé : valeur » d'une entrée d'historique (page lisible de l'extrait)."""
    if not isinstance(changes, dict):
        return [_change_text(changes)] if changes else []
    return [
        f"{CHANGE_LABELS.get(key, key)}\u00a0: "
        f"{_answer_text(value) if key == 'priority_answer' else _change_text(value)}"
        for key, value in changes.items()
    ]


def extract(criterion, request_number, now=None):
    """Toutes les données que l'application détient sur la personne désignée par le critère.

    Les rendez-vous déjà anonymisés n'y figurent pas. Le nom des agents qui sont intervenus ou qui ont consulté les
    coordonnées n'est pas donné : seulement la catégorie (famille, agent, système) ou le type d'accès et la date.
    """
    now = now or timeutils.now()
    site = SiteSettings.load()
    bookings = list(
        erasure_queryset(**criterion.as_kwargs()).select_related("teacher").order_by("starts_at", "pk")
    )
    ids = [booking.pk for booking in bookings]
    events = {}
    for event in BookingEvent.objects.filter(booking_id__in=ids).order_by("at", "pk"):
        events.setdefault(event.booking_id, []).append(
            {
                "date": _iso(event.at),
                "action": event.get_action_display(),
                "auteur": event.get_actor_type_display(),
                "valeurs": event.changes,
            }
        )
    addresses = sorted({booking.email for booking in bookings if booking.email})
    emails = OutboundEmail.objects.filter(booking_id__in=ids) | OutboundEmail.objects.filter(
        booking__isnull=True, to_address__in=addresses, kind=ERASURE_NOTICE_KIND
    )
    blocked = []
    for address in addresses:
        blocked += [
            {"valeur": entry.value, "motif": entry.reason, "date": _iso(entry.created_at)}
            for entry in blocked_address_entries(address)
        ]
    references = [booking.reference for booking in bookings]
    consulted = Q(pk__in=[])
    for reference in references:
        consulted |= Q(references__contains=[reference])
    consultations = [
        {"date": _iso(at), "type": DataAccessLog.Kind(kind).label}
        for at, kind in DataAccessLog.objects.filter(consulted).order_by("at", "pk").values_list("at", "kind")
    ]
    # Journal de sécurité : actions de la famille (réservation, confirmation, déplacement, annulation par le lien),
    # avec l'adresse IP gardée. Même sélection que l'effacement (notifications.services.erase_personal_data), qui vide
    # ces adresses IP : un événement sans compte d'agent rattaché à l'un de ces rendez-vous (audit rgpd-donnees#6).
    security_events = [
        {"date": _iso(at), "action": event_label(kind), "adresse_ip": ip or ""}
        for at, kind, ip in SecurityEvent.without_agent()
        .filter(detail__booking__in=ids)
        .order_by("at", "pk")
        .values_list("at", "kind", "ip")
    ]
    same_address = 0
    if criterion.reference and addresses:
        same_address = (
            Booking.objects.filter(anonymized_at__isnull=True, email__in=addresses).exclude(pk__in=ids).count()
        )
    return {
        "demande": {
            "numero": request_number,
            "etablissement": site.organization_name,
            "service": site.service_name,
            "produit_le": _iso(now),
            "recherche": "Référence de rendez-vous" if criterion.reference else "Adresse e-mail",
            # Recherche par référence : autres rendez-vous de la même adresse, NON compris dans cet extrait.
            "autres_rendez_vous_meme_adresse": same_address,
        },
        "rendez_vous": [
            {
                "reference": booking.reference,
                "professeur": booking.teacher.display_name,
                "debut": _iso(booking.starts_at),
                "fin": _iso(booking.ends_at),
                "statut": booking.display_status(now),
                "origine": booking.get_source_display(),
                "nom_eleve": booking.student_last_name,
                "prenom_eleve": booking.student_first_name,
                "instrument": booking.instrument,
                "classe": booking.class_name,
                "email": booking.email,
                "telephone": booking.phone,
                "cree_le": _iso(booking.created_at),
                "modifie_le": _iso(booking.updated_at),
                "annule_le": _iso(booking.cancelled_at),
                "motif_annulation": booking.cancellation_reason,
                # Confirmation par e-mail (EF-27) : échéance et date du clic de la famille (vides sinon).
                "a_confirmer_avant": _iso(booking.confirm_by),
                "confirme_le": _iso(booking.confirmed_at),
                # Créneau prioritaire : motif du créneau et réponse de la famille à la question (vides sinon).
                "creneau_prioritaire": booking.priority_reason,
                "reponse_question_prioritaire": priority.answer_label(booking.priority_answer)
                if booking.priority_reason
                else "",
                "historique": events.get(booking.pk, []),
            }
            for booking in bookings
        ],
        "emails": [
            {
                "objet": email.subject,
                "statut": email.get_status_display(),
                "cree_le": _iso(email.created_at),
                "envoye_le": _iso(email.sent_at),
            }
            for email in emails.distinct().order_by("created_at", "pk")
        ],
        "liens_personnels": [
            {
                "cree_le": _iso(link.created_at),
                "revoque_le": _iso(link.revoked_at),
                "utilise_le": _iso(link.last_used_at),
            }
            for link in PersonalLink.objects.filter(booking_id__in=ids).order_by("created_at", "pk")
        ],
        "liste_de_blocage": blocked,
        # Demandes envoyées depuis le lien personnel (copie, correction, effacement), sans le nom de l'agent.
        "demandes_de_la_famille": [
            {
                "demande": item.get_kind_display(),
                "recue_le": _iso(item.created_at),
                "precisions": item.message,
                "traitee_le": _iso(item.handled_at),
            }
            for item in FamilyRequest.objects.filter(booking_id__in=ids).order_by("created_at", "pk")
        ],
        # Consultations des coordonnées par les agents (journal des consultations), sans le nom de l'agent.
        "consultations": consultations,
        # Actions de la famille inscrites au journal de sécurité, avec l'adresse IP conservée.
        "journal_de_securite": security_events,
        "conservation": {
            "donnees_personnelles_mois": site.retention_months,
            "journal_des_consultations_mois": site.access_log_retention_months,
            "journal_de_securite_mois": site.log_retention_months,
            "sauvegardes_jours": retention.backup_days(),
        },
    }
