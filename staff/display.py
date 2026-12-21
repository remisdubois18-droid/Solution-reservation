"""Préparation de l'affichage : une « ligne » par rendez-vous et l'historique lisible.

POURQUOI ce fichier : les gabarits ne reçoivent JAMAIS l'objet Booking brut.
Ils reçoivent une BookingRow, fabriquée ici, qui ne contient les coordonnées
(e-mail, téléphone) que si l'agent y a droit. Un gabarit ne peut donc pas les
afficher par erreur, même s'il est mal écrit ou modifié plus tard (EF-11).
"""

import datetime as dt
from dataclasses import dataclass, field

from core import timeutils
from core.services import booking as booking_rules
from core.services import priority as priority_rules
from staff.agenda import safe_color

NBSP = " "

CONTACT_FIELDS = ("email", "phone")
FIELD_LABELS = {
    "student_last_name": "Nom de l'élève",
    "student_first_name": "Prénom de l'élève",
    "instrument": "Instrument",
    # La classe n'est plus demandée ; le libellé reste pour l'historique des anciens rendez-vous.
    "class_name": "Classe",
    "email": "E-mail",
    "phone": "Téléphone",
    "priority_answer": "Réponse à la question du créneau prioritaire",
}
# Valeurs de la réponse à la question d'un créneau prioritaire, écrites en clair dans l'historique.
ANSWER_LABELS = {"yes": "Oui", "no": "Non", "": "non renseignée"}
# Libellés d'un statut enregistré (la valeur « confirmed » remise après une présence = « À renseigner »).
ATTENDANCE_LABELS = {"confirmed": "À renseigner", "attended": "Honoré", "absent": "Absent"}
# Statut écrit dans la case de la vue Semaine, où la place manque (relecture 1 du constat ui-accessibilite#10) :
# « En attente de confirmation » y était coupé (« En attente de co… »). Le libellé complet reste dans l'info-bulle,
# le nom lu par les lecteurs d'écran, la vue Liste, la liste des réservations et le détail.
SHORT_STATUS_LABELS = {"pending": "En attente", "claim": "Demande prioritaire"}
# Icône du statut, écrite dans la case de l'agenda à la place du mot quand l'agent a choisi de ne pas afficher le statut
# (« Personnaliser mon agenda », staff/affichage.py) : une forme par statut, expliquée par la légende, pour que le
# statut ne se reconnaisse jamais à la seule couleur. Le mot reste dans l'info-bulle, le nom lu et le détail.
STATUS_ICONS = {
    "confirmed": "clock",
    "pending": "mail",
    "unrecorded": "question",  # pas le crayon : c'est déjà celui d'un créneau personnel « Note »
    "attended": "check",
    "absent": "close",
    "cancelled": "calendar-x",  # pas le cercle barré : c'est déjà celui des heures « Fermé »
    "claim": "star",
}


