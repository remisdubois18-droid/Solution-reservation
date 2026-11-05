"""Préparation de l'affichage : une « ligne » par rendez-vous et l'historique lisible.

POURQUOI ce fichier : les gabarits ne reçoivent JAMAIS l'objet Booking brut.
Ils reçoivent une BookingRow, fabriquée ici, qui ne contient les coordonnées
(e-mail, téléphone) que si l'agent y a droit. Un gabarit ne peut donc pas les
afficher par erreur, même s'il est mal écrit ou modifié plus tard (EF-11).
"""

from dataclasses import dataclass, field

from core import timeutils
from staff.agenda import safe_color

NBSP = " "

CONTACT_FIELDS = ("email", "phone")
FIELD_LABELS = {
    "student_last_name": "Nom de l'élève",
    "student_first_name": "Prénom de l'élève",
    "instrument": "Instrument",
    "class_name": "Classe",
    "email": "E-mail",
    "phone": "Téléphone",
}
# Libellés d'un statut enregistré (la valeur « confirmed » remise après une présence = « À renseigner »).
ATTENDANCE_LABELS = {"confirmed": "À renseigner", "attended": "Honoré", "absent": "Absent"}
# Statut écrit dans la case de la vue Semaine, où la place manque (relecture 1 du constat ui-accessibilite#10) :
# « En attente de confirmation » y était coupé (« En attente de co… »). Le libellé complet reste dans l'info-bulle,
# le nom lu par les lecteurs d'écran, la vue Liste, la liste des réservations et le détail.
SHORT_STATUS_LABELS = {"pending": "En attente"}


@dataclass(frozen=True)
class BookingRow:
    """Ce que les gabarits ont le droit de savoir d'un rendez-vous."""

    pk: int
    reference: str
    student_name: str
    instrument: str
    class_name: str
    teacher_id: int
    teacher_name: str
    teacher_color: str
    starts_at: object
    ends_at: object
    duration: int
    status: str  # valeur enregistrée (confirmed, attended, absent, cancelled)
    status_key: str  # valeur affichée (confirmed, unrecorded, attended, absent, cancelled)
    status_label: str
    version: int
    source_label: str
    created_at: object
    cancellation_reason: str
    anonymized: bool
    can_manage: bool
    can_view_contacts: bool
    # Renseignés seulement si can_view_contacts : sinon ils restent vides et ne sont jamais lus.
    email: str = ""
    phone: str = ""

    @property
    def instrument_class(self):
        """« Violon · Cycle 1 » (ou « Violon » sans classe)."""
        return f"{self.instrument} · {self.class_name}" if self.class_name else self.instrument

    @property
    def short_status_label(self):
        """Statut écrit dans la case de la vue Semaine (« En attente » pour « En attente de confirmation »)."""
        return SHORT_STATUS_LABELS.get(self.status_key, self.status_label)

    @property
    def summary(self):
        """Phrase lue par les lecteurs d'écran pour un rendez-vous de l'agenda."""
        return (
            f"{timeutils.format_time(self.starts_at)} – {timeutils.format_time(self.ends_at)} · "
            f"{self.student_name} · {self.instrument_class} · {self.teacher_name} · {self.status_label}"
        )

    @property
    def is_future(self):
        return self.status_key == "confirmed"

    @property
    def is_editable(self):
        """Le rendez-vous peut encore être modifié (ni annulé, ni anonymisé)."""
        return self.status != "cancelled" and not self.anonymized


def make_row(booking, snapshot, now, with_contacts=False):
    """Fabrique la BookingRow d'un rendez-vous pour l'agent décrit par `snapshot`.

    `with_contacts=False` (agenda, par exemple) ne lit jamais les coordonnées, même
    si l'agent y a droit : elles ne servent qu'au détail et à la liste.
    """
    contacts_allowed = snapshot.can_view_contacts(booking)
    email = phone = ""
    if with_contacts and contacts_allowed:
        email, phone = booking.email, booking.phone
    return BookingRow(
        pk=booking.pk,
        reference=booking.reference,
        student_name=booking.student_name,
        instrument=booking.instrument,
        class_name=booking.class_name,
        teacher_id=booking.teacher_id,
        teacher_name=booking.teacher.display_name,
        teacher_color=safe_color(booking.teacher.color),
        starts_at=booking.starts_at,
        ends_at=booking.ends_at,
        duration=booking.duration,
        status=booking.status,
        status_key=booking.status_key(now),
        status_label=booking.display_status(now),
        version=booking.version,
        source_label=booking.get_source_display(),
        created_at=booking.created_at,
        cancellation_reason=booking.cancellation_reason,
        anonymized=booking.anonymized_at is not None,
        can_manage=snapshot.can_manage(booking),
        can_view_contacts=with_contacts and contacts_allowed,
        email=email,
        phone=phone,
    )


