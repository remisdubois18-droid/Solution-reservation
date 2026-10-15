"""Liste blanche des regroupements (« dimensions ») et des libellés associés.

SÉCURITÉ : le générateur de rapports ne reçoit JAMAIS un nom de champ ni une expression de la part de
l'utilisateur. Il reçoit seulement une clé (« month », « teacher »…) qui doit figurer dans le
dictionnaire DIMENSIONS ci-dessous ; l'expression de base de données est celle écrite ici, dans le code.
Toute autre valeur est refusée avant d'arriver à la base de données.
"""

import datetime as dt
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass

from django.db.models import Case, CharField, F, Q, Value, When
from django.db.models.functions import TruncDate, TruncMonth, TruncWeek

from core import timeutils
from core.models import Booking

# Libellé du statut « passé sans présence saisie » (n'existe pas en base : il se déduit de la date).
UNRECORDED = "unrecorded"

# Ordre d'affichage des statuts, du plus proche au plus lointain du cycle de vie d'un rendez-vous.
STATUS_ORDER = ["confirmed", UNRECORDED, "attended", "absent", "cancelled"]
STATUS_LABELS = {
    "confirmed": "À venir",
    UNRECORDED: "À renseigner",
    "attended": "Honoré",
    "absent": "Absent",
    "cancelled": "Annulé",
}

NO_VALUE = {"instrument": "Non précisé", "class": "Non précisée", "teacher": "Professeur inconnu"}


@dataclass(frozen=True)
class Dimension:
    key: str
    label: str
    is_time: bool
    # Fonction qui reçoit l'instant « maintenant » et renvoie l'expression ORM du regroupement.
    expression: Callable


def _status_expression(now):
    """Statut d'affichage calculé en base : un rendez-vous confirmé et commencé devient « à renseigner »."""
    return Case(
        When(Q(status=Booking.Status.CONFIRMED, starts_at__lte=now), then=Value(UNRECORDED)),
        default=F("status"),
        output_field=CharField(),
    )


# Heure de Paris partout : un rendez-vous à 23 h 30 appartient au jour de Paris, pas au jour UTC.
DIMENSIONS = {
    "day": Dimension("day", "Jour", True, lambda now: TruncDate("starts_at", tzinfo=timeutils.PARIS)),
    # date_trunc('week') de PostgreSQL commence le lundi : c'est la semaine ISO.
    "week": Dimension("week", "Semaine", True, lambda now: TruncWeek("starts_at", tzinfo=timeutils.PARIS)),
    "month": Dimension("month", "Mois", True, lambda now: TruncMonth("starts_at", tzinfo=timeutils.PARIS)),
    "teacher": Dimension("teacher", "Professeur", False, lambda now: F("teacher_id")),
    "instrument": Dimension("instrument", "Instrument", False, lambda now: F("instrument")),
    "class": Dimension("class", "Classe", False, lambda now: F("class_name")),
    "status": Dimension("status", "Statut", False, _status_expression),
    "source": Dimension("source", "Origine de la réservation", False, lambda now: F("source")),
}


def collation_key(text):
    """Clé de tri alphabétique à la française : sans tenir compte des majuscules ni des accents (É après D, avant F)."""
    decomposed = unicodedata.normalize("NFKD", str(text))
    return "".join(char for char in decomposed if not unicodedata.combining(char)).casefold()


def normalize_date(value):
    """Les regroupements par semaine ou par mois reviennent de la base en datetime : on garde la date de Paris."""
    if isinstance(value, dt.datetime):
        return timeutils.to_local(value).date() if value.tzinfo else value.date()
    return value


def week_label(monday):
    """« Semaine 42 (du 12/10/2026 au 18/10/2026) » : semaine ISO, du lundi au dimanche."""
    sunday = monday + dt.timedelta(days=6)
    return f"Semaine {monday.isocalendar().week} (du {monday:%d/%m/%Y} au {sunday:%d/%m/%Y})"


def month_label(first_of_month):
    """« octobre 2026 »."""
    return f"{timeutils.MONTH_NAMES[first_of_month.month - 1]} {first_of_month.year}"


def label_of(key, raw, teacher_names):
    """Texte affiché pour la valeur `raw` d'une dimension. `teacher_names` : {identifiant: nom}."""
    if key == "day":
        return raw  # une date : le tableau la met en forme (DAY)
    if key == "week":
        return week_label(raw)
    if key == "month":
        return month_label(raw)
    if key == "teacher":
        return teacher_names.get(raw, NO_VALUE["teacher"])
    if key == "status":
        return STATUS_LABELS.get(raw, str(raw))
    if key == "source":
        return dict(Booking.Source.choices).get(raw, str(raw))
    if key in ("instrument", "class"):
        return raw if raw else NO_VALUE[key]
    return str(raw)


def sort_key_of(key, raw, label):
    """Clé de tri « naturelle » : chronologique pour le temps, ordre du cycle pour le statut, alphabétique sinon."""
    if key in ("day", "week", "month"):
        return (0, raw.toordinal() if raw else 0, "")
    if key == "status":
        return (0, STATUS_ORDER.index(raw) if raw in STATUS_ORDER else len(STATUS_ORDER), "")
    return (1, 0, collation_key(label))
