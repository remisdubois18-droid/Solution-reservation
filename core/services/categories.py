"""Catégories de l'agenda, couleur propre à un élément et rappels (version 0.6.0).

Demande du propriétaire :
- en ajoutant quelque chose dans l'agenda, on choisit une catégorie. « Libre » et « Personnel » existent toujours ; on
  peut en créer d'autres (« Réunion », « Examen blanc », « Concert »…) ;
- chaque professeur crée les siennes, pour son agenda (les agents qui gèrent son agenda aussi) ; l'administrateur crée
  des catégories COMMUNES à tous les agendas ;
- la couleur d'une catégorie est la même pour tous les agents, mais chacun peut la changer pour lui seul
  (« Personnaliser mon agenda », core.models.AgendaCategoryColor) ;
- on peut aussi donner une couleur à UN élément précis (rendez-vous, créneau personnel, ouverture, fermeture), qui
  remplace celle de sa catégorie ;
- gestion : créer, renommer, changer la couleur, supprimer. Un élément d'une catégorie supprimée retombe dans sa
  catégorie de base : rien n'est perdu (clé étrangère SET_NULL) ;
- rappels : chaque agent choisit, pour un élément, d'être prévenu dans son navigateur quelques minutes avant
  (core.models.AgendaReminder). Rien ne part par e-mail ni sur un téléphone.

Catégories de base : ce ne sont pas des lignes de la table, mais la catégorie d'un élément qui n'en a pas choisi
(BASE_NAMES). Elles ne se renomment ni ne se suppriment ; leur apparence est celle d'origine de l'agenda, que chaque
agent peut changer pour lui seul (couleurs « Créneau libre » et « Créneau personnel » de la page de réglage).

Droits (vérifiés ici ET par les vues, côté serveur) :
- une catégorie commune se crée, se modifie et se supprime par un administrateur seulement ;
- une catégorie d'un professeur, par un agent qui GÈRE cet agenda (core.permissions.managed_teacher_ids) ;
- un lecteur ne crée ni ne modifie rien.

Couleurs : toujours « #rrggbb » en minuscules, revérifiées ici avant d'être enregistrées ; elles n'arrivent dans les
pages que par une feuille de style servie (staff.categories.tints_css), jamais par un attribut « style » (CSP).
"""

import datetime as dt
import re
from dataclasses import dataclass

from django.db import IntegrityError, transaction
from django.db.models import Q

from core import permissions, timeutils
from core.francais import de
from core.models import (
    AgendaCategory,
    AgendaCategoryColor,
    AgendaReminder,
    AvailabilityException,
    Booking,
    PersonalSlot,
)

COLOR = re.compile(r"^#[0-9a-f]{6}$")
NAME_MAX_LENGTH = 40

# Sortes d'éléments de l'agenda qui ont une catégorie, une couleur et un rappel.
BOOKING = "booking"
PERSONAL = "personal"
OPENING = "opening"
CLOSURE = "closure"
KINDS = (BOOKING, PERSONAL, OPENING, CLOSURE)

# Catégorie de base de chaque sorte d'élément (choisie quand aucune autre ne l'est). « Libre » et « Personnel » sont
# celles que le propriétaire a nommées ; « Rendez-vous » et « Fermé » gardent l'apparence habituelle de ces cases.
BASE_NAMES = {
    BOOKING: "Rendez-vous",
    PERSONAL: "Personnel",
    OPENING: "Libre",
    CLOSURE: "Fermé",
}
# Ce que dit la page de gestion des catégories de base (elles ne se modifient pas).
BASE_DESCRIPTIONS = {
    OPENING: "Créneaux libres proposés aux familles (ouvertures). Apparence d'origine : bordure verte en tirets.",
    PERSONAL: "Créneaux personnels (réunion, note…). Apparence d'origine : bordure bleu ardoise, fond hachuré "
    "s'il bloque les réservations.",
}
# Noms réservés : une catégorie créée ne peut pas porter le nom d'une catégorie de base (on ne saurait plus laquelle
# est laquelle dans la liste).
RESERVED_NAMES = {name.casefold() for name in BASE_NAMES.values()}

# Délais de rappel proposés (minutes avant le début de l'élément) ; 0 : aucun rappel.
REMINDER_CHOICES = [(0, "Aucun rappel"), *AgendaReminder.MINUTES_CHOICES]
REMINDER_MINUTES = {minutes for minutes, _label in AgendaReminder.MINUTES_CHOICES}
# Les rappels lus par le navigateur : ceux des éléments qui commencent dans cette durée (le plus long délai, 1 jour,
# plus une marge pour le prochain passage du script).
REMINDER_WINDOW = dt.timedelta(hours=25)


