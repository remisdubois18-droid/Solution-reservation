"""Socle commun des opérations sur les rendez-vous : auteur, historique, verrou, e-mail à la famille.

Utilisé par core/services/booking.py ET par core/services/confirmation.py. Avant (constat qualite-code-performance#9),
confirmation.py importait des fonctions privées de booking.py (_lock, _family_email) à l'intérieur de ses fonctions,
pour éviter une boucle d'imports (booking.py importe confirmation.py). Ce petit module n'importe ni l'un ni l'autre :
la boucle disparaît. Tous ces noms restent importables depuis core.services.booking, comme avant (_lock et
_family_email compris).
"""

from dataclasses import dataclass

from core.models import Booking, BookingEvent
from core.services import mail, tokens


class BookingError(Exception):
    code = "invalid"
    message = "Opération impossible."

    def __init__(self, message=None):
        super().__init__(message or self.message)
        self.message = message or self.message


@dataclass
class Actor:
    """Auteur d'une action, pour l'historique."""

    type: str
    user: object = None
    label: str = ""

    @classmethod
    def family(cls):
        return cls(BookingEvent.ActorType.FAMILY, None, "Famille (lien personnel)")

    @classmethod
    def system(cls, label="Système"):
        return cls(BookingEvent.ActorType.SYSTEM, None, label)

    @classmethod
    def staff(cls, user):
        return cls(BookingEvent.ActorType.STAFF, user, user.full_name or user.email)


def record_event(booking, actor, action, changes=None):
    return BookingEvent.objects.create(
        booking=booking,
        actor_type=actor.type,
        actor=actor.user,
        actor_label=actor.label[:150],
        action=action,
        changes=changes or {},
    )


def queue_family_email(kind, booking, key_suffix, **extra):
    """Met en file un e-mail à la famille et retire ceux, plus anciens et pas encore partis, qu'il rend faux.

    Le lien personnel n'est jamais recréé si un agent a révoqué tous les liens (tokens.email_token) : l'e-mail est
    alors envoyé sans lien et renvoie vers le conservatoire.
    """
    token = tokens.email_token(booking)
    link = tokens.link_url(token) if token else ""
    context = mail.booking_context(booking, link=link, **extra)
    email = mail.enqueue(kind, booking.email, context, f"{kind}:{booking.pk}:{key_suffix}", booking=booking)
    mail.supersede(email)
    return email


def lock_booking(booking_id):
    """Verrouille la ligne du rendez-vous (SELECT … FOR UPDATE) jusqu'à la fin de la transaction et la renvoie.

    of=("self",) : on ne verrouille que la ligne du rendez-vous, pas celle du professeur. Sans cela, une annulation
    (rendez-vous puis professeur) et une fermeture (professeur puis rendez-vous) pourraient s'attendre mutuellement
    (interblocage).
    """
    try:
        return Booking.objects.select_for_update(of=("self",)).select_related("teacher").get(pk=booking_id)
    except Booking.DoesNotExist as exc:
        raise BookingError("Rendez-vous introuvable.") from exc
