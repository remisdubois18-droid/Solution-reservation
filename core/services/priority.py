"""Créneaux prioritaires : textes montrés aux familles, ouvertures concernées, remplacement d'un rendez-vous « Non ».

Demande du propriétaire
-----------------------
Une ouverture ponctuelle peut être « prioritaire » (AvailabilityException.priority), par exemple pour les élèves qui
préparent un examen. Ses créneaux restent visibles et réservables par TOUS : ils ont une autre présentation (couleur
ET mention « Prioritaire ») et la famille répond à une question (« L'élève prépare-t-il un examen
prochainement ? ») ; les deux réponses permettent de réserver. La réponse est gardée sur le rendez-vous
(Booking.priority_answer) et montrée aux agents.

Un rendez-vous pris avec la réponse « Non » peut être remplacé par celui d'un élève qui répond « Oui », jusqu'à une
date limite réglée pour chaque ouverture (replace_hours : N heures avant le début de chaque rendez-vous ; vide : pas de
remplacement). Au-delà, plus de remplacement. Un rendez-vous pris avec « Oui » n'est jamais remplacé, et un rendez-vous
remplacé ne revient jamais tout seul.

Ce module ne modifie rien : il calcule. Les écritures (remplacement, demande prioritaire à confirmer, nouveau créneau
après un remplacement) sont dans core/services/booking.py, comme toute écriture de rendez-vous.

Un créneau est « prioritaire » quand son DÉBUT tombe dans une ouverture prioritaire du professeur (même si un horaire
hebdomadaire couvre aussi ce moment) : c'est la règle du calcul des créneaux (core/services/availability.py) et de
l'affichage des rendez-vous.
"""

import datetime as dt
from dataclasses import dataclass

from django.db.models import Q

from core import timeutils
from core.models import AvailabilityException, Booking

# Motif proposé par défaut (modifiable pour chaque ouverture). Il complète la phrase « proposé en priorité aux … ».
DEFAULT_REASON = "élèves qui préparent un examen"
# Motifs d'annulation écrits dans le rendez-vous (vus par la famille et les agents).
REPLACED_REASON = "Place prise par un élève prioritaire"
CLAIM_FAILED_REASON = "Créneau plus disponible pour cette demande prioritaire"
# Clés de l'historique (BookingEvent.changes) : « qui remplace qui ». Ce ne sont pas des clés sûres pour
# l'anonymisation (notifications.services.SAFE_CHANGE_KEYS) : les références sont effacées avec le reste.
REPLACED_BY_KEY = "remplacé_par"
REPLACES_KEY = "remplace"
CLAIM_FAILED_KEY = "demande_non_aboutie"
# Demande prioritaire annulée avant sa confirmation (par la famille, par un agent ou faute de confirmation à temps) :
# elle n'a jamais occupé le créneau ni pris la place de personne (core.services.booking._apply_cancel,
# core.services.confirmation.expire_locked).
CLAIM_KEY = "demande_prioritaire"

YES = Booking.PriorityAnswer.YES
NO = Booking.PriorityAnswer.NO
ANSWERS = (YES, NO)


# ---------------------------------------------------------------------------
# Textes (une seule rédaction, reprise par les pages, les e-mails et les exports)
# ---------------------------------------------------------------------------


def reason_text(reason):
    """Motif à afficher : celui de l'ouverture, ou le motif par défaut s'il est vide."""
    return (reason or "").strip() or DEFAULT_REASON


def is_default(reason):
    return reason_text(reason) == DEFAULT_REASON


def question(reason):
    """Question posée à la famille (et à l'agent) sur un créneau prioritaire."""
    if is_default(reason):
        return "L'élève prépare-t-il un examen prochainement ?"
    return f"L'élève fait-il partie des {reason_text(reason)} ?"


def someone(reason):
    """« un élève qui prépare un examen » (ou « un élève prioritaire (élèves en fin de cycle) »)."""
    if is_default(reason):
        return "un élève qui prépare un examen"
    return f"un élève prioritaire ({reason_text(reason)})"


def offered_to(reason):
    """« Ce créneau est proposé en priorité aux élèves qui préparent un examen. »"""
    return f"Ce créneau est proposé en priorité aux {reason_text(reason)}."


def answer_label(answer):
    """« Oui », « Non » ou « Non renseignée »."""
    return {YES: "Oui", NO: "Non"}.get(answer, "Non renseignée")


# Public des créneaux « Déjà réservé » d'une journée ou d'une semaine quand leurs ouvertures n'ont pas le même motif.
MIXED_AUDIENCE = "élèves prioritaires"