class CategoryError(Exception):
    """Refus d'une écriture : `message` est affichable tel quel à l'agent."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


# ---------------------------------------------------------------------------
# Couleurs
# ---------------------------------------------------------------------------


def clean_color(value):
    """Couleur « #rrggbb » en minuscules, ou "" si elle est vide ou illisible (jamais d'autre texte)."""
    value = (value or "").strip().lower() if isinstance(value, str) else ""
    return value if COLOR.match(value) else ""


# ---------------------------------------------------------------------------
# Droits et choix proposés
# ---------------------------------------------------------------------------


def can_manage(user, category):
    """Vrai si l'agent peut renommer, recolorer ou supprimer cette catégorie."""
    if category.teacher_id is None:
        return permissions.is_admin(user)
    return category.teacher_id in permissions.managed_teacher_ids(user)


def can_create_common(user):
    return permissions.is_admin(user)


def for_teacher(teacher_id):
    """Catégories proposées pour un élément de l'agenda de ce professeur : communes, puis les siennes."""
    return list(
        AgendaCategory.objects.filter(Q(teacher__isnull=True) | Q(teacher_id=teacher_id)).order_by(
            "teacher_id", "name", "pk"
        )
    )


def for_teachers(teacher_ids):
    """Catégories communes et celles des professeurs donnés (formulaires où le professeur se choisit dans la page)."""
    return list(
        AgendaCategory.objects.filter(Q(teacher__isnull=True) | Q(teacher_id__in=list(teacher_ids)))
        .select_related("teacher")
        .order_by("teacher_id", "name", "pk")
    )


def visible_to(user):
    """Catégories que l'agent peut rencontrer dans son agenda : communes et celles des agendas qu'il voit."""
    return for_teachers(permissions.visible_teacher_ids(user))


def fits(category, teacher_id):
    """Vrai si cette catégorie peut être donnée à un élément de l'agenda de ce professeur (None : base)."""
    return category is None or category.teacher_id in (None, teacher_id)


def category_for(category_id, teacher_id):
    """La catégorie `category_id` si elle convient à cet agenda ; None pour la catégorie de base (id vide) ;
    CategoryError si elle n'existe plus ou appartient à un autre agenda (formulaire forgé ou périmé)."""
    if not category_id:
        return None
    category = AgendaCategory.objects.filter(pk=category_id).first()
    if category is None:
        raise CategoryError("Cette catégorie n'existe plus : choisissez-en une autre.")
    if not fits(category, teacher_id):
        raise CategoryError("Cette catégorie n'est pas proposée dans cet agenda : choisissez-en une autre.")
    return category


# ---------------------------------------------------------------------------
# Gestion des catégories
# ---------------------------------------------------------------------------


def clean_name(value):
    """Nom sur une seule ligne, espaces réduits."""
    return " ".join((value or "").split())


def _check_name(name, teacher_id, exclude_pk=None):
    if not name:
        raise CategoryError("Indiquez le nom de la catégorie.")
    if len(name) > NAME_MAX_LENGTH:
        raise CategoryError(f"Le nom est limité à {NAME_MAX_LENGTH} caractères.")
    if name.casefold() in RESERVED_NAMES:
        raise CategoryError(f"« {name} » existe déjà comme catégorie de base : choisissez un autre nom.")
    # Même nom qu'une catégorie commune ou qu'une catégorie du même agenda : la liste proposerait deux choix
    # identiques.
    same = AgendaCategory.objects.filter(name__iexact=name)
    if teacher_id is None:
        same = same.filter(teacher__isnull=True)
    else:
        same = same.filter(Q(teacher__isnull=True) | Q(teacher_id=teacher_id))
    if exclude_pk is not None:
        same = same.exclude(pk=exclude_pk)
    if same.exists():
        raise CategoryError(f"Une catégorie « {name} » existe déjà pour cet agenda : choisissez un autre nom.")


