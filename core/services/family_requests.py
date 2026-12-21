"""Demandes des familles sur leurs données personnelles : du lien personnel à l'administration (EF-25).

Une famille qui a ouvert son lien personnel peut demander une copie de ses données, la correction d'une information
ou leur effacement (personal/views_privacy.py). La demande :
- vise la fiche de l'inscrit, c'est-à-dire tous les rendez-vous non anonymisés de la même adresse e-mail
  (notifications.services.erasure_queryset), comme la fiche de l'administration (administration/families.py) ;
- n'est pas enregistrée deux fois : une demande du même type encore en attente pour la même fiche suffit ;
- prévient par e-mail les comptes qui peuvent la traiter (core.permissions.can_handle_privacy_requests : DPO,
  administrateur qui a toutes les coordonnées). Le message ne donne ni nom ni coordonnée : le type de demande, sa
  date, la date limite de réponse et l'adresse de l'administration.

Elle est traitée par un administrateur (« Marquer comme traitée » sur la fiche), ou d'elle-même quand l'extrait des
données de la fiche est produit (demande de copie). Une fois traitée, elle perd ses précisions (texte libre de la
famille). Elle disparaît quand son rendez-vous est anonymisé : par un effacement à la demande, ou par la purge de
nuit à la fin de la durée de conservation, mais seulement une fois traitée (audit RGP-08 : la purge attend).
"""

import calendar
import datetime as dt
import secrets

from django.conf import settings
from django.db import transaction

from core import permissions, timeutils
from core.models import Booking, FamilyRequest, SiteSettings, StaffUser
from core.services import mail

STAFF_KIND = "staff_family_request"


def answer_by(created_at):
    """Date limite de réponse : un mois après la demande (RGPD, article 12), le même jour du mois suivant.

    Le 31 janvier donne le 28 (ou 29) février : le dernier jour du mois suivant quand ce jour n'existe pas.
    """
    day = timeutils.to_local(created_at).date()
    year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return dt.date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def family_bookings(booking):
    """Rendez-vous de la fiche de l'inscrit : ceux, non anonymisés, de la même adresse e-mail que `booking`."""
    # Import ici : le module des notifications s'appuie sur les services de core, pas l'inverse au chargement.
    from notifications.services import erasure_queryset

    return erasure_queryset(email=booking.email)


def of_family(booking):
    """Demandes de la fiche de `booking` (en attente d'abord, puis traitées), les plus anciennes en premier."""
    return (
        FamilyRequest.objects.filter(booking__in=family_bookings(booking))
        .select_related("handled_by")
        .order_by("handled_at", "created_at", "pk")
    )


def pending():
    """Demandes en attente, les plus anciennes en premier, avec le rendez-vous qui mène à la fiche."""
    return (
        FamilyRequest.objects.filter(handled_at__isnull=True, booking__anonymized_at__isnull=True)
        .select_related("booking")
        .order_by("created_at", "pk")
    )


def submit(booking, kind, message="", now=None):
    """Enregistre la demande de la famille et prévient les administrateurs : renvoie (demande, créée).

    Une demande du même type encore en attente pour la même fiche est renvoyée telle quelle (créée = False) : un
    double clic, ou la même demande refaite depuis le lien d'un autre enfant, n'est enregistré qu'une fois.
    """
    now = now or timeutils.now()
    with transaction.atomic():
        # Verrou sur le rendez-vous du lien : deux envois simultanés de la même demande ne font qu'une ligne.
        Booking.objects.select_for_update().filter(pk=booking.pk).first()
        existing = of_family(booking).filter(kind=kind, handled_at__isnull=True).first()
        if existing is not None:
            return existing, False
        request = FamilyRequest.objects.create(booking=booking, kind=kind, message=message, created_at=now)
        _notify_administrators(request)
    return request, True


def recipients():
    """Comptes actifs qui peuvent traiter la demande : même règle que l'accès à la page (« Données personnelles des
    familles » en Modification ET toutes les coordonnées : profil DPO, administrateur qui les a). Audit RGP-10 : le
    profil DPO, qui n'est pas un profil d'administration, n'était jamais prévenu."""
    users = StaffUser.objects.filter(is_active=True, contacts_scope=StaffUser.ContactsScope.ALL).select_related(
        "profile"
    )
    return [user for user in users.order_by("pk") if permissions.can_handle_privacy_requests(user)]


def _notify_administrators(request):
    """E-mail à chaque administrateur habilité, sans nom ni coordonnée de la famille (mis en file, même transaction)."""
    site = SiteSettings.load()
    for user in recipients():
        context = {
            "site": site,
            "site_url": settings.RESCO_SITE_URL,
            "user": user,
            "kind_label": request.get_kind_display(),
            "received_at": request.created_at,
            "answer_by": answer_by(request.created_at),
        }
        key = f"{STAFF_KIND}:{request.pk}:{user.pk}:{secrets.token_hex(4)}"
        mail.enqueue(STAFF_KIND, user.email, context, key)


def mark_handled(queryset, user, now=None):
    """Marque comme traitées les demandes en attente de `queryset` ; leurs précisions sont effacées.

    Renvoie le nombre de demandes marquées. Le nom de l'agent est noté : la ligne dit toujours qui l'a traitée.
    """
    return queryset.filter(handled_at__isnull=True).update(
        handled_at=now or timeutils.now(),
        handled_by=user,
        handled_by_name=(user.full_name or user.email)[:150],
        message="",
    )


def handle_access_requests(references, user, now=None):
    """Après l'extrait des données : les demandes de copie en attente de ces rendez-vous (références) sont traitées."""
    return mark_handled(
        FamilyRequest.objects.filter(booking__reference__in=references, kind=FamilyRequest.Kind.ACCESS), user, now
    )