def audience_of(slots):
    """À qui s'adressent les créneaux « Déjà réservé » de cette liste : « élèves qui préparent un examen » (motif
    commun de leurs ouvertures, tel que le conservatoire l'a réglé), ou « élèves prioritaires » si les motifs
    diffèrent. Complète « accessible aux … »."""
    reasons = {reason_text(slot.priority_reason) for slot in slots if slot.is_replaceable}
    return reasons.pop() if len(reasons) == 1 else MIXED_AUDIENCE


def free_count_label(count):
    """« aucun créneau libre », « 1 créneau libre », « 3 créneaux libres » (le français met 0 au singulier)."""
    if count == 0:
        return "aucun créneau libre"
    return "1 créneau libre" if count == 1 else f"{count} créneaux libres"


def reserved_count_label(count, audience):
    """« 1 créneau déjà réservé, accessible aux élèves qui préparent un examen » : créneaux prioritaires déjà réservés
    avec la réponse « Non », qu'un élève prioritaire peut encore prendre. `audience` : audience_of()."""
    if count == 1:
        return f"1 créneau déjà réservé, accessible aux {audience}"
    return f"{count} créneaux déjà réservés, accessibles aux {audience}"


def day_counts_text(free, reserved, audience):
    """Ce que propose un jour, en une phrase (lecteurs d'écran, bande des jours) : « 2 créneaux libres, 1 créneau déjà
    réservé, accessible aux élèves qui préparent un examen ». Mêmes mots que les titres des groupes de créneaux
    (slot_groups) : la case du jour, la liste des horaires et la phrase lue disent la même chose."""
    text = free_count_label(free)
    if reserved:
        text += f", {reserved_count_label(reserved, audience)}"
    return text


def only_if(audience):
    """Condition pour prendre un créneau « Déjà réservé » : « si l'élève prépare un examen »."""
    if audience == DEFAULT_REASON:
        return "si l'élève prépare un examen"
    if audience == MIXED_AUDIENCE:
        return "si l'élève est prioritaire"
    return f"si l'élève fait partie des {audience}"


def deadline_text(moment):
    """« mardi 10 novembre 2026 à 14:00 » (heure de Paris)."""
    return f"{timeutils.format_day(timeutils.to_local(moment).date())} à {timeutils.format_time(moment)}"


def hours_text(hours):
    """« 1 heure », « 48 heures »."""
    return "1 heure" if hours == 1 else f"{hours} heures"


# ---------------------------------------------------------------------------
# Ouvertures prioritaires et date limite de remplacement
# ---------------------------------------------------------------------------


def openings_between(teacher_ids, start, end):
    """Ouvertures prioritaires des professeurs `teacher_ids` qui touchent [start, end), triées par début."""
    return list(
        AvailabilityException.objects.filter(
            teacher_id__in=list(teacher_ids),
            kind=AvailabilityException.Kind.OPEN,
            priority=True,
            starts_at__lt=end,
            ends_at__gt=start,
        ).order_by("starts_at", "pk")
    )


def opening_at(openings, teacher_id, moment):
    """Ouverture prioritaire du professeur dont la plage contient l'instant `moment` (début du créneau), ou None."""
    for opening in openings:
        if opening.teacher_id == teacher_id and opening.starts_at <= moment < opening.ends_at:
            return opening
    return None


def opening_for(teacher_id, moment):
    """Ouverture prioritaire du professeur qui contient l'instant `moment` (une requête), ou None."""
    return (
        AvailabilityException.objects.filter(
            teacher_id=teacher_id,
            kind=AvailabilityException.Kind.OPEN,
            priority=True,
            starts_at__lte=moment,
            ends_at__gt=moment,
        )
        .order_by("starts_at", "pk")
        .first()
    )


def replace_deadline(starts_at, replace_hours):
    """Dernier instant où un rendez-vous « Non » qui commence à `starts_at` peut être remplacé (None : jamais).

    En heures réelles (UTC) : « 48 heures avant » reste exactement 48 heures, même un week-end de changement d'heure
    (l'heure affichée peut alors différer d'une heure de celle du rendez-vous : c'est elle qui est écrite partout).
    """
    if replace_hours is None:
        return None
    utc = dt.timezone.utc
    return (starts_at.astimezone(utc) - dt.timedelta(hours=replace_hours)).astimezone(timeutils.PARIS)