@dataclass(frozen=True)
class BookingRow:
    """Ce que les gabarits ont le droit de savoir d'un rendez-vous."""

    pk: int
    reference: str
    student_name: str
    instrument: str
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
    # Créneau prioritaire (core/services/priority.py) : motif, question, réponse, et date limite si le rendez-vous
    # « Non » peut encore être remplacé par un élève prioritaire. Vides pour un créneau ordinaire.
    priority_reason: str = ""
    priority_question: str = ""
    priority_answer: str = ""
    priority_answer_label: str = ""
    replaceable_until: object = None
    # Rendez-vous remplacé : référence de celui qui a pris sa place.
    replaced_by_reference: str = ""
    # Nom du professeur dans le texte lu de la case : seulement quand l'agenda superpose plusieurs professeurs (dans
    # l'agenda d'un seul professeur, il serait répété sur chaque case).
    show_teacher: bool = True
    # Catégorie et couleur propre dans l'agenda (version 0.6.0, core/services/categories.py) : nom et couleur commune
    # de la catégorie (vides : catégorie de base), couleur propre à l'élément (vide : celle de la catégorie). La
    # couleur réellement montrée à l'agent se calcule dans staff.affichage.AgendaLook.tint (sa propre couleur de la
    # catégorie passe avant la couleur commune).
    category_id: int | None = None
    category_name: str = ""
    category_color: str = ""
    own_color: str = ""

    # Les cases de l'agenda mêlent rendez-vous, créneaux libres (FreeSlotRow), créneaux personnels (PersonalSlotRow)
    # et fermetures (ClosureRow).
    is_free_slot = False
    is_personal = False
    is_closure = False

    @property
    def is_priority(self):
        return bool(self.priority_reason)

    @property
    def priority_mark(self):
        """« Prioritaire · Non » : texte court écrit dans la case de l'agenda et la liste des réservations."""
        if not self.is_priority:
            return ""
        return f"Prioritaire · {self.priority_answer_label}"

    @property
    def replaceable_label(self):
        """« Remplaçable jusqu'au jeudi 12 novembre 2026 à 14:00 » (vide si le rendez-vous n'est pas remplaçable)."""
        if self.replaceable_until is None:
            return ""
        return f"Remplaçable jusqu'au {priority_rules.deadline_text(self.replaceable_until)}"

    @property
    def replaceable_short(self):
        """« jusqu'au 09/11 10:30 » : date limite écrite dans la case de la vue Semaine, où la place manque.

        Elle suit la ligne « Prioritaire · Non · remplaçable » (staff/agenda.html).
        """
        if self.replaceable_until is None:
            return ""
        return f"jusqu'au {priority_rules.short_deadline_text(self.replaceable_until)}"

    @property
    def short_status_label(self):
        """Statut écrit dans la case de la vue Semaine (« En attente » pour « En attente de confirmation »)."""
        return SHORT_STATUS_LABELS.get(self.status_key, self.status_label)

    @property
    def status_icon(self):
        """Icône du statut (STATUS_ICONS), quand le mot n'est pas écrit dans la case."""
        return STATUS_ICONS.get(self.status_key, "info")

    @property
    def case_kind(self):
        """Sorte de case pour les couleurs choisies par l'agent (staff/affichage.py) : le statut affiché."""
        return self.status_key

    @property
    def summary(self):
        """Phrase lue par les lecteurs d'écran pour un rendez-vous de l'agenda."""
        teacher = f" · {self.teacher_name}" if self.show_teacher else ""
        text = (
            f"{timeutils.format_time(self.starts_at)} – {timeutils.format_time(self.ends_at)} · "
            f"{self.student_name} · {self.instrument}{teacher} · {self.status_label}"
        )
        text += category_suffix(self)
        if self.is_priority:
            text += f" · créneau prioritaire, réponse{NBSP}: {self.priority_answer_label.lower()}"
            if self.replaceable_until is not None:
                # Les mots écrits dans la case (« remplaçable », « jusqu'au 09/11 14:30 ») sont repris tels quels, pour
                # la commande vocale ; la date complète suit.
                full = priority_rules.deadline_text(self.replaceable_until)
                text += f", remplaçable {self.replaceable_short} ({full})"
        return text

    @property
    def case_details(self):
        """Précisions lues APRÈS le texte visible d'une case de l'agenda (audit du 21 décembre 2026, constat ACC-02).

        Le nom lu de la case est son texte visible, dans le même ordre (commande vocale : l'agent dit ce qu'il voit),
        suivi de ces précisions, absentes ou abrégées dans la case : statut complet, réponse et date limite d'un
        créneau prioritaire. Les informations que l'agent a masquées sont ajoutées par le gabarit."""
        text = f"statut{NBSP}: {self.status_label.lower()}"
        if self.is_priority:
            text += f", créneau prioritaire, réponse{NBSP}: {self.priority_answer_label.lower()}"
            if self.replaceable_until is not None:
                text += f", {self.replaceable_label.lower()}"
        return text

    @property
    def is_future(self):
        return self.status_key == "confirmed"

    @property
    def is_editable(self):
        """Le rendez-vous peut encore être modifié (ni annulé, ni anonymisé)."""
        return self.status != "cancelled" and not self.anonymized


