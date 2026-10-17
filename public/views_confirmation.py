"""Confirmation par e-mail des réservations en ligne : page « Vérifiez votre boîte e-mail » et nouvel envoi.

Quand l'administrateur exige la confirmation par e-mail (core/services/confirmation.py), la page « merci » d'une
réservation encore en attente devient « Vérifiez votre boîte e-mail » : elle rappelle l'échéance et propose de
renvoyer l'e-mail.

Le nouvel envoi est un POST (jamais un lien) et retrouve la réservation comme la page « merci » : par la session
(page autonome) ou par le jeton signé et court de l'adresse (version intégrable, sans cookie). Limites
(docs/securite/mesures.md, §3.4) : un envoi toutes les RESEND_INTERVAL secondes par réservation (2 minutes),
RESEND_IP_LIMIT par heure et par adresse IP (10), RESEND_RECIPIENT_LIMIT nouveaux envois par 24 heures vers une même
adresse e-mail, toutes réservations confondues (5), et confirmation.MAX_RESENDS au total par réservation (3, dans le
service).

Ordre des contrôles : le compteur par adresse IP d'abord (il freine les clics répétés) ; puis les refus propres à
la réservation (plus aucun envoi possible, trop tôt) ; le compteur de l'adresse destinataire n'est entamé qu'au
moment d'un VRAI envoi. Sinon, des clics refusés (« attendre ») sur une réservation faite avec l'adresse d'une
famille épuiseraient son budget et lui refuseraient tout renvoi pour sa vraie réservation.
"""

import hashlib

from django.http import HttpResponseRedirect
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_POST

from core import security, timeutils
from core.models import Booking
from core.services import confirmation

from . import protection
from .views import STEP_DONE, base_context, has_several_teachers, is_embed, show_message, url_for

RESEND_INTERVAL = 2 * 60  # au plus un nouvel envoi toutes les 2 minutes pour une même réservation
RESEND_IP_LIMIT = 10  # nouveaux envois par heure et par adresse IP
RESEND_IP_WINDOW = 60 * 60
RESEND_RECIPIENT_LIMIT = 5  # nouveaux envois par 24 heures vers une même adresse, toutes réservations confondues
RESEND_RECIPIENT_WINDOW = 24 * 60 * 60

# Résultat du nouvel envoi, passé dans l'adresse de la page (paramètre « renvoi ») : pas de message en session,
# la version intégrable n'a pas de cookie.
# (réussite ?, texte) ; annoncés aux lecteurs d'écran par role="status".
RESEND_NOTICES = {
    "ok": (True, "Un nouvel e-mail vous a été envoyé. Il peut mettre quelques minutes à arriver."),
    "attendre": (False, "Un e-mail vient d'être envoyé. Patientez quelques minutes avant d'en demander un autre."),
    "limite": (
        False,
        "Vous ne pouvez plus demander de nouvel envoi pour le moment. Vérifiez l'adresse indiquée et vos courriers "
        "indésirables, ou contactez le conservatoire.",
    ),
}


def pending_booking(booking_id):
    """Réservation en ligne encore en attente de confirmation (ou None)."""
    if booking_id is None:
        return None
    return (
        Booking.objects.select_related("teacher")
        .filter(
            pk=booking_id,
            source=Booking.Source.PUBLIC,
            status=Booking.Status.PENDING,
            anonymized_at__isnull=True,
        )
        .first()
    )


def check_email_page(request, booking):
    """Page « Vérifiez votre boîte e-mail » (appelée par public.views.success pour une réservation en attente).

    Version intégrée : on reprend le jeton reçu, sans jamais en fabriquer un nouveau ; la page reste donc consultable
    10 minutes après la réservation, pas davantage (une adresse /integre/merci/?r=… recopiée ailleurs ne peut pas être
    prolongée par des visites ou des renvois successifs).
    """
    embed_token = request.GET.get("r", "") if is_embed(request) else ""
    notice = RESEND_NOTICES.get(request.GET.get("renvoi", ""))
    context = base_context(
        STEP_DONE,
        booking=booking,
        teacher=booking.teacher,
        multiple_teachers=has_several_teachers(),
        deadline=booking.confirm_by,
        overdue=confirmation.is_overdue(booking, timeutils.now()),
        resends_left=confirmation.resends_left(booking),
        notice_ok=bool(notice and notice[0]),
        notice_text=notice[1] if notice else "",
        embed_token=embed_token,
        new_booking_url=url_for(request, "availability", teacher_id=booking.teacher_id),
    )
    return render(request, "public/check_email.html", context)


def _back_to_page(request, result):
    query = {"renvoi": result}
    if is_embed(request):
        query["r"] = request.POST.get("r", "")  # le même jeton (voir check_email_page)
    return HttpResponseRedirect(url_for(request, "success", query))


def _resend(request):
    if is_embed(request):
        if not protection.same_origin_post(request):
            protection.log_throttled(request, "public_origin_refused")
            return show_message(request, 403, "Envoi refusé", "Cette demande ne provient pas de ce service.")
        booking_id = protection.read_success_token(request.POST.get("r"))
    else:
        booking_id = protection.recall_from_session(request)
    booking = pending_booking(booking_id)
    if booking is None:
        # Réservation confirmée, annulée ou page trop ancienne : la page « merci » sait quoi afficher.
        return redirect(url_for(request, "home"))
    if not security.allow(f"public:resend:ip:{protection._ip(request)}", RESEND_IP_LIMIT, RESEND_IP_WINDOW):
        protection.log_throttled(request, "public_rate_limited", scope="nouvel_envoi")
        return _back_to_page(request, "limite")
    now = timeutils.now()
    # Plus aucun envoi possible pour cette réservation (maximum atteint ou échéance passée) : refus sans rien compter.
    if confirmation.resends_left(booking) == 0 or confirmation.is_overdue(booking, now):
        return _back_to_page(request, "limite")
    # Le premier e-mail vient de partir à la réservation : même délai avant le premier nouvel envoi.
    too_soon = (now - booking.created_at).total_seconds() < RESEND_INTERVAL
    if too_soon or not security.allow(f"public:resend:booking:{booking.pk}", 1, RESEND_INTERVAL):
        return _back_to_page(request, "attendre")
    # Par adresse destinataire, toutes réservations confondues : on n'inonde pas la boîte d'un tiers dont l'adresse
    # aurait été saisie plusieurs fois (l'empreinte seule sert de clé, jamais l'adresse). En dernier : seuls les
    # envois réels entament ce compteur (voir l'ordre des contrôles en tête du module).
    recipient = hashlib.sha256(booking.email.encode("utf-8")).hexdigest()[:32]
    if not security.allow(f"public:resend:to:{recipient}", RESEND_RECIPIENT_LIMIT, RESEND_RECIPIENT_WINDOW):
        return _back_to_page(request, "limite")
    if not confirmation.resend_request(booking_id=booking.pk, now=now):
        return _back_to_page(request, "limite")
    security.log_event("public_confirmation_resent", request, booking=booking.pk)
    return _back_to_page(request, "ok")


_resend_with_csrf = csrf_protect(_resend)


@csrf_exempt
@never_cache
@require_POST
def resend(request):
    """Nouvel envoi de la demande de confirmation.

    Comme le formulaire de réservation : contrôle CSRF standard en page autonome ; dans la version intégrable (pas
    de cookie possible), contrôle de l'en-tête « Origin » et jeton signé de la page. Le contrôle est refait à la
    main, jamais supprimé.
    """
    if is_embed(request):
        return _resend(request)
    return _resend_with_csrf(request)