def is_replaceable(booking, replace_hours, now):
    """Vrai si ce rendez-vous peut encore être remplacé par celui d'un élève prioritaire.

    `replace_hours` : réglage de l'ouverture prioritaire qui contient le rendez-vous (None : pas d'ouverture
    prioritaire, ou pas de remplacement). Seul un rendez-vous à venir pris avec la réponse « Non » est remplaçable,
    jusqu'à la date limite (exclue).
    """
    if booking.priority_answer != NO or booking.anonymized_at is not None:
        return False
    if booking.status not in Booking.UPCOMING_STATUSES:
        return False
    deadline = replace_deadline(booking.starts_at, replace_hours)
    return deadline is not None and now < deadline


@dataclass(frozen=True)
class BookingPriority:
    """Ce que les écrans disent d'un rendez-vous pris sur un créneau prioritaire."""

    reason: str  # motif (jamais vide)
    answer: str  # « yes », « no » ou ""
    answer_label: str  # « Oui », « Non », « Non renseignée »
    replaceable: bool
    deadline: object = None  # date limite de remplacement, si le rendez-vous est encore remplaçable
    still_priority: bool = True  # l'ouverture prioritaire existe encore
    # Pris sur un créneau prioritaire (Booking.priority_reason renseigné). Faux pour un rendez-vous ordinaire qu'une
    # ouverture prioritaire, ajoutée APRÈS la réservation, couvre aujourd'hui : les agents le voient, pas la famille.
    booked: bool = True

    @property
    def for_family(self):
        """Vrai si les pages et les e-mails de la famille parlent du créneau prioritaire.

        Seulement pour un rendez-vous pris sur un créneau prioritaire, ou qui a une réponse (un « Non » remplaçable est
        toujours annoncé) : un rendez-vous ordinaire ne devient pas « prioritaire » aux yeux de la famille parce qu'un
        agent a ajouté une ouverture prioritaire sur ces heures après coup.
        """
        return self.booked or bool(self.answer)

    @property
    def has_answer(self):
        """Vrai si la question a reçu une réponse. Un agent peut laisser la réponse vide : la famille ne lit alors pas
        « Non renseignée » à une question qu'on ne lui a jamais posée."""
        return self.answer in ANSWERS

    @property
    def question(self):
        return question(self.reason)

    @property
    def someone(self):
        return someone(self.reason)

    @property
    def offered_to(self):
        return offered_to(self.reason)

    @property
    def deadline_label(self):
        return deadline_text(self.deadline) if self.deadline else ""


def booking_priority(booking, opening, now):
    """BookingPriority d'un rendez-vous, ou None s'il n'a pas été pris sur un créneau prioritaire et qu'aucune
    ouverture prioritaire ne le contient aujourd'hui.

    `opening` : ouverture prioritaire qui contient aujourd'hui le rendez-vous (opening_at), ou None. Un rendez-vous
    ordinaire couvert après coup par une ouverture prioritaire a donc un état (`booked` faux) : les agents le voient ;
    les pages et les e-mails de la famille n'en parlent pas (`for_family`).
    """
    if not booking.priority_reason and opening is None:
        return None
    reason = reason_text(booking.priority_reason or (opening.priority_reason if opening else ""))
    hours = opening.replace_hours if opening is not None else None
    replaceable = is_replaceable(booking, hours, now)
    return BookingPriority(
        reason=reason,
        answer=booking.priority_answer,
        answer_label=answer_label(booking.priority_answer),
        replaceable=replaceable,
        deadline=replace_deadline(booking.starts_at, hours) if replaceable else None,
        still_priority=opening is not None,
        booked=bool(booking.priority_reason),
    )


def priority_of(booking, now=None):
    """booking_priority d'un seul rendez-vous (une requête pour l'ouverture)."""
    now = now or timeutils.now()
    if booking.status == Booking.Status.CLAIM:
        opening = opening_for(booking.teacher_id, booking.starts_at)
    elif booking.priority_reason or booking.status in Booking.UPCOMING_STATUSES:
        opening = opening_for(booking.teacher_id, booking.starts_at)
    else:
        opening = None
    return booking_priority(booking, opening, now)


def priorities_of(bookings, now=None):
    """{identifiant du rendez-vous: BookingPriority} pour une liste de rendez-vous, en une requête."""
    now = now or timeutils.now()
    bookings = list(bookings)
    if not bookings:
        return {}
    start = min(booking.starts_at for booking in bookings)
    end = max(booking.ends_at for booking in bookings)
    openings = openings_between({booking.teacher_id for booking in bookings}, start, end)
    result = {}
    for booking in bookings:
        state = booking_priority(booking, opening_at(openings, booking.teacher_id, booking.starts_at), now)
        if state is not None:
            result[booking.pk] = state
    return result


