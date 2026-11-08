"""Préparation de l'affichage des pages du lien personnel.

Ces pages sont accessibles à toute personne qui détient le lien (par exemple un
proche à qui la famille a transféré l'e-mail). On n'y montre donc jamais
l'e-mail ni le téléphone en entier. Pour que cette règle ne dépende pas de la
vigilance de chaque gabarit, les gabarits ne reçoivent jamais l'objet Booking :
ils reçoivent seulement le résumé construit par `booking_summary`, qui ne
contient que les informations utiles à la famille.
"""

import datetime as dt

from core import timeutils
from core.models import Booking


def mask_email(address):
    """Masque une adresse e-mail : « lea.martin@exemple.fr » devient « l***@ex***.fr ».

    La famille reconnaît son adresse, mais une autre personne ne peut pas la
    relever. Une adresse illisible est entièrement masquée.
    """
    local, separator, domain = (address or "").strip().rpartition("@")
    if not separator or not local or not domain:
        return "***"
    labels = domain.split(".")
    first = labels[0]
    # Pour un nom de domaine très court, on ne montre qu'une lettre.
    visible = first[:2] if len(first) > 3 else first[:1]
    masked_domain = f"{visible}***"
    if len(labels) > 1 and labels[-1]:
        masked_domain += f".{labels[-1]}"
    return f"{local[:1]}***@{masked_domain}"


def week_label(monday):
    """« 19 au 25 octobre 2026 » (ou « 26 octobre au 1er novembre 2026 »)."""
    sunday = monday + dt.timedelta(days=6)

    def number(day):
        return "1er" if day.day == 1 else str(day.day)

    def month(day):
        return timeutils.MONTH_NAMES[day.month - 1]

    if monday.month == sunday.month and monday.year == sunday.year:
        return f"{number(monday)} au {number(sunday)} {month(sunday)} {sunday.year}"
    if monday.year == sunday.year:
        return f"{number(monday)} {month(monday)} au {number(sunday)} {month(sunday)} {sunday.year}"
    return f"{number(monday)} {month(monday)} {monday.year} au {number(sunday)} {month(sunday)} {sunday.year}"


def count_label(count):
    """« aucun créneau libre », « 1 créneau libre », « 3 créneaux libres » (le français met 0 au singulier)."""
    if count == 0:
        return "aucun créneau libre"
    if count == 1:
        return "1 créneau libre"
    return f"{count} créneaux libres"


def replaceable_label(count):
    """« 1 créneau déjà réservé, encore possible pour un élève prioritaire » (créneaux « Déjà réservé »)."""
    if count == 1:
        return "1 créneau déjà réservé, encore possible pour un élève prioritaire"
    return f"{count} créneaux déjà réservés, encore possibles pour un élève prioritaire"


def hours_label(hours):
    return "1 heure" if hours == 1 else f"{hours} heures"


def status_label(booking, now=None):
    """Libellé du statut pour la famille.

    « À renseigner » (rendez-vous passé dont la présence n'est pas saisie) est
    un terme de gestion : la famille voit simplement « Passé ». Un rendez-vous
    confirmé à venir s'affiche « Confirmé », comme le disent l'e-mail et le
    message de confirmation (les écrans des agents gardent « À venir »).
    """
    key = booking.status_key(now)
    if key == "unrecorded":
        return "Passé"
    if key == Booking.Status.CONFIRMED:
        return "Confirmé"
    return booking.display_status(now)


def family_deadline(booking, site_settings):
    """Dernier instant où la famille peut encore déplacer ou annuler en ligne."""
    return booking.starts_at - dt.timedelta(hours=site_settings.family_cutoff_hours)


def change_blocked_reason(booking, site_settings, now):
    """Explication affichée quand la famille ne peut plus modifier le rendez-vous.

    Renvoie une chaîne vide si la modification est possible. Le texte reste
    volontairement général : il ne révèle rien d'autre que l'état du rendez-vous
    que la famille consulte.
    """
    if booking.status in Booking.AWAITING_STATUSES:
        return "Cette réservation n'est pas encore confirmée\u00a0: confirmez-la ou annulez-la depuis cette page."
    if booking.status == Booking.Status.CANCELLED:
        return "Ce rendez-vous est annulé. Son créneau a été libéré."
    if booking.status in (Booking.Status.ATTENDED, Booking.Status.ABSENT) or booking.starts_at <= now:
        return "Ce rendez-vous est passé\u00a0: il ne peut plus être modifié en ligne."
    if now >= family_deadline(booking, site_settings):
        hours = site_settings.family_cutoff_hours
        return (
            f"Le délai pour déplacer ou annuler ce rendez-vous en ligne est dépassé\u00a0: "
            f"les modifications doivent être faites au moins {hours_label(hours)} avant le rendez-vous."
        )
    return "Les modifications en ligne ne sont plus possibles pour ce rendez-vous."


def booking_summary(booking, now=None):
    """Résumé du rendez-vous à destination des gabarits (sans coordonnées en clair)."""
    now = now or timeutils.now()
    return {
        "reference": booking.reference,
        "student_name": booking.student_name,
        "teacher_name": booking.teacher.display_name,
        "starts_at": booking.starts_at,
        "ends_at": booking.ends_at,
        "duration": booking.duration,
        "instrument": booking.instrument,
        "status_key": booking.status_key(now),
        "status_label": status_label(booking, now),
        "masked_email": mask_email(booking.email),
        "version": booking.version,
    }