@dataclass(frozen=True)
class FreeSlotRow:
    """Créneau libre proposé aux familles, montré dans l'agenda des agents.

    - Créneau ordinaire (`reason` vide) : mention « Libre », bordure en tirets verte, fond clair ;
    - créneau prioritaire (`reason` : « élèves qui préparent un examen ») : mention « Prioritaire · libre », étoile,
      bordure en tirets ambre et motif rayé.
    Jamais la couleur seule : le texte dit toujours de quoi il s'agit.
    `actions_url` : fenêtre (ou page) des actions possibles sur ce créneau, pour un agent qui gère ce professeur ;
    `create_url` : saisie directe d'un rendez-vous sur ce créneau, aussi pour un agent qui consulte l'agenda sans le
    gérer (version 0.7.0-rc3) ; `actions_url` reste vide pour lui.
    """

    teacher_id: int
    teacher_name: str
    teacher_color: str
    starts_at: object
    ends_at: object
    reason: str
    create_url: str = ""
    actions_url: str = ""
    show_teacher: bool = True
    # Ouverture ponctuelle d'où vient le créneau (None : horaires habituels) : sa catégorie et sa couleur colorent le
    # créneau. Son début et sa fin : glisser le créneau déplace toute l'ouverture, tirer le bas de son dernier
    # créneau l'allonge (staff/static/staff/agenda.js, staff/agenda_moves.py).
    opening_id: int | None = None
    opening_starts_at: object = None
    opening_ends_at: object = None
    # Catégorie et couleur propre dans l'agenda (version 0.6.0, core/services/categories.py) : nom et couleur commune
    # de la catégorie (vides : catégorie de base), couleur propre à l'élément (vide : celle de la catégorie). La
    # couleur réellement montrée à l'agent se calcule dans staff.affichage.AgendaLook.tint (sa propre couleur de la
    # catégorie passe avant la couleur commune).
    category_id: int | None = None
    category_name: str = ""
    category_color: str = ""
    own_color: str = ""

    is_free_slot = True
    is_personal = False
    is_closure = False
    is_free_range = False

    @property
    def is_priority(self):
        return bool(self.reason)

    @property
    def case_kind(self):
        return "priority" if self.is_priority else "free"

    @property
    def link_url(self):
        """Adresse ouverte par la case : les actions possibles, sinon la saisie directe."""
        return self.actions_url or self.create_url

    @property
    def summary(self):
        teacher = f" · {self.teacher_name}" if self.show_teacher else ""
        period = f"{timeutils.format_time(self.starts_at)} – {timeutils.format_time(self.ends_at)}"
        category = category_suffix(self)
        if self.is_priority:
            return f"{period} · créneau prioritaire libre, proposé en priorité aux {self.reason}{category}{teacher}"
        return f"{period} · créneau libre, proposé aux familles{category}{teacher}"

    @property
    def case_details(self):
        """Précisions lues après le texte visible de la case (voir BookingRow.case_details)."""
        if self.is_priority:
            return f"créneau prioritaire libre, proposé en priorité aux {self.reason}"
        return "créneau libre, proposé aux familles"


@dataclass(frozen=True)
class FreeRange:
    """Créneaux libres consécutifs regroupés sur une ligne de la vue Liste (« 6 créneaux libres de 14:00 à 17:00 »).

    Sur téléphone, une ligne par créneau rendait la liste interminable. `actions_url` : actions sur le premier
    créneau (le choix d'une autre heure y reste possible) pour qui gère l'agenda ; pour qui le consulte seulement
    (version 0.7.0-rc3), saisie d'un rendez-vous sur ce créneau, ouverte comme une page (`opens_dialog` faux).
    """

    teacher_id: int
    teacher_name: str
    starts_at: object
    ends_at: object
    reason: str
    count: int
    actions_url: str = ""
    opens_dialog: bool = True
    show_teacher: bool = True
    opening_id: int | None = None
    # Catégorie et couleur propre dans l'agenda (version 0.6.0, core/services/categories.py) : nom et couleur commune
    # de la catégorie (vides : catégorie de base), couleur propre à l'élément (vide : celle de la catégorie). La
    # couleur réellement montrée à l'agent se calcule dans staff.affichage.AgendaLook.tint (sa propre couleur de la
    # catégorie passe avant la couleur commune).
    category_id: int | None = None
    category_name: str = ""
    category_color: str = ""
    own_color: str = ""

    is_free_slot = True
    is_personal = False
    is_closure = False
    is_free_range = True

    @property
    def is_priority(self):
        return bool(self.reason)

    @property
    def case_kind(self):
        return "priority" if self.is_priority else "free"

    @property
    def count_label(self):
        """« 1 créneau libre », « 6 créneaux libres », « 2 créneaux prioritaires libres »."""
        if self.count == 1:
            return f"1{NBSP}créneau prioritaire libre" if self.is_priority else f"1{NBSP}créneau libre"
        kind = "créneaux prioritaires libres" if self.is_priority else "créneaux libres"
        return f"{self.count}{NBSP}{kind}"

    @property
    def summary(self):
        teacher = f" · {self.teacher_name}" if self.show_teacher else ""
        text = (
            f"{self.count_label}, de {timeutils.format_time(self.starts_at)} à {timeutils.format_time(self.ends_at)}"
        )
        if self.is_priority:
            offered = "proposés" if self.count > 1 else "proposé"
            text += f", {offered} en priorité aux {self.reason}"
        return text + category_suffix(self) + teacher


