"""Vues du lien personnel des familles (EF-06, EF-07, ENF-04).

Principe général
----------------
1. La famille clique sur le lien reçu par e-mail : /rendez-vous/<jeton>/.
   Cette adresse ne fait que RECONNAÎTRE le lien, le mémoriser dans la session
   puis rediriger vers /rendez-vous/ : le jeton ne reste ni dans la barre
   d'adresse, ni dans l'historique du navigateur, ni dans les journaux des
   pages suivantes. Elle ne modifie aucun rendez-vous (les antivirus de
   messagerie ouvrent les liens automatiquement : un simple GET ne doit
   jamais déplacer ni annuler quoi que ce soit).
2. Toutes les autres pages lisent le lien dans la session et le RE-VÉRIFIENT à
   chaque requête : si un agent révoque le lien, l'accès s'arrête aussitôt.
3. Aucune adresse ne contient d'identifiant de rendez-vous : on ne peut agir
   que sur le rendez-vous rattaché au lien de la session.
4. Déplacer et annuler se font toujours en deux temps : une page de
   confirmation (GET, sans effet) puis un formulaire POST protégé par le jeton CSRF.
"""

import datetime as dt
from functools import wraps

from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from core import security, timeutils
from core.models import Booking, PersonalLink, SiteSettings
from core.services import availability, blocklist, tokens
from core.services.booking import (
    Actor,
    AddressBlocked,
    BookingError,
    SlotUnavailable,
    VersionConflict,
    cancel_booking,
    family_can_change,
    move_booking,
)
from personal import display
from personal.forms import CancelForm, DayChoiceForm, MoveConfirmForm, SlotChoiceForm

# Clé de session qui mémorise le lien ouvert (son numéro, jamais le jeton lui-même).
SESSION_KEY = "personal_link_id"

# Limitation de débit par adresse IP pour l'ouverture des liens (fenêtre de 10 minutes) :
# - OPEN_LIMIT : toutes les ouvertures, valides ou non ;
# - INVALID_LIMIT : seulement les jetons inconnus, pour empêcher d'en deviner un.
RATE_WINDOW_SECONDS = 600
OPEN_LIMIT = 60
INVALID_LIMIT = 8
# Limitation par lien pour les déplacements et annulations (par heure) : évite qu'un script
# n'inonde le professeur et la famille d'e-mails.
CHANGE_LIMIT = 20
CHANGE_WINDOW_SECONDS = 3600

TEACHER_INACTIVE_MESSAGE = (
    "Ce professeur ne propose plus de rendez-vous en ligne. Contactez le conservatoire pour déplacer ce rendez-vous."
)
# Adresse du rendez-vous sur la liste de blocage (EF-24) : message neutre, sans dire que l'adresse est bloquée.
MOVE_BLOCKED_MESSAGE = "Modification impossible en ligne. Contactez le conservatoire."


# ---------------------------------------------------------------------------
# Outils communs
# ---------------------------------------------------------------------------


def private_page(view):
    """Pages personnelles : jamais mises en cache par le navigateur ni indexées par les moteurs."""
    view = never_cache(view)

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        response["X-Robots-Tag"] = "noindex, nofollow"
        return response

    return wrapper


def find_session_link(request):
    """Lien mémorisé dans la session, s'il est toujours actif : renvoie (lien, raison).

    Le lien est relu en base à chaque requête : un lien révoqué par un agent (ou
    un rendez-vous anonymisé) cesse de fonctionner immédiatement.
    """
    link_id = request.session.get(SESSION_KEY)
    if not link_id:
        return None, "absent"
    link = (
        PersonalLink.objects.select_related("booking", "booking__teacher")
        .filter(pk=link_id, revoked_at__isnull=True, booking__anonymized_at__isnull=True)
        .first()
    )
    if link is None:
        del request.session[SESSION_KEY]
        return None, "revoked"
    return link, ""