# ---------------------------------------------------------------------------
# Historique d'un rendez-vous
# ---------------------------------------------------------------------------


@dataclass
class HistoryItem:
    at: object
    who: str
    action: str
    lines: list = field(default_factory=list)


def _parse(value):
    return timeutils.parse_iso_datetime(value) if isinstance(value, str) else None


def _slot_text(data):
    """« Alice Martin, jeudi 15 octobre 2026, 14:00 – 14:30 »."""
    if not isinstance(data, dict):
        return ""
    parts = []
    if data.get("teacher"):
        parts.append(str(data["teacher"]))
    start, end = _parse(data.get("starts_at")), _parse(data.get("ends_at"))
    if start:
        text = f"{timeutils.format_day(timeutils.to_local(start).date())}, {timeutils.format_time(start)}"
        if end:
            text += f" – {timeutils.format_time(end)}"
        parts.append(text)
    return ", ".join(parts)


def _quoted(value):
    return f"«{NBSP}{value}{NBSP}»" if value else "(vide)"


def _lines_created(changes, show_contacts):
    lines = []
    slot = _slot_text(changes)
    if slot:
        lines.append(f"Rendez-vous{NBSP}: {slot}")
    name = f"{changes.get('student_first_name', '')} {changes.get('student_last_name', '')}".strip()
    if name:
        lines.append(f"Élève{NBSP}: {name}")
    for key in ("instrument", "class_name"):
        if changes.get(key):
            lines.append(f"{FIELD_LABELS[key]}{NBSP}: {changes[key]}")
    if show_contacts:
        for key in CONTACT_FIELDS:
            if changes.get(key):
                lines.append(f"{FIELD_LABELS[key]}{NBSP}: {changes[key]}")
    return lines


def _lines_updated(changes, show_contacts):
    lines = []
    for key, label in FIELD_LABELS.items():
        pair = changes.get(key)
        if not (isinstance(pair, (list, tuple)) and len(pair) == 2):
            continue
        if key in CONTACT_FIELDS and not show_contacts:
            # Les anciennes et nouvelles valeurs sont des coordonnées : on ne signale que la modification.
            lines.append(f"{label}{NBSP}: modifié (valeurs réservées aux agents habilités)")
        else:
            lines.append(f"{label}{NBSP}: {_quoted(pair[0])} → {_quoted(pair[1])}")
    return lines


def _lines_moved(changes):
    lines = []
    for key, label in (("avant", "Avant"), ("après", "Après")):
        text = _slot_text(changes.get(key))
        if text:
            lines.append(f"{label}{NBSP}: {text}")
    return lines


def _lines_attendance(changes):
    before = ATTENDANCE_LABELS.get(changes.get("avant"), "")
    after = ATTENDANCE_LABELS.get(changes.get("après"), "")
    return [f"{_quoted(before)} → {_quoted(after)}"] if before and after else []


def describe_event(event, show_contacts):
    """Met un BookingEvent en forme pour l'affichage.

    Les valeurs brutes (`event.changes`) ne sont jamais transmises au gabarit :
    seules des phrases sont fabriquées ici, et les coordonnées en sont retirées
    quand l'agent n'y a pas droit.
    """
    changes = event.changes if isinstance(event.changes, dict) else {}
    action = event.action
    if action == "created":
        lines = _lines_created(changes, show_contacts)
    elif action == "updated":
        lines = _lines_updated(changes, show_contacts)
    elif action == "moved":
        lines = _lines_moved(changes)
    elif action == "attendance":
        lines = _lines_attendance(changes)
    elif action == "cancelled":
        lines = [f"Motif{NBSP}: {changes['motif']}"] if changes.get("motif") else []
        if isinstance(changes.get("operation"), int):
            lines.append(f"Annulation en masse n°{changes['operation']}")
    else:
        lines = []
    # Compte de l'agent supprimé depuis : actor_label vaut « Prénom Nom (compte supprimé) » (accounts.services).
    return HistoryItem(at=event.at, who=event.actor_label or "Système", action=event.get_action_display(), lines=lines)


def history_items(events, show_contacts):
    """Historique du plus récent au plus ancien."""
    return [describe_event(event, show_contacts) for event in sorted(events, key=lambda e: (e.at, e.pk), reverse=True)]