def day_entries(rows):
    """Lignes de la vue Liste d'un jour (staff.agenda.DayColumn.rows : y compris les créneaux libres et les heures
    fermées en dehors des heures choisies par l'agent, que la grille ne dessine pas), dans l'ordre des INSTANTS (UTC).

    La grille range les cases par heure affichée ; la nuit du passage à l'heure d'hiver, « 02:30 (+02:00) » viendrait
    après « 02:00 (+01:00) » et couperait les créneaux libres consécutifs en plusieurs lignes dans le désordre.
    """
    return list_entries(sorted(rows, key=lambda row: row.starts_at.astimezone(dt.timezone.utc)))


def list_entries(rows):
    """Lignes de la vue Liste d'un jour : les créneaux libres consécutifs d'un même professeur (et de même nature,
    ordinaires ou prioritaires) sont regroupés en une FreeRange ; les autres lignes restent telles quelles."""
    entries = []
    pending = []

    def flush():
        if not pending:
            return
        first, last = pending[0], pending[-1]
        entries.append(
            FreeRange(
                teacher_id=first.teacher_id,
                teacher_name=first.teacher_name,
                starts_at=first.starts_at,
                ends_at=last.ends_at,
                reason=first.reason,
                count=len(pending),
                actions_url=first.link_url,
                opens_dialog=bool(getattr(first, "actions_url", first.link_url)),
                show_teacher=first.show_teacher,
                opening_id=getattr(first, "opening_id", None),
                **look_values(first),
            )
        )
        pending.clear()

    for row in rows:
        if getattr(row, "is_free_slot", False) and not getattr(row, "is_free_range", False):
            previous = pending[-1] if pending else None
            # Instants comparés en UTC : entre deux heures de Paris, Python compare l'heure affichée, fausse dans
            # l'heure répétée d'octobre.
            if previous is not None and not (
                previous.teacher_id == row.teacher_id
                and previous.reason == row.reason
                and look_values(previous) == look_values(row)
                and previous.ends_at.astimezone(dt.timezone.utc) == row.starts_at.astimezone(dt.timezone.utc)
            ):
                flush()
            pending.append(row)
            continue
        flush()
        entries.append(row)
    flush()
    return entries


@dataclass(frozen=True)
class ClosureRow:
    """Heures habituelles fermées un jour donné (fermeture : absence, vacances, créneau fermé depuis l'agenda).

    Seule la partie de la fermeture qui tombe dans les horaires du professeur (horaires habituels et ouvertures) est
    dessinée : une fermeture d'une semaine ne remplit pas la grille de minuit à minuit. Mention « Fermé » avec une
    icône, fond hachuré gris : jamais la couleur seule. `closure_starts_at` / `closure_ends_at` : la fermeture entière.
    `actions_url` : actions possibles (rouvrir ce créneau, supprimer la fermeture…), vide en lecture seule.
    """

    pk: int
    teacher_id: int
    teacher_name: str
    teacher_color: str
    starts_at: object
    ends_at: object
    closure_starts_at: object
    closure_ends_at: object
    reason: str
    actions_url: str = ""
    show_teacher: bool = True
    # Catégorie et couleur propre dans l'agenda (version 0.6.0, core/services/categories.py) : nom et couleur commune
    # de la catégorie (vides : catégorie de base), couleur propre à l'élément (vide : celle de la catégorie). La
    # couleur réellement montrée à l'agent se calcule dans staff.affichage.AgendaLook.tint (sa propre couleur de la
    # catégorie passe avant la couleur commune).
    category_id: int | None = None
    category_name: str = ""
    category_color: str = ""
    own_color: str = ""

    is_free_slot = False
    is_personal = False
    is_closure = True
    is_free_range = False
    case_kind = "closure"

    @property
    def summary(self):
        teacher = f" · {self.teacher_name}" if self.show_teacher else ""
        reason = f", motif{NBSP}: {self.reason}" if self.reason else ""
        return (
            f"{timeutils.format_time(self.starts_at)} – {timeutils.format_time(self.ends_at)} · fermé, aucun créneau "
            f"proposé aux familles{reason}{category_suffix(self)}{teacher}"
        )

    @property
    def case_details(self):
        """Précisions lues après le texte visible de la case (voir BookingRow.case_details)."""
        return "aucun créneau proposé aux familles"