def family_session_required(view):
    """Exige une session ouverte avec un lien encore actif ; transmet ce lien à la vue.

    La vue décorée reçoit `link` (PersonalLink) juste après `request`. Elle n'a
    jamais à chercher un rendez-vous elle-même : c'est `link.booking`.
    """

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        link, problem = find_session_link(request)
        if link is None:
            if problem == "absent":
                return render(request, "personal/session_required.html", status=403)
            # Lien révoqué ou rendez-vous disparu : même page que pour un lien inconnu.
            security.log_event("personal_session_refused", request)
            return render(request, "personal/invalid_link.html", status=404)
        return view(request, link, *args, **kwargs)

    return wrapper


def log_move_blocked(request, booking, rule):
    """Trace d'un déplacement refusé (liste de blocage), au plus 3 lignes par rendez-vous et par 10 minutes."""
    if security.allow(f"personal-move-blocked:{booking.pk}", 3, RATE_WINDOW_SECONDS):
        security.log_event("personal_move_blocked", request, booking=booking.pk, rule=rule.pk, rule_kind=rule.kind)


def move_refused_by_blocklist(request, booking):
    """Vrai si l'adresse du rendez-vous est bloquée : message neutre et trace ; la vue renvoie à l'accueil."""
    rule = blocklist.find_rule(booking.email)
    if rule is None:
        return False
    log_move_blocked(request, booking, rule)
    messages.error(request, MOVE_BLOCKED_MESSAGE)
    return True


def too_many_attempts(request):
    """Réponse « trop de tentatives », avec une seule trace dans le journal par fenêtre et par adresse."""
    if security.allow(f"personal-blocked:{request.client_ip}", 1, RATE_WINDOW_SECONDS):
        security.log_event("personal_rate_limited", request)
    response = render(request, "personal/too_many.html", status=429)
    response["Retry-After"] = str(RATE_WINDOW_SECONDS)
    return response


def move_url(day=None, anchor="creneaux"):
    """Adresse de la page de déplacement, éventuellement sur un jour donné."""
    url = reverse("personal:move")
    if day is None:
        return url
    return f"{url}?jour={day.isoformat()}#{anchor}"


# ---------------------------------------------------------------------------
# Ouverture du lien
# ---------------------------------------------------------------------------


@private_page
@require_safe
def open_link(request, token):
    """GET /rendez-vous/<jeton>/ : mémorise le lien dans la session puis redirige sans le jeton."""
    if not security.allow(f"personal-open:{request.client_ip}", OPEN_LIMIT, RATE_WINDOW_SECONDS):
        return too_many_attempts(request)

    link = tokens.resolve(token)
    if link is None or link.booking.anonymized_at is not None:
        if not security.allow(f"personal-invalid:{request.client_ip}", INVALID_LIMIT, RATE_WINDOW_SECONDS):
            return too_many_attempts(request)
        # On ne journalise jamais le jeton reçu, même invalide.
        security.log_event("personal_token_invalid", request)
        # Même réponse pour un lien inconnu, révoqué ou expiré : on ne révèle rien.
        return render(request, "personal/invalid_link.html", status=404)

    # Un second lien ouvert dans la même session remplace le premier.
    request.session[SESSION_KEY] = link.pk
    # Nouvel identifiant de session : une ancienne valeur de cookie ne sert plus à rien.
    request.session.cycle_key()
    PersonalLink.objects.filter(pk=link.pk).update(last_used_at=timezone.now())
    return redirect("personal:home")


# ---------------------------------------------------------------------------
# Consultation
# ---------------------------------------------------------------------------


