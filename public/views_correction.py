"""« Corriger l'adresse e-mail » depuis la page « merci » (audit ux-familles#2).

Une adresse mal tapée (« parent@gmial.con ») était acceptée et ne pouvait plus être corrigée en ligne : la famille
ne recevait ni son lien personnel ni les rappels, et le créneau restait occupé. La page « merci » (ou « Vérifiez
votre boîte e-mail ») propose donc de corriger l'adresse, pendant qu'elle est consultable, par le navigateur qui
vient de réserver : la réservation est retrouvée comme pour la page elle-même (session ou jeton signé), jamais par
sa référence.

Une adresse déjà prouvée (réservation confirmée depuis le lien reçu, voir family_email_verified) ne se corrige plus
en ligne : le bloc n'est plus affiché, et un envoi tardif est refusé avec les coordonnées du conservatoire. Une
réservation en attente dont l'échéance de confirmation est passée ne se corrige plus non plus, même avant le passage
du minuteur : elle est annulée aussitôt et la page dit « Le délai de confirmation est dépassé ».

Comme le nouvel envoi de la demande de confirmation (views_confirmation.py) : POST seulement, contrôle CSRF en page
autonome, contrôle de l'origine et jeton de la page dans la version intégrable. Limites : RESEND_IP_LIMIT corrections
par heure et par adresse IP, le compteur d'envois par adresse destinataire (partagé avec le nouvel envoi), et
MAX_FAMILY_EMAIL_CORRECTIONS par réservation (core.services.booking). L'écriture passe par
core.services.booking.correct_family_email.
"""

from django.http import HttpResponseRedirect
from django.shortcuts import redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_POST

from core import security, timeutils
from core.models import Booking
from core.services import confirmation
from core.services.booking import (
    AddressBlocked,
    BookingError,
    ConfirmationOverdue,
    CorrectionRefused,
    EmailAlreadyVerified,
    LimitReached,
    VersionConflict,
    correct_family_email,
    family_email_verified,
)

from . import protection
from .forms import EmailCorrectionForm
from .views import booking_page_url, is_embed, page_booking, page_gone, render_booking_page, show_message, url_for
from .views_confirmation import RESEND_IP_LIMIT, RESEND_IP_WINDOW, recipient_allowed


def _back(request, result, token):
    return HttpResponseRedirect(booking_page_url(request, {"adresse": result}, token))


def _overdue(request, booking, token):
    """Échéance de confirmation passée, minuteur pas encore passé : la réservation est annulée tout de suite (le
    créneau redevient réservable) et la page dit « Le délai de confirmation est dépassé », avec « Réserver de
    nouveau ». La correction n'est pas faite : elle aurait prolongé l'échéance."""
    confirmation.expire_if_overdue(booking_id=booking.pk)
    return HttpResponseRedirect(booking_page_url(request, token=token))


def _correct(request):
    token = request.POST.get("r", "")
    if is_embed(request) and not protection.same_origin_post(request):
        protection.log_throttled(request, "public_origin_refused")
        return show_message(request, 403, "Envoi refusé", "Cette demande ne provient pas de ce service.")
    booking, gone = page_booking(request, token)
    if gone:
        return page_gone(request)
    if booking is None:
        return redirect(url_for(request, "home"))
    if booking.status not in (*Booking.UPCOMING_STATUSES, Booking.Status.CLAIM):
        # Annulée entre-temps (délai de confirmation dépassé…) : la page « merci » explique où elle en est.
        return HttpResponseRedirect(booking_page_url(request, token=token))
    if family_email_verified(booking):
        # Adresse déjà prouvée (réservation confirmée depuis le lien reçu) : seul le conservatoire peut la changer.
        # Refus avant tout compteur : une page restée ouverte n'entame pas les limites de la famille.
        return _back(request, "verifiee", token)
    if booking.status in Booking.AWAITING_STATUSES and confirmation.is_overdue(booking, timeutils.now()):
        # Échéance passée : pas de correction (elle prolongerait l'échéance), ni aucun compteur entamé.
        return _overdue(request, booking, token)
    if not security.allow(f"public:correct:ip:{protection._ip(request)}", RESEND_IP_LIMIT, RESEND_IP_WINDOW):
        protection.log_throttled(request, "public_rate_limited", scope="correction_adresse")
        return _back(request, "limite", token)
    form = EmailCorrectionForm(request.POST)
    if not form.is_valid():
        # La saisie et l'erreur restent affichées sous le récapitulatif.
        return render_booking_page(request, booking, correction_form=form, status=400)
    new_email = form.cleaned_data["email"]
    if not recipient_allowed(new_email):
        return _back(request, "limite", token)
    try:
        booking, changed = correct_family_email(
            booking_id=booking.pk, expected_version=form.cleaned_data["version"], new_email=new_email
        )
    except EmailAlreadyVerified:
        # Confirmée entre la lecture de la page et l'enregistrement.
        return _back(request, "verifiee", token)
    except ConfirmationOverdue:
        # Échéance passée entre la lecture de la page et l'enregistrement (vérifiée sous le verrou).
        return _overdue(request, booking, token)
    except VersionConflict:
        return _back(request, "conflit", token)
    except (LimitReached, AddressBlocked):
        # Même réponse pour le plafond par adresse et la liste de blocage : rien n'est révélé sur l'adresse.
        return _back(request, "impossible", token)
    except (CorrectionRefused, BookingError):
        return _back(request, "limite", token)
    if changed:
        security.log_event("public_email_corrected", request, booking=booking.pk)
    return _back(request, "corrigee", token)


_correct_with_csrf = csrf_protect(_correct)


@csrf_exempt
@never_cache
@require_POST
def correct_email(request):
    """Correction de l'adresse e-mail d'une réservation qui vient d'être faite.

    Page autonome : contrôle CSRF standard. Version intégrable (pas de cookie possible) : contrôle de l'en-tête
    « Origin » et jeton signé de la page. Le contrôle est refait à la main, jamais supprimé.
    """
    if is_embed(request):
        return _correct(request)
    return _correct_with_csrf(request)