def create(*, name, color, teacher_id, user):
    """Crée une catégorie (commune si `teacher_id` est None). Droits revérifiés ici."""
    name, color = clean_name(name), clean_color(color)
    if teacher_id is None and not can_create_common(user):
        raise CategoryError("Seul un administrateur crée une catégorie commune à tous les agendas.")
    if teacher_id is not None and teacher_id not in permissions.managed_teacher_ids(user):
        raise CategoryError("Vous ne gérez pas cet agenda.")
    if not color:
        raise CategoryError("Choisissez une couleur.")
    _check_name(name, teacher_id)
    try:
        with transaction.atomic():
            return AgendaCategory.objects.create(
                teacher_id=teacher_id, name=name, color=color, created_by=user if getattr(user, "pk", None) else None
            )
    except IntegrityError as error:  # même nom enregistré au même moment par un collègue
        raise CategoryError("Une catégorie de ce nom existe déjà pour cet agenda : choisissez un autre nom.") from error


def update(category, *, name, color, user):
    """Renomme ou recolore une catégorie. Renvoie la liste des champs modifiés."""
    if not can_manage(user, category):
        raise CategoryError("Vous ne pouvez pas modifier cette catégorie.")
    name, color = clean_name(name), clean_color(color)
    if not color:
        raise CategoryError("Choisissez une couleur.")
    _check_name(name, category.teacher_id, exclude_pk=category.pk)
    fields = [field for field, value in (("name", name), ("color", color)) if getattr(category, field) != value]
    if not fields:
        return []
    category.name, category.color = name, color
    try:
        with transaction.atomic():
            category.save(update_fields=[*fields, "updated_at"])
    except IntegrityError as error:
        raise CategoryError("Une catégorie de ce nom existe déjà pour cet agenda : choisissez un autre nom.") from error
    return fields


def usage_counts(category_ids):
    """Nombre d'éléments de l'agenda rangés dans chaque catégorie : {id: nombre} (4 requêtes en tout)."""
    counts = dict.fromkeys(category_ids, 0)
    if not counts:
        return counts
    for model in (Booking, PersonalSlot, AvailabilityException):
        rows = model.objects.filter(category_id__in=counts).values_list("category_id", flat=True)
        for category_id in rows:
            counts[category_id] += 1
    return counts


def delete(category, *, user):
    """Supprime une catégorie. Ses éléments retombent dans leur catégorie de base (SET_NULL) : aucun élément n'est
    supprimé ni modifié autrement. Renvoie le nombre d'éléments concernés."""
    if not can_manage(user, category):
        raise CategoryError("Vous ne pouvez pas supprimer cette catégorie.")
    with transaction.atomic():
        count = usage_counts([category.pk])[category.pk]
        AgendaCategory.objects.filter(pk=category.pk).delete()
    return count


# ---------------------------------------------------------------------------
# Couleurs choisies par chaque agent
# ---------------------------------------------------------------------------


def agent_colors(user):
    """{id de catégorie: couleur} choisies par l'agent pour lui seul (une requête)."""
    if user is None or not getattr(user, "pk", None):
        return {}
    rows = AgendaCategoryColor.objects.filter(user_id=user.pk).values_list("category_id", "color")
    return {category_id: color for category_id, color in rows if COLOR.match(color or "")}


def save_agent_colors(user, colors, category_ids):
    """Enregistre les couleurs de l'agent pour les catégories `category_ids` montrées dans la page : `colors`
    {id: couleur} (absente ou vide : couleur commune). Les autres catégories ne sont pas touchées."""
    category_ids = set(category_ids)
    with transaction.atomic():
        AgendaCategoryColor.objects.filter(user=user, category_id__in=category_ids).delete()
        AgendaCategoryColor.objects.bulk_create(
            [
                AgendaCategoryColor(user=user, category_id=category_id, color=clean_color(colors.get(category_id)))
                for category_id in sorted(category_ids)
                if clean_color(colors.get(category_id))
            ]
        )


def resolved_color(category, agent_overrides):
    """Couleur d'une catégorie pour un agent : la sienne s'il en a choisi une, sinon la couleur commune."""
    if category is None:
        return ""
    return clean_color(agent_overrides.get(category.pk)) or clean_color(category.color)


# ---------------------------------------------------------------------------
# Rappels
# ---------------------------------------------------------------------------

TARGET_FIELDS = {BOOKING: "booking", PERSONAL: "personal_slot", OPENING: "exception", CLOSURE: "exception"}


def reminder_of(user, kind, item_id):
    """Délai du rappel de l'agent pour cet élément (minutes), 0 s'il n'en a pas."""
    if user is None or not getattr(user, "pk", None):
        return 0
    field = TARGET_FIELDS[kind]
    value = AgendaReminder.objects.filter(user_id=user.pk, **{f"{field}_id": item_id}).values_list("minutes", flat=True)
    return value.first() or 0


