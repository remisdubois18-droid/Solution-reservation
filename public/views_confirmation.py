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
from core.services import availability, confirmation, priority

from . import protection
from .views import (
    STEP_DONE,
    base_context,
    booking_page_url,
    correction_context,
    email_state,
    has_several_teachers,
    is_embed,
    page_booking,
    page_gone,
    prefill_data,
    render_booking_page,
    show_message,
    url_for,
)

RESEND_INTERVAL = 2 * 60  # au plus un nouvel envoi toutes les 2 minutes pour une même réservation
RESEND_IP_LIMIT = 10  # nouveaux envois par heure et par adresse IP
RESEND_IP_WINDOW = 60 * 60
RESEND_RECIPIENT_LIMIT = 5  # nouveaux envois par 24 heures vers une même adresse, toutes réservations confondues
RESEND_RECIPIENT_WINDOW = 24 * 60 * 60

# Résultat du nouvel envoi, passé dans l'adresse de la page (paramètre « renvoi ») : pas de message en session,
# la version intégrable n'a pas de cookie.
# (réussite ?, texte) ; annoncés aux lecteurs d'écran par role="status".
RESEND_NOTICES = {
    # Le nouvel envoi est mis en file (envoi par le minuteur, chaque minute) : jamais « envoyé » à cet instant.
    "ok": (True, "Un nouvel e-mail va vous être envoyé. Il arrive en général en quelques minutes."),
    "attendre": (False, "Un e-mail est déjà en route. Patientez quelques minutes avant d'en demander un autre."),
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
            status__in=Booking.AWAITING_STATUSES,
            anonymized_at__isnull=True,
        )
        .first()
    )


def rebook_url(request, booking, now):
    """« Réserver de nouveau » : le formulaire du même créneau s'il est encore libre, sinon les disponibilités."""
    teacher = booking.teacher
    if not teacher.active:
        return url_for(request, "home")
    if booking.starts_at > now:
        # Demande prioritaire expirée : le créneau peut encore être occupé par un rendez-vous « Non » remplaçable.
        slot = availability.find_slot(
            teacher, booking.starts_at, now=now, include_replaceable=booking.priority_answer == "yes", for_family=True
        )
        if slot is not None:
            return url_for(request, "booking_form", {"debut": slot.iso}, teacher_id=teacher.pk)
    return url_for(request, "availability", teacher_id=teacher.pk)


def check_email_page(request, booking, *, correction_form=None, status=200):
    """Page « Vérifiez votre boîte e-mail » (appelée par public.views pour une réservation à confirmer).

    Version intégrée : on reprend le jeton reçu, sans jamais en fabriquer un nouveau (une adresse /integre/merci/?r=…
    recopiée ailleurs ne peut pas être prolongée par des visites ou des renvois successifs). La page reste
    consultable jusqu'à l'échéance de confirmation, plus une marge (protection.page_open).

    Échéance passée : la page le dit dès son titre, sans le mode d'emploi de la confirmation, et propose « Réserver
    de nouveau » (même créneau s'il est encore libre). Si le minuteur n'est pas encore passé, la réservation est
    annulée tout de suite, comme à l'ouverture du lien personnel, pour que le créneau soit de nouveau réservable.
    """
    now = timeutils.now()
    if booking.status in Booking.AWAITING_STATUSES and confirmation.is_overdue(booking, now):
        booking = confirmation.expire_if_overdue(booking_id=booking.pk, now=now)
    state = confirmation.outcome_of(booking)
    # Demande prioritaire : elle n'a jamais occupé le créneau, son annulation ne l'a donc pas « libéré ».
    was_claim = priority.was_claim(booking)
    if state == confirmation.CANCELLED:
        return show_message(
            request,
            200,
            "Cette demande est annulée" if was_claim else "Cette réservation est annulée",
            "Vous pouvez choisir un autre créneau quand vous le souhaitez."
            if was_claim
            else "Le créneau a été libéré. Vous pouvez choisir un autre créneau quand vous le souhaitez.",
        )
    if state == confirmation.ALREADY_CONFIRMED:
        return render_booking_page(request, booking, correction_form=correction_form, status=status)
    expired = state == confirmation.EXPIRED
    notice = RESEND_NOTICES.get(request.GET.get("renvoi", ""))
    # Demande prioritaire : ce que donnerait sa confirmation maintenant (booking.confirm_claim). Encore possible : la
    # date limite de remplacement de l'élève inscrit, si elle tombe avant l'échéance. Plus possible (date limite
    # passée, autre élève prioritaire…) : confirmer annulerait la demande ; la page le dit et propose tout de suite un
    # autre créneau, sans le mode d'emploi de la confirmation. Rien n'est changé à la demande.
    prospect = (
        availability.claim_prospect(booking, now)
        if booking.status == Booking.Status.CLAIM and not expired
        else availability.ClaimProspect(True)
    )
    context = base_context(
        STEP_DONE,
        booking=booking,
        teacher=booking.teacher,
        multiple_teachers=has_several_teachers(),
        deadline=booking.confirm_by,
        overdue=expired,
        was_claim=was_claim,
        claim_until=prospect.until if prospect.possible else None,
        claim_lost=prospect.lost,
        claim_closed_at=prospect.until if prospect.lost else None,
        # Le créneau n'est proposé à d'autres familles après l'échéance que si elle tombe avant son début
        # (confirmation.deadline_for : jamais au-delà du début du rendez-vous).
        deadline_before_start=booking.confirm_by is not None and booking.confirm_by < booking.starts_at,
        email_state=email_state(booking),
        resends_left=0 if expired else confirmation.resends_left(booking),
        notice_ok=bool(notice and notice[0]),
        notice_text=notice[1] if notice else "",
        new_booking_url=url_for(request, "availability", teacher_id=booking.teacher_id),
        rebook_url=rebook_url(request, booking, now) if expired else "",
        prefill=prefill_data(booking, all_fields=expired or prospect.lost),
        **correction_context(request, booking, correction_form),
    )
    return render(request, "public/check_email.html", context, status=status)