@dataclass(frozen=True)
class PersonalSlotRow:
    """Créneau personnel de l'agenda (core.models.PersonalSlot), tel que les agents qui voient cet agenda le lisent.

    Il se reconnaît par le TEXTE (« Personnel », puis « bloque les réservations » ou « note ») : la couleur et le motif
    ne font que l'appuyer. `can_manage` : l'agent peut le modifier et le supprimer (il gère cet agenda).
    """

    pk: int
    teacher_id: int
    teacher_name: str
    teacher_color: str
    starts_at: object
    ends_at: object
    title: str
    note: str
    blocks: bool
    can_manage: bool
    author: str = ""
    created_at: object = None
    updated_at: object = None
    show_teacher: bool = True
    # Catégorie et couleur propre dans l'agenda (version 0.6.0, core/services/categories.py) : nom et couleur commune
    # de la catégorie (vides : catégorie de base), couleur propre à l'élément (vide : celle de la catégorie). La
    # couleur réellement montrée à l'agent se calcule dans staff.affichage.AgendaLook.tint (sa propre couleur de la
    # catégorie passe avant la couleur commune).
    category_id: int | None = None
    category_name: str = ""
    category_color: str = ""
    own_color: str = ""

    is_free_slot = False
    is_personal = True
    is_closure = False
    is_free_range = False
    case_kind = "personal"

    @property
    def mark(self):
        """Mention du détail (« Personnel · bloqué » ou « Personnel · note »)."""
        return "Personnel · bloqué" if self.blocks else "Personnel · note"

    @property
    def short_mark(self):
        """Mention écrite sur la première ligne de la case de l'agenda, où la place manque : « Bloqué » ou « Note »
        (la case dit aussi « Personnel » sur une ligne suivante, quand elle est assez haute)."""
        return "Bloqué" if self.blocks else "Note"

    @property
    def blocking_label(self):
        """Phrase complète sur le blocage, pour le détail et la vue Liste."""
        if self.blocks:
            return "Bloque les réservations\u00a0: ces heures ne sont pas proposées aux familles."
        return "Simple note\u00a0: les familles peuvent réserver ces heures."

    @property
    def duration(self):
        utc = dt.timezone.utc
        return int((self.ends_at.astimezone(utc) - self.starts_at.astimezone(utc)).total_seconds() // 60)

    @property
    def summary(self):
        """Phrase lue par les lecteurs d'écran (et info-bulle) pour la case de l'agenda."""
        # Le mot écrit dans la case (« Bloqué », « Note ») figure dans le nom lu, pour la commande vocale.
        blocking = "bloqué (bloque les réservations)" if self.blocks else "note (simple note, réservations possibles)"
        teacher = f" · {self.teacher_name}" if self.show_teacher else ""
        return (
            f"{timeutils.format_time(self.starts_at)} – {timeutils.format_time(self.ends_at)} · créneau personnel "
            f"«{NBSP}{self.title}{NBSP}» · {blocking}{category_suffix(self)}{teacher}"
        )

    @property
    def case_details(self):
        """Précisions lues après le texte visible de la case (voir BookingRow.case_details)."""
        if self.blocks:
            return "créneau personnel, bloque les réservations"
        return "créneau personnel, simple note, réservations possibles"


# ---------------------------------------------------------------------------
# Catégorie et couleur des cases (version 0.6.0)
# ---------------------------------------------------------------------------


def look_values(item):
    """Champs « catégorie et couleur » d'une ligne, depuis un élément (Booking, PersonalSlot, AvailabilityException,
    dont la catégorie est déjà lue avec select_related) ou depuis une autre ligne. Une catégorie propre à l'agenda
    d'un AUTRE professeur (rendez-vous déplacé entre-temps, base modifiée à la main) est ignorée."""
    if hasattr(item, "category_name"):  # une ligne
        return {
            "category_id": item.category_id,
            "category_name": item.category_name,
            "category_color": item.category_color,
            "own_color": item.own_color,
        }
    # Seulement une catégorie déjà lue (select_related) : jamais une requête par ligne. Non lue, la ligne garde sa
    # catégorie de base (listes qui n'affichent pas la catégorie).
    state = getattr(item, "_state", None)
    category = state.fields_cache.get("category") if state is not None and getattr(item, "category_id", None) else None
    if category is not None and category.teacher_id not in (None, item.teacher_id):
        category = None
    return {
        "category_id": category.pk if category else None,
        "category_name": category.name if category else "",
        "category_color": category.color if category else "",
        "own_color": getattr(item, "color", "") or "",
    }


def opening_for(openings, teacher_id, moment):
    """Ouverture ponctuelle de ce professeur qui contient l'instant (la plus récente si plusieurs se chevauchent :
    c'est celle que l'agent a posée en dernier), ou None. Instants comparés en UTC (heure répétée d'octobre)."""
    utc = dt.timezone.utc
    found = None
    for item in openings or ():
        if item.kind != "open" or item.teacher_id != teacher_id:
            continue
        if item.starts_at.astimezone(utc) <= moment.astimezone(utc) < item.ends_at.astimezone(utc):
            if found is None or item.pk > found.pk:
                found = item
    return found


def opening_look(openings, teacher_id, moment):
    """Champs d'une FreeSlotRow venus de son ouverture : numéro, catégorie et couleur (vides : horaires habituels)."""
    opening = opening_for(openings, teacher_id, moment)
    if opening is None:
        return {}
    return {
        "opening_id": opening.pk,
        "opening_starts_at": opening.starts_at,
        "opening_ends_at": opening.ends_at,
        **look_values(opening),
    }


def category_suffix(row):
    """« · catégorie «Réunion» » dans le nom lu et l'info-bulle d'une case ; vide pour la catégorie de base."""
    return f" · catégorie «{NBSP}{row.category_name}{NBSP}»" if row.category_name else ""


def personal_row(slot, snapshot, show_teacher=True):
    """PersonalSlotRow d'un créneau personnel pour l'agent décrit par `snapshot` (PermissionSnapshot).

    `show_teacher=False` : agenda d'un seul professeur (son nom n'est pas répété dans le texte lu de la case)."""
    return PersonalSlotRow(
        pk=slot.pk,
        teacher_id=slot.teacher_id,
        teacher_name=slot.teacher.display_name,
        teacher_color=safe_color(slot.teacher.color),
        starts_at=slot.starts_at,
        ends_at=slot.ends_at,
        title=slot.title,
        note=slot.note,
        blocks=slot.blocks_bookings,
        can_manage=slot.teacher_id in snapshot.availability,
        author=slot.created_by_label,
        created_at=slot.created_at,
        updated_at=slot.updated_at,
        show_teacher=show_teacher,
        **look_values(slot),
    )


def priority_fields(booking, state):
    """Champs « créneau prioritaire » d'une BookingRow (state : core.services.priority.BookingPriority ou None)."""
    if state is None:
        return {}
    return {
        "priority_reason": state.reason,
        "priority_question": state.question,
        "priority_answer": state.answer,
        "priority_answer_label": state.answer_label,
        "replaceable_until": state.deadline if state.replaceable else None,
    }


def make_row(booking, snapshot, now, with_contacts=False, priority=None, replaced_by_reference="", show_teacher=True):
    """Fabrique la BookingRow d'un rendez-vous pour l'agent décrit par `snapshot`.

    `with_contacts=False` (agenda, par exemple) ne lit jamais les coordonnées, même
    si l'agent y a droit : elles ne servent qu'au détail et à la liste.
    `priority` : état « créneau prioritaire » du rendez-vous (core.services.priority.priorities_of), ou None.
    `show_teacher=False` : agenda d'un seul professeur (son nom n'est pas répété dans le texte lu de la case).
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
        replaced_by_reference=replaced_by_reference,
        show_teacher=show_teacher,
        **priority_fields(booking, priority),
        **look_values(booking),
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
    # Classe : seulement dans l'historique des rendez-vous pris quand elle était encore demandée.
    for key in ("instrument", "class_name"):
        if changes.get(key):
            lines.append(f"{FIELD_LABELS[key]}{NBSP}: {changes[key]}")
    if show_contacts:
        for key in CONTACT_FIELDS:
            if changes.get(key):
                lines.append(f"{FIELD_LABELS[key]}{NBSP}: {changes[key]}")
    lines += _lines_priority(changes)
    return lines


def _lines_priority(changes):
    """Créneau prioritaire : réponse donnée, rendez-vous remplacé ou qui a pris la place (qui remplace qui)."""
    lines = []
    if "priority_answer" in changes and isinstance(changes["priority_answer"], str):
        answer = ANSWER_LABELS.get(changes["priority_answer"], changes["priority_answer"])
        lines.append(f"Créneau prioritaire, réponse{NBSP}: {answer}")
    if isinstance(changes.get(priority_rules.REPLACES_KEY), str):
        reference = changes[priority_rules.REPLACES_KEY]
        lines.append(f"Remplace le rendez-vous {reference} (élève qui avait répondu «{NBSP}Non{NBSP}»)")
    if isinstance(changes.get(priority_rules.REPLACED_BY_KEY), str):
        lines.append(f"Remplacé par le rendez-vous {changes[priority_rules.REPLACED_BY_KEY]} (élève prioritaire)")
    if changes.get(priority_rules.CLAIM_FAILED_KEY) is True:
        lines.append("Demande prioritaire non aboutie (créneau plus remplaçable à sa confirmation)")
    elif changes.get(priority_rules.CLAIM_KEY) is True:
        lines.append("Demande prioritaire annulée avant sa confirmation\u00a0: elle n'a pris la place de personne")
    return lines


def _lines_updated(changes, show_contacts):
    lines = []
    for key, label in FIELD_LABELS.items():
        pair = changes.get(key)
        if not (isinstance(pair, (list, tuple)) and len(pair) == 2):
            continue
        if key in CONTACT_FIELDS and not show_contacts:
            # Les anciennes et nouvelles valeurs sont des coordonnées : on ne signale que la modification.
            lines.append(f"{label}{NBSP}: modifié (valeurs réservées aux agents qui ont le droit de les voir)")
        elif key == "priority_answer":
            old, new = (ANSWER_LABELS.get(value, value) for value in pair)
            lines.append(f"{label}{NBSP}: {_quoted(old)} → {_quoted(new)}")
        else:
            lines.append(f"{label}{NBSP}: {_quoted(pair[0])} → {_quoted(pair[1])}")
    return lines


def _lines_moved(changes):
    lines = []
    for key, label in (("avant", "Avant"), ("après", "Après")):
        text = _slot_text(changes.get(key))
        if text:
            lines.append(f"{label}{NBSP}: {text}")
    duration = changes.get(booking_rules.DURATION_CHANGED_KEY)
    if isinstance(duration, dict) and isinstance(duration.get("avant"), int) and isinstance(duration.get("après"), int):
        before, after = booking_rules.minutes_text(duration["avant"]), booking_rules.minutes_text(duration["après"])
        lines.append(f"Durée{NBSP}: {before} → {after}")
    if changes.get(booking_rules.FAMILY_NOT_NOTIFIED_KEY) is True:
        lines.append("Famille non prévenue par e-mail (choix de l'agent)")
    return lines + _lines_priority(changes)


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
        lines += _lines_priority(changes)
    elif action in ("confirmed", "expired"):
        lines = _lines_priority(changes)
    else:
        lines = []
    # Compte de l'agent supprimé depuis : actor_label vaut « Prénom Nom (compte supprimé) » (accounts.services).
    label = event.get_action_display()
    if action == "moved" and isinstance(changes.get(booking_rules.DURATION_CHANGED_KEY), dict):
        label = "Changement de durée"
    return HistoryItem(at=event.at, who=event.actor_label or "Système", action=label, lines=lines)


def history_items(events, show_contacts):
    """Historique du plus récent au plus ancien."""
    return [describe_event(event, show_contacts) for event in sorted(events, key=lambda e: (e.at, e.pk), reverse=True)]
