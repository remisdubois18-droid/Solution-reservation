"""Demande d'une famille sur ses données personnelles, depuis son lien personnel (EF-25).

GET affiche la page « Mes données personnelles » : ce que le conservatoire garde, les demandes déjà envoyées et le
formulaire (copie, correction ou effacement, précisions facultatives). POST enregistre la demande
(core/services/family_requests.py), qui prévient les administrateurs habilités par un e-mail sans nom ni coordonnée.

Rien n'est modifié dans les rendez-vous : un administrateur traite la demande depuis la fiche de l'inscrit. Mêmes
protections que les autres pages du lien personnel : lien relu à chaque requête, référence du rendez-vous affiché
contrôlée (`other_booking`), jeton CSRF, limite d'envois par lien.
"""

from urllib.parse import urlencode

from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from core import security, timeutils
from core.models import FamilyRequest, SiteSettings
from core.services import family_requests
from notifications.services import ERASURE_UPCOMING_STATUSES
from personal import display
from personal.forms import PrivacyRequestForm
from personal.views import family_session_required, other_booking, private_page, too_many_attempts

# Envois par lien et par heure : de quoi se reprendre, pas de quoi inonder les administrateurs d'e-mails.
REQUEST_LIMIT = 5
REQUEST_WINDOW_SECONDS = 3600

SENT_MESSAGE = (
    "Votre demande est envoyée au conservatoire. Il vous répondra par e-mail, à l'adresse de vos réservations, "
    "au plus tard le {date}."
)
ALREADY_MESSAGE = (
    "Vous avez déjà envoyé cette demande le {date}. Elle est en cours de traitement : le conservatoire vous répondra "
    "par e-mail."
)

# Phrase qui accompagne chaque choix du formulaire (même ordre que PrivacyRequestForm.CHOICES).
CHOICE_HINTS = {
    FamilyRequest.Kind.ACCESS: "Le conservatoire vous envoie tout ce qu'il garde sur vos rendez-vous.",
    FamilyRequest.Kind.RECTIFICATION: "Par exemple un nom mal écrit, ou un numéro de téléphone qui a changé.",
    FamilyRequest.Kind.ERASURE: "Vos informations sont effacées\u00a0: il ne reste que des statistiques anonymes.",
}


def page_url(booking):
    return f"{reverse('personal:privacy_request')}?{urlencode({'ref': booking.reference})}"


@private_page
@require_http_methods(["GET", "HEAD", "POST"])
@family_session_required
def privacy_request(request, link):
    """Page « Mes données personnelles » : demandes envoyées et formulaire d'une nouvelle demande."""
    mismatch = other_booking(request, link)
    if mismatch is not None:
        return mismatch
    booking = link.booking
    form = PrivacyRequestForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        if not security.allow(f"personal-privacy:{link.pk}", REQUEST_LIMIT, REQUEST_WINDOW_SECONDS):
            return too_many_attempts(request)
        if form.is_valid():
            family_request, created = family_requests.submit(
                booking, form.cleaned_data["demande"], form.cleaned_data["precisions"]
            )
            if created:
                security.log_event(
                    "personal_privacy_request", request, booking=booking.pk, request_kind=family_request.kind
                )
                answer_by = family_requests.answer_by(family_request.created_at)
                messages.success(request, SENT_MESSAGE.format(date=timeutils.format_day(answer_by)))
            else:
                received = timeutils.to_local(family_request.created_at).date()
                messages.info(request, ALREADY_MESSAGE.format(date=timeutils.format_day(received)))
            return redirect(page_url(booking))

    now = timeutils.now()
    bookings = family_requests.family_bookings(booking)
    sent = [
        {
            "label": dict(PrivacyRequestForm.CHOICES)[item.kind],
            "created_at": item.created_at,
            "handled_at": item.handled_at,
            "answer_by": family_requests.answer_by(item.created_at),
        }
        for item in family_requests.of_family(booking)
    ]
    choices = [
        {"value": value, "label": label, "hint": CHOICE_HINTS[value], "id": f"id_demande_{index}"}
        for index, (value, label) in enumerate(PrivacyRequestForm.CHOICES)
    ]
    context = {
        "form": form,
        "choices": choices,
        "chosen": form["demande"].value() or "",
        "summary": display.booking_summary(booking, now),
        "sent": sent,
        "bookings_count": bookings.count(),
        "upcoming_count": bookings.filter(status__in=ERASURE_UPCOMING_STATUSES, ends_at__gt=now).count(),
        "retention_months": SiteSettings.load().retention_months,
    }
    return render(request, "personal/privacy_request.html", context, status=400 if form.errors else 200)