@private_page
@require_safe
@family_session_required
def home(request, link):
    """GET /rendez-vous/ : « Mon rendez-vous », avec les actions possibles ou l'explication."""
    booking = link.booking
    if booking.never_confirmed:
        # Confirmation par e-mail : réservation en attente, expirée ou annulée avant confirmation.
        from personal.views_confirmation import unconfirmed_home  # import ici : ce module importe celui-ci

        return unconfirmed_home(request, link)
    now = timeutils.now()
    site_settings = SiteSettings.load()
    can_change = family_can_change(booking, now, site_settings)
    context = {
        "summary": display.booking_summary(booking, now),
        "can_change": can_change,
        # Un professeur désactivé ne propose plus de créneaux : le déplacement passe par le conservatoire.
        "can_move": can_change and booking.teacher.active,
        "blocked_reason": "" if can_change else display.change_blocked_reason(booking, site_settings, now),
        "deadline": display.family_deadline(booking, site_settings),
        "has_cutoff": site_settings.family_cutoff_hours > 0,
    }
    return render(request, "personal/home.html", context)


# ---------------------------------------------------------------------------
# Déplacement
# ---------------------------------------------------------------------------


def free_slot_for(booking, starts_at, now, site_settings):
    """Créneau libre qui commence à `starts_at`, pour CE rendez-vous (même professeur, même durée).

    Le créneau actuel du rendez-vous n'est pas proposé : s'y « déplacer » n'aurait aucun sens.
    """
    if starts_at == booking.starts_at:
        return None
    return availability.find_slot(
        booking.teacher,
        starts_at,
        duration=booking.duration,
        now=now,
        exclude_booking_id=booking.pk,
        settings=site_settings,
    )


def week_days(monday, selected_day, slots_by_day, today, last_day):
    """Les sept jours de la semaine, prêts à afficher (lien, nombre de créneaux libres, état)."""
    days = []
    for offset in range(7):
        day = monday + dt.timedelta(days=offset)
        count = len(slots_by_day[day])
        in_range = today <= day <= last_day
        text = f"{timeutils.format_day(day)}, {display.count_label(count)}"
        if day == today:
            text += " (aujourd'hui)"
        days.append(
            {
                "date": day,
                "short_name": timeutils.WEEKDAY_NAMES[day.weekday()][:3],
                "count": count,
                "text": text,
                "selected": day == selected_day,
                "today": day == today,
                "in_range": in_range,
                "url": move_url(day) if in_range else "",
            }
        )
    return days


@private_page
@require_safe
@family_session_required
def move(request, link):
    """GET /rendez-vous/deplacer/ : choix du jour (semaine navigable) puis du créneau."""
    booking = link.booking
    now = timeutils.now()
    site_settings = SiteSettings.load()
    if not family_can_change(booking, now, site_settings):
        messages.error(request, display.change_blocked_reason(booking, site_settings, now))
        return redirect("personal:home")
    if not booking.teacher.active:
        messages.error(request, TEACHER_INACTIVE_MESSAGE)
        return redirect("personal:home")
    if move_refused_by_blocklist(request, booking):
        return redirect("personal:home")

    today = timeutils.local_today(now)
    last_day = today + dt.timedelta(days=site_settings.booking_horizon_days)

    # Jour demandé par la famille (liens du calendrier ou recherche par date).
    form = DayChoiceForm(request.GET if "jour" in request.GET else None, first_day=today, last_day=last_day)
    chosen_day = form.cleaned_data["jour"] if form.is_valid() else None

    # Sans choix : on part du jour du rendez-vous actuel (ou d'aujourd'hui s'il est passé).
    start_day = chosen_day or min(max(today, timeutils.to_local(booking.starts_at).date()), last_day)
    monday = timeutils.monday_of(start_day)
    free_by_day = availability.free_slots_by_day(
        booking.teacher,
        monday,
        monday + dt.timedelta(days=6),
        duration=booking.duration,
        now=now,
        exclude_booking_id=booking.pk,
        settings=site_settings,
    )
    free_by_day = {
        day: [slot for slot in slots if slot.starts_at != booking.starts_at] for day, slots in free_by_day.items()
    }

    selected_day = chosen_day
    if selected_day is None:
        # Aucun jour demandé : on affiche tout de suite le premier jour de la semaine qui a des créneaux.
        selected_day = next((day for day in sorted(free_by_day) if day >= start_day and free_by_day[day]), start_day)

    previous_week = monday - dt.timedelta(days=7)
    next_week = monday + dt.timedelta(days=7)
    context = {
        "summary": display.booking_summary(booking, now),
        "form": form,
        "week_title": display.week_label(monday),
        "days": week_days(monday, selected_day, free_by_day, today, last_day),
        "previous_url": move_url(max(previous_week, today), "disponibilites")
        if previous_week + dt.timedelta(days=6) >= today
        else "",
        "next_url": move_url(next_week, "disponibilites") if next_week <= last_day else "",
        "selected_day": selected_day,
        "slots": free_by_day[selected_day] if today <= selected_day <= last_day else [],
        "first_day": today,
        "last_day": last_day,
    }
    return render(request, "personal/move.html", context)