def set_reminder(user, kind, item_id, minutes):
    """Rappel de l'agent pour cet élément : `minutes` parmi REMINDER_MINUTES, 0 (ou toute autre valeur) : aucun.
    Renvoie le délai enregistré."""
    field = TARGET_FIELDS[kind]
    target = {f"{field}_id": item_id}
    with transaction.atomic():
        AgendaReminder.objects.filter(user=user, **target).delete()
        if minutes in REMINDER_MINUTES:
            AgendaReminder.objects.create(user=user, minutes=minutes, **target)
            return minutes
    return 0


def reminder_label(minutes):
    return dict(REMINDER_CHOICES).get(minutes, "Aucun rappel")


@dataclass(frozen=True)
class DueReminder:
    """Rappel à montrer dans le navigateur de l'agent : `alert_at` (début moins le délai), `starts_at`, et ce que
    l'alerte dit (`text`), sans coordonnées."""

    key: str
    kind: str
    item_id: int
    teacher_id: int
    starts_at: dt.datetime
    alert_at: dt.datetime
    minutes: int
    text: str


def _when(starts_at, now):
    """« aujourd'hui à 14:00 », « demain à 09:30 », « jeudi 12 novembre à 14:00 »."""
    day = timeutils.to_local(starts_at).date()
    today = timeutils.local_today(now)
    hour = timeutils.format_time(starts_at)
    if day == today:
        return f"aujourd'hui à {hour}"
    if day == today + dt.timedelta(days=1):
        return f"demain à {hour}"
    return f"{timeutils.format_day(day)} à {hour}"


def due_reminders(user, now=None, visible_ids=None):
    """Rappels de l'agent pour les éléments qui commencent dans les 25 heures, dans les agendas qu'il voit ENCORE
    (droits relus à chaque appel). Un rendez-vous annulé ou une demande prioritaire n'en donnent pas."""
    now = now or timeutils.now()
    if visible_ids is None:
        visible_ids = permissions.visible_teacher_ids(user)
    if not visible_ids:
        return []
    until = now + REMINDER_WINDOW
    reminders = (
        AgendaReminder.objects.filter(user_id=user.pk)
        .filter(
            Q(booking__starts_at__gt=now, booking__starts_at__lte=until, booking__teacher_id__in=visible_ids)
            | Q(
                personal_slot__starts_at__gt=now,
                personal_slot__starts_at__lte=until,
                personal_slot__teacher_id__in=visible_ids,
            )
            | Q(exception__starts_at__gt=now, exception__starts_at__lte=until, exception__teacher_id__in=visible_ids)
        )
        .select_related("booking__teacher", "personal_slot__teacher", "exception__teacher")
    )
    due = []
    for reminder in reminders:
        if reminder.booking_id:
            booking = reminder.booking
            if booking.status not in Booking.UPCOMING_STATUSES:
                continue
            kind, item, what = BOOKING, booking, f"rendez-vous {de(booking.student_name)}"
        elif reminder.personal_slot_id:
            kind, item = PERSONAL, reminder.personal_slot
            what = f"« {item.title} »"
        else:
            item = reminder.exception
            if item.kind == AvailabilityException.Kind.OPEN:
                kind, what = OPENING, "ouverture"
            else:
                kind, what = CLOSURE, "fermeture"
        teacher = item.teacher.display_name
        due.append(
            DueReminder(
                key=f"{kind}-{item.pk}-{reminder.minutes}-{int(item.starts_at.timestamp())}",
                kind=kind,
                item_id=item.pk,
                teacher_id=item.teacher_id,
                starts_at=item.starts_at,
                alert_at=item.starts_at - dt.timedelta(minutes=reminder.minutes),
                minutes=reminder.minutes,
                text=f"Rappel : {what}, {_when(item.starts_at, now)} ({teacher}).",
            )
        )
    due.sort(key=lambda entry: (entry.alert_at, entry.key))
    return due


def set_exception_look(item_id, *, category_id, color):
    """Catégorie et couleur propre d'une ouverture ou d'une fermeture (présentation de l'agenda seulement : rien ne
    change pour les familles). Renvoie (élément, champs modifiés) ; None si l'élément n'existe plus."""
    with transaction.atomic():
        item = AvailabilityException.objects.select_for_update().filter(pk=item_id).first()
        if item is None:
            return None, []
        category = category_for(category_id, item.teacher_id)
        color = clean_color(color)
        fields = []
        if item.category_id != (category.pk if category else None):
            item.category = category
            fields.append("category")
        if item.color != color:
            item.color = color
            fields.append("color")
        if fields:
            item.save(update_fields=fields)
    return item, fields