def deadline_if_no(booking, now):
    """Date limite de remplacement qu'aurait ce rendez-vous avec la réponse « Non », si elle est encore à venir.

    None : avec « Non », il ne serait pas remplaçable (rendez-vous annulé ou passé, plus d'ouverture prioritaire, pas
    de remplacement pour cette ouverture, date limite déjà passée). Sert à prévenir l'agent qui change la réponse, et
    la famille quand la réponse devient « Non » (core.services.booking.update_booking).
    """
    if booking.anonymized_at is not None or booking.status not in Booking.UPCOMING_STATUSES:
        return None
    opening = opening_for(booking.teacher_id, booking.starts_at)
    if opening is None:
        return None
    deadline = replace_deadline(booking.starts_at, opening.replace_hours)
    return deadline if deadline is not None and now < deadline else None


def short_deadline_text(moment):
    """« 09/11 10:30 » (heure de Paris) : date limite écrite dans une case de l'agenda, où la place manque."""
    local = timeutils.to_local(moment)
    return f"{local:%d/%m} {timeutils.format_time(moment)}"


def no_answer_warning(slot, now):
    """Phrase qui prévient la famille, AVANT de valider, de ce que la réponse « Non » implique sur ce créneau.

    Vide si un rendez-vous « Non » pris maintenant ne pourrait pas être remplacé (pas de remplacement pour cette
    ouverture, ou date limite déjà passée).
    """
    deadline = replace_deadline(slot.starts_at, slot.replace_hours)
    if deadline is None or now >= deadline:
        return ""
    return (
        f"Si vous répondez « Non », {someone(slot.priority_reason)} pourra prendre votre place jusqu'au "
        f"{deadline_text(deadline)}. Vous seriez alors prévenu par e-mail et pourriez choisir un autre créneau."
    )


def staff_no_answer_warning(slot, now):
    """Même règle que no_answer_warning, écrite pour l'agent qui saisit ou déplace un rendez-vous sur ce créneau.

    Vide si un rendez-vous « Non » pris maintenant ne pourrait pas être remplacé.
    """
    deadline = replace_deadline(slot.starts_at, slot.replace_hours)
    if deadline is None or now >= deadline:
        return ""
    return (
        f"Avec la réponse «\u00a0Non\u00a0», {someone(slot.priority_reason)} pourra prendre la place de ce "
        f"rendez-vous jusqu'au {deadline_text(deadline)}\u00a0: la famille le lira dans son e-mail et serait prévenue "
        "par e-mail si cela arrivait."
    )


def form_warning(slot, now, *, on_confirmation=False):
    """Phrase sous la question d'un créneau prioritaire (réservation, déplacement, nouveau créneau), ou "".

    Créneau déjà réservé avec « Non » : ce que donne chaque réponse, AVANT de valider. Avec « Oui », la place est prise
    dès la validation ; `on_confirmation` (réservation en ligne soumise à la confirmation par e-mail) : elle n'est
    attribuée qu'à la confirmation, si l'élève inscrit peut encore être remplacé à ce moment-là (date limite de
    remplacement du créneau), jamais promise d'avance (core.services.booking.confirm_claim). Avec « Non », le créneau
    ne peut pas être pris. Créneau libre : ce que la réponse « Non » implique (no_answer_warning).
    """
    if slot is None or not slot.priority:
        return ""
    if slot.is_replaceable:
        if on_confirmation:
            until = f" (jusqu'au {deadline_text(slot.replace_until)})" if slot.replace_until else ""
            yes = (
                "Avec «\u00a0Oui\u00a0», la place ne vous est pas encore attribuée\u00a0: elle le sera quand vous "
                f"confirmerez depuis l'e-mail, si l'élève déjà inscrit peut encore être remplacé{until}."
            )
        else:
            yes = (
                "Avec «\u00a0Oui\u00a0», vous prenez cette place dès la validation\u00a0: la famille de l'élève déjà "
                "inscrit est prévenue par e-mail."
            )
        return f"{yes} Avec «\u00a0Non\u00a0», ce créneau ne peut pas être pris\u00a0: choisissez-en un autre."
    return no_answer_warning(slot, now)