@private_page
@require_http_methods(["GET", "HEAD", "POST"])
@family_session_required
def move_confirm(request, link):
    """Confirmation d'un déplacement : GET affiche le récapitulatif, POST déplace réellement."""
    booking = link.booking
    now = timeutils.now()
    site_settings = SiteSettings.load()
    if not family_can_change(booking, now, site_settings):
        messages.error(request, display.change_blocked_reason(booking, site_settings, now))
        return redirect("personal:home")
    if not booking.teacher.active:
        messages.error(request, TEACHER_INACTIVE_MESSAGE)
        return redirect("personal:home")
    if move_refused_by_blocklist(request, booking):
        return redirect("personal:home")

    if request.method == "POST":
        return perform_move(request, link, now)

    # GET : récapitulatif seulement, rien n'est enregistré.
    form = SlotChoiceForm(request.GET)
    if not form.is_valid():
        messages.error(request, "Ce créneau n'est pas valide. Choisissez-en un autre.")
        return redirect("personal:move")
    starts_at = form.cleaned_data["creneau"]
    slot = free_slot_for(booking, starts_at, now, site_settings)
    if slot is None:
        messages.error(request, "Ce créneau n'est plus disponible. Choisissez-en un autre.")
        return redirect(move_url(timeutils.to_local(starts_at).date()))
    context = {
        "summary": display.booking_summary(booking, now),
        "slot": slot,
        "slot_day": timeutils.to_local(slot.starts_at).date(),
        "back_url": move_url(timeutils.to_local(slot.starts_at).date()),
    }
    return render(request, "personal/move_confirm.html", context)


def perform_move(request, link, now):
    """Traite le formulaire de confirmation (POST) et déplace le rendez-vous."""
    booking = link.booking
    if not security.allow(f"personal-change:{link.pk}", CHANGE_LIMIT, CHANGE_WINDOW_SECONDS):
        return too_many_attempts(request)
    form = MoveConfirmForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Votre demande n'a pas pu être enregistrée. Choisissez de nouveau un créneau.")
        return redirect("personal:move")
    starts_at = form.cleaned_data["creneau"]
    # Choisir l'horaire déjà occupé par ce rendez-vous n'a pas de sens. Mais si la version a changé, c'est
    # plutôt un double envoi du formulaire (le déplacement a déjà eu lieu) : le service le détectera plus bas.
    if starts_at == booking.starts_at and form.cleaned_data["version"] == booking.version:
        messages.error(request, "Ce créneau est déjà celui de votre rendez-vous. Choisissez un autre horaire.")
        return redirect(move_url(timeutils.to_local(starts_at).date()))

    try:
        move_booking(
            booking_id=booking.pk,
            new_starts_at=starts_at,
            expected_version=form.cleaned_data["version"],
            actor=Actor.family(),
            now=now,
        )
    except SlotUnavailable:
        messages.error(
            request,
            "Ce créneau vient d'être pris. Votre rendez-vous n'a pas été modifié\u00a0: choisissez un autre créneau.",
        )
        return redirect(move_url(timeutils.to_local(starts_at).date()))
    except VersionConflict:
        # Double clic ou deux onglets : si le rendez-vous est déjà au créneau demandé, tout va bien.
        current = Booking.objects.filter(pk=booking.pk).first()
        if current and current.status == Booking.Status.CONFIRMED and current.starts_at == starts_at:
            messages.success(request, "Votre rendez-vous a bien été déplacé.")
        else:
            messages.error(
                request,
                "Ce rendez-vous a été modifié entre-temps. Voici sa version à jour\u00a0: "
                "vérifiez-la avant de recommencer.",
            )
        return redirect("personal:home")
    except AddressBlocked as error:  # adresse bloquée entre l'affichage et la confirmation
        log_move_blocked(request, booking, error.rule)
        messages.error(request, error.message)
        return redirect("personal:home")
    except BookingError as error:
        # Délai dépassé, rendez-vous déjà annulé… : le message du service est clair pour la famille.
        messages.error(request, error.message)
        return redirect("personal:home")

    security.log_event("personal_move", request, booking=booking.pk)
    messages.success(request, "Votre rendez-vous a été déplacé. Un e-mail de confirmation vous a été envoyé.")
    return redirect("personal:home")