def _back_to_page(request, result, token=""):
    return HttpResponseRedirect(booking_page_url(request, {"renvoi": result}, token))


def _resend(request):
    token = request.POST.get("r", "")
    if is_embed(request) and not protection.same_origin_post(request):
        protection.log_throttled(request, "public_origin_refused")
        return show_message(request, 403, "Envoi refusé", "Cette demande ne provient pas de ce service.")
    booking, gone = page_booking(request, token)
    if gone:
        # Page restée ouverte trop longtemps : on le dit, au lieu de renvoyer sans un mot vers l'accueil.
        return page_gone(request)
    if booking is None:
        return redirect(url_for(request, "home"))
    if booking.status not in Booking.AWAITING_STATUSES:
        # Réservation confirmée ou annulée entre-temps : la page « merci » explique où elle en est.
        return HttpResponseRedirect(booking_page_url(request, token=token))
    if not security.allow(f"public:resend:ip:{protection._ip(request)}", RESEND_IP_LIMIT, RESEND_IP_WINDOW):
        protection.log_throttled(request, "public_rate_limited", scope="nouvel_envoi")
        return _back_to_page(request, "limite", token)
    now = timeutils.now()
    # Plus aucun envoi possible pour cette réservation (maximum atteint ou échéance passée) : refus sans rien compter.
    if confirmation.resends_left(booking) == 0 or confirmation.is_overdue(booking, now):
        return _back_to_page(request, "limite", token)
    # Le premier e-mail vient de partir à la réservation : même délai avant le premier nouvel envoi.
    too_soon = (now - booking.created_at).total_seconds() < RESEND_INTERVAL
    if too_soon or not security.allow(f"public:resend:booking:{booking.pk}", 1, RESEND_INTERVAL):
        return _back_to_page(request, "attendre", token)
    # Par adresse destinataire, toutes réservations confondues : on n'inonde pas la boîte d'un tiers dont l'adresse
    # aurait été saisie plusieurs fois (l'empreinte seule sert de clé, jamais l'adresse). En dernier : seuls les
    # envois réels entament ce compteur (voir l'ordre des contrôles en tête du module).
    if not recipient_allowed(booking.email):
        return _back_to_page(request, "limite", token)
    if not confirmation.resend_request(booking_id=booking.pk, now=now):
        return _back_to_page(request, "limite", token)
    security.log_event("public_confirmation_resent", request, booking=booking.pk)
    return _back_to_page(request, "ok", token)


def recipient_allowed(address):
    """Compteur des envois vers une même adresse (24 heures, toutes réservations et corrections confondues)."""
    recipient = hashlib.sha256(address.encode("utf-8")).hexdigest()[:32]
    return security.allow(f"public:resend:to:{recipient}", RESEND_RECIPIENT_LIMIT, RESEND_RECIPIENT_WINDOW)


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