def slot_groups(slots, url_of):
    """Créneaux d'une journée prêts à afficher (gabarit public/_slot_list.html) : libres, puis déjà réservés.

    `url_of(slot)` donne l'adresse de chaque créneau. Renvoie {"free": [...], "replaceable": [...],
    "priority_reason": motif du premier créneau prioritaire ENCORE LIBRE ("" s'il n'y en a pas : la légende « Tous
    les élèves peuvent le réserver » ne vaut pas pour un créneau déjà réservé), "replaceable_someone": …,
    "free_label" / "reserved_label" : titres des deux groupes (« 2 créneaux libres », « 1 créneau déjà réservé,
    accessible aux élèves qui préparent un examen »), "reserved_condition" : « si l'élève prépare un examen »,
    "durations_label" : durée des créneaux (« 30 min », ou « 15 min ou 1 h » quand elle change selon l'heure),
    "mixed_durations" : vrai dans ce second cas (chaque bouton dit alors sa durée)}.
    Chaque élément : {"slot", "url", "audience"} (« élèves qui préparent un examen », motif de son ouverture).
    """
    items = [{"slot": slot, "url": url_of(slot), "audience": reason_text(slot.priority_reason)} for slot in slots]
    free = [item for item in items if not item["slot"].is_replaceable]
    replaceable = [item for item in items if item["slot"].is_replaceable]
    audience = audience_of(slots)
    # Durées des créneaux de la journée (version 0.7.0-rc2 : elles peuvent changer selon l'heure) : « 30 min » si elles
    # sont toutes les mêmes, « 15 min ou 1 h » sinon ; chaque bouton dit alors la sienne (`mixed_durations`).
    labels = {item["slot"].duration: item["slot"].short_duration_label for item in items}
    texts = [labels[minutes] for minutes in sorted(labels)]
    durations_label = f"{', '.join(texts[:-1])} ou {texts[-1]}" if len(texts) > 1 else "".join(texts)
    return {
        "durations_label": durations_label,
        "mixed_durations": len(texts) > 1,
        "free": free,
        "replaceable": replaceable,
        "priority_reason": next((item["slot"].priority_reason for item in free if item["slot"].priority), ""),
        "replaceable_someone": next(
            (item["slot"].priority_someone for item in items if item["slot"].is_replaceable), ""
        ),
        # Titres des deux groupes (mêmes mots que la case du jour : day_counts_text) et condition du second.
        "free_label": free_count_label(len(free)),
        "reserved_label": reserved_count_label(len(replaceable), audience) if replaceable else "",
        "reserved_condition": only_if(audience),
    }


def log_detail(booking):
    """Détails « créneau prioritaire » d'un événement du journal de sécurité (réservation, déplacement, confirmation).

    Rendez-vous « Non » remplacé (« replaced », numéro retiré du journal du système pour une action de famille :
    core.security.FAMILY_BOOKING_KEYS) et demande prioritaire à confirmer (« claim »). La RÉPONSE de la famille n'y
    est jamais écrite : c'est une donnée de la famille, effacée du rendez-vous par l'anonymisation et l'effacement à
    la demande, alors que le journal la garderait toute sa durée de conservation (et le journal du système avec
    l'adresse IP). « replaced » et « claim » suffisent à la traçabilité ; la réponse reste sur le rendez-vous et dans
    son historique, qui sont effacés avec lui.
    """
    detail = {}
    replaced = booking.replaced.values_list("pk", flat=True).first()
    if replaced:
        detail["replaced"] = replaced
    if booking.status == Booking.Status.CLAIM:
        detail["claim"] = True
    return detail


def claim_failed(booking):
    """Vrai si cette demande prioritaire a été annulée faute de place à sa confirmation."""
    return booking.events.filter(action="cancelled", changes__has_key=CLAIM_FAILED_KEY).exists()


def was_claim(booking):
    """Vrai si ce rendez-vous est, ou était, une demande prioritaire (statut CLAIM) : il n'a jamais occupé le créneau.

    Une demande annulée (expirée, annulée par la famille ou un agent, ou non aboutie) le garde dans son historique.
    """
    if booking.status == Booking.Status.CLAIM:
        return True
    return booking.events.filter(
        Q(changes__has_key=CLAIM_KEY) | Q(changes__has_key=CLAIM_FAILED_KEY),
        action__in=("cancelled", "expired"),
    ).exists()


def was_replaced(booking):
    """Vrai si ce rendez-vous a été annulé parce qu'un élève prioritaire a pris sa place."""
    return booking.status == Booking.Status.CANCELLED and (
        booking.replaced_by_id is not None
        or booking.events.filter(action="cancelled", changes__has_key=REPLACED_BY_KEY).exists()
    )