# ---------------------------------------------------------------------------
# Annulation
# ---------------------------------------------------------------------------


@private_page
@require_http_methods(["GET", "HEAD", "POST"])
@family_session_required
def cancel(request, link):
    """Annulation : GET affiche la page de confirmation, POST annule réellement."""
    booking = link.booking
    now = timeutils.now()
    site_settings = SiteSettings.load()
    if booking.status == Booking.Status.CANCELLED:
        # Double clic ou page rouverte : le rendez-vous est déjà annulé, on le dit simplement.
        return redirect("personal:cancelled")
    if not family_can_change(booking, now, site_settings):
        messages.error(request, display.change_blocked_reason(booking, site_settings, now))
        return redirect("personal:home")

    if request.method == "POST":
        return perform_cancel(request, link, now)

    context = {"summary": display.booking_summary(booking, now)}
    return render(request, "personal/cancel.html", context)


def perform_cancel(request, link, now):
    """Traite le formulaire de confirmation (POST) et annule le rendez-vous."""
    booking = link.booking
    if not security.allow(f"personal-change:{link.pk}", CHANGE_LIMIT, CHANGE_WINDOW_SECONDS):
        return too_many_attempts(request)
    form = CancelForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Votre demande n'a pas pu être enregistrée. Veuillez recommencer.")
        return redirect("personal:cancel")

    try:
        cancel_booking(
            booking_id=booking.pk,
            expected_version=form.cleaned_data["version"],
            actor=Actor.family(),
            reason="Annulé par la famille",
            now=now,
        )
    except BookingError as error:  # version périmée, délai dépassé, rendez-vous déjà annulé…
        current = Booking.objects.filter(pk=booking.pk).first()
        if current and current.status == Booking.Status.CANCELLED:
            # Déjà annulé (double clic, deuxième onglet) : même résultat que si l'annulation venait de réussir.
            return redirect("personal:cancelled")
        messages.error(request, error.message)
        return redirect("personal:home")

    security.log_event("personal_cancel", request, booking=booking.pk)
    return redirect("personal:cancelled")


@private_page
@require_safe
@family_session_required
def cancelled(request, link):
    """Page « Votre rendez-vous est annulé » (adresse stable : un rechargement ne refait rien)."""
    booking = link.booking
    # Une réservation jamais confirmée (délai dépassé…) n'a pas été annulée par la famille : « Mon rendez-vous »
    # explique ce qui s'est passé.
    if booking.status != Booking.Status.CANCELLED or booking.never_confirmed:
        return redirect("personal:home")
    return render(request, "personal/cancelled.html", {"summary": display.booking_summary(booking)})
