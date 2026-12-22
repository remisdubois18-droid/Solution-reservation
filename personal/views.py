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
3. Aucune adresse ne donne accès à un rendez-vous : on ne peut agir que sur le
   rendez-vous rattaché au lien de la session. Les pages et formulaires portent
   seulement sa RÉFÉRENCE (non secrète), pour vérifier que l'action vise bien le
   rendez-vous affiché : un parent qui a ouvert le lien d'un autre enfant dans un
   autre onglet (le second lien remplace le premier dans la session) n'annule,
   ne déplace ni ne confirme jamais le mauvais rendez-vous (`other_booking`).
4. Déplacer et annuler se font toujours en deux temps : une page de
   confirmation (GET, sans effet) puis un formulaire POST protégé par le jeton CSRF.
"""

import datetime as dt
import re
from functools import wraps
from urllib.parse import urlencode

from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from core import security, timeutils
from core.models import Booking, BookingEvent, PersonalLink, SiteSettings
from core.services import availability, blocklist, priority, tokens
from core.services.booking import (
    Actor,
    AddressBlocked,
    BookingError,
    PriorityAnswerRequired,
    ReplacementRefused,
    SlotUnavailable,
    VersionConflict,
    can_rebook_elsewhere,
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
# Paramètre « erreur » de la page de confirmation après un envoi sans réponse à la question d'un créneau prioritaire.
ANSWER_ERROR = "reponse"
PRIORITY_ANSWER_MESSAGE = (
    "Répondez à la question posée pour ce créneau prioritaire\u00a0: «\u00a0Oui\u00a0» ou «\u00a0Non\u00a0»."
)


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
    if link is None or tokens.link_expired(link.booking):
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


def move_url(day=None, anchor="creneaux", reference=""):
    """Adresse de la page de déplacement, éventuellement sur un jour donné, avec la référence du rendez-vous."""
    url = reverse("personal:move")
    query = {}
    if day is not None:
        query["jour"] = day.isoformat()
    if reference:
        query["ref"] = reference
    if not query:
        return url
    return f"{url}?{urlencode(query)}" + (f"#{anchor}" if day is not None else "")


# Forme d'une référence de rendez-vous (core.models.new_reference) : seule une valeur de cette forme est reprise
# dans la page « Un autre rendez-vous est ouvert ».
REFERENCE_PATTERN = re.compile(r"[A-Z0-9]{6,12}")


def other_booking(request, link):
    """Réponse « un autre rendez-vous est ouvert » si la page envoyée ne concerne pas le rendez-vous de la session.

    Audit complement-securite#1 : la session ne retient que le dernier lien ouvert. Un parent qui ouvre le lien de
    son premier enfant (onglet 1), puis celui du second (onglet 2), puis valide dans l'onglet 1, agissait sur le
    rendez-vous du SECOND. Chaque formulaire (POST) envoie donc la référence du rendez-vous affiché : obligatoire,
    contrôlée avant tout autre contrôle d'état. Les liens (GET) la portent dans « ?ref= » : contrôlée si présente
    (une adresse sans référence, comme un favori, montre le rendez-vous du lien ouvert). Rien n'est modifié ; la page
    dit comment agir sur le bon rendez-vous. Renvoie None si tout concorde.
    """
    source = request.POST if request.method == "POST" else request.GET
    wanted = (source.get("reference" if request.method == "POST" else "ref") or "").strip().upper()
    if wanted == link.booking.reference or (not wanted and request.method != "POST"):
        return None
    if security.allow(f"personal-other-booking:{link.pk}", 3, RATE_WINDOW_SECONDS):
        security.log_event("personal_other_booking", request, booking=link.booking_id)
    context = {
        "summary": display.booking_summary(link.booking),
        "wanted": wanted if REFERENCE_PATTERN.fullmatch(wanted) else "",
    }
    return render(request, "personal/other_booking.html", context, status=409)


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
    # Audit RGP-15 : lien expiré (SiteSettings.personal_link_days après la fin du rendez-vous) : même réponse.
    if link is None or link.booking.anonymized_at is not None or tokens.link_expired(link.booking):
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
    if can_rebook_elsewhere(booking):
        # Rendez-vous remplacé par un élève prioritaire, ou demande prioritaire qui n'a pas abouti : explication et
        # « Choisir un autre créneau » sans rien ressaisir (import ici : ce module importe celui-ci).
        from personal.views_priority import elsewhere_home

        return elsewhere_home(request, link)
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
        # Créneau prioritaire : réponse donnée, et date limite de remplacement d'un « Non » (toujours à jour).
        "priority": priority.priority_of(booking, now),
    }
    return render(request, "personal/home.html", context)


# ---------------------------------------------------------------------------
# Déplacement
# ---------------------------------------------------------------------------


def free_slot_for(booking, starts_at, now, site_settings):
    """Créneau libre qui commence à `starts_at`, pour CE rendez-vous (même professeur), tel qu'il est proposé : sa
    durée est celle de la grille d'arrivée (version 0.7.0-rc2 : 15 minutes le matin, 1 heure l'après-midi…), et le
    rendez-vous déplacé la prend (move_booking avec keep_duration=False).

    Le créneau actuel du rendez-vous n'est pas proposé : s'y « déplacer » n'aurait aucun sens.
    """
    if starts_at == booking.starts_at:
        return None
    return availability.find_slot(
        booking.teacher,
        starts_at,
        now=now,
        exclude_booking_id=booking.pk,
        settings=site_settings,
        include_replaceable=True,
        family=True,
    )


def week_days(monday, selected_day, slots_by_day, today, last_day, reference=""):
    """Les sept jours de la semaine, prêts à afficher (lien, nombre de créneaux libres, état).

    Mêmes informations que la bande des jours de la réservation (public/_day_label.html) : un jour sans créneau libre
    affiche « – » (et n'est pas un lien s'il n'a pas non plus de créneau « Déjà réservé ») ; les créneaux « Déjà
    réservé » ont leur propre chiffre, et la phrase lue reprend les mots des groupes de créneaux.
    """
    days = []
    for offset in range(7):
        day = monday + dt.timedelta(days=offset)
        in_range = today <= day <= last_day
        slots = slots_by_day[day] if in_range else []
        count = len(slots)
        replaceable = sum(1 for slot in slots if slot.is_replaceable)
        counts_text = priority.day_counts_text(count - replaceable, replaceable, priority.audience_of(slots))
        text = f"{timeutils.format_day(day)}, {counts_text}"
        if day == today:
            text += " (aujourd'hui)"
        days.append(
            {
                "date": day,
                "short_name": timeutils.WEEKDAY_NAMES[day.weekday()][:3],
                # Noms attendus par public/_day_label.html (même bande des jours que la réservation).
                "short": timeutils.WEEKDAY_NAMES[day.weekday()][:3],
                "number": day.day,
                "long": timeutils.format_day(day),
                "is_today": day == today,
                "is_selected": day == selected_day,
                "count": count,
                # Créneaux prioritaires déjà réservés, encore possibles pour un élève prioritaire : à part du chiffre
                # visible (« free », créneaux libres seulement) et dits aux lecteurs d'écran.
                "replaceable": replaceable,
                "free": count - replaceable,
                "counts_text": counts_text,
                "text": text,
                "selected": day == selected_day,
                "today": day == today,
                "in_range": in_range,
                "url": move_url(day, reference=reference) if in_range and count else "",
            }
        )
    return days


def first_day_with_free(days, start_day):
    """Jour à afficher sans choix de la famille : le premier jour (à partir de `start_day`) qui a un créneau libre, à
    défaut le premier qui propose un créneau « Déjà réservé », sinon `start_day`."""
    later = [day for day in days if day["date"] >= start_day]
    chosen = next((day for day in later if day["free"]), None) or next((day for day in later if day["count"]), None)
    return chosen["date"] if chosen else start_day


def free_day_link(days, selected_day, next_url):
    """Jour choisi sans créneau libre, mais avec des créneaux « Déjà réservé » : lien vers un jour libre de la semaine
    (à défaut, la semaine suivante), pour qui n'est pas prioritaire. None sinon (public/_slot_list.html)."""
    selected = next((day for day in days if day["date"] == selected_day), None)
    if selected is None or not selected["count"] or selected["free"]:
        return None
    later = [day for day in days if day["date"] > selected_day and day["free"] and day["url"]]
    earlier = [day for day in days if day["date"] < selected_day and day["free"] and day["url"]]
    if later or earlier:
        day = later[0] if later else earlier[-1]  # le jour libre le plus proche, plutôt après
        return {"url": day["url"], "text": f"Voir le {day['long']}\u00a0: {priority.free_count_label(day['free'])}"}
    if next_url:
        return {"url": next_url, "text": "Voir la semaine suivante"}
    return None


@private_page
@require_safe
@family_session_required
def move(request, link):
    """GET /rendez-vous/deplacer/ : choix du jour (semaine navigable) puis du créneau."""
    mismatch = other_booking(request, link)
    if mismatch is not None:
        return mismatch
    booking = link.booking
    reference = booking.reference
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
    # Créneaux tels qu'ils sont proposés aux familles (chacun avec la durée de sa grille).
    free_by_day = availability.free_slots_by_day(
        booking.teacher,
        monday,
        monday + dt.timedelta(days=6),
        now=now,
        exclude_booking_id=booking.pk,
        settings=site_settings,
        include_replaceable=True,
        family=True,
    )
    free_by_day = {
        day: [slot for slot in slots if slot.starts_at != booking.starts_at] for day, slots in free_by_day.items()
    }

    previous_week = monday - dt.timedelta(days=7)
    next_week = monday + dt.timedelta(days=7)
    selected_day = chosen_day
    if selected_day is None:
        # Aucun jour demandé : on affiche tout de suite le premier jour de la semaine qui a des créneaux libres.
        selected_day = first_day_with_free(week_days(monday, None, free_by_day, today, last_day), start_day)
    day_slots = free_by_day[selected_day] if today <= selected_day <= last_day else []
    confirm_base = reverse("personal:move_confirm")
    days = week_days(monday, selected_day, free_by_day, today, last_day, reference)
    next_url = move_url(next_week, "disponibilites", reference) if next_week <= last_day else ""
    context = {
        "summary": display.booking_summary(booking, now),
        "form": form,
        "week_title": display.week_label(monday),
        "days": days,
        # Étoile sous un jour (créneau prioritaire « Déjà réservé ») : expliquée sous la semaine, avec le motif réglé.
        "week_has_replaceable": any(day["replaceable"] for day in days),
        "week_audience": priority.audience_of(
            slot for day in days if day["in_range"] for slot in free_by_day[day["date"]]
        ),
        # Créneaux du jour : libres (prioritaires marqués), puis déjà réservés mais encore possibles pour un élève
        # prioritaire (public/_slot_list.html).
        "shown": priority.slot_groups(
            day_slots, lambda slot: f"{confirm_base}?{urlencode({'creneau': slot.iso, 'ref': reference})}"
        ),
        "previous_url": move_url(max(previous_week, today), "disponibilites", reference)
        if previous_week + dt.timedelta(days=6) >= today
        else "",
        "next_url": next_url,
        "next_free": free_day_link(days, selected_day, next_url),
        "is_current_week": monday == timeutils.monday_of(today),
        "current_week_url": move_url(today, "disponibilites", reference),
        "reference": reference,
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
    mismatch = other_booking(request, link)
    if mismatch is not None:
        return mismatch
    booking = link.booking
    reference = booking.reference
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
        return redirect(move_url(reference=reference))
    starts_at = form.cleaned_data["creneau"]
    slot = free_slot_for(booking, starts_at, now, site_settings)
    if slot is None:
        messages.error(request, "Ce créneau n'est plus disponible. Choisissez-en un autre.")
        return redirect(move_url(timeutils.to_local(starts_at).date(), reference=reference))
    context = {
        "summary": display.booking_summary(booking, now),
        "slot": slot,
        "slot_day": timeutils.to_local(slot.starts_at).date(),
        "back_url": move_url(timeutils.to_local(slot.starts_at).date(), reference=reference),
        # Créneau prioritaire : la question, et ce que la réponse « Non » implique, AVANT de valider.
        "priority_warning": priority.form_warning(slot, now),
        "answer": request.GET.get("reponse", "") if request.GET.get("reponse") in priority.ANSWERS else "",
        # Envoi sans réponse : le message s'affiche aussi DANS la question (groupe marqué en erreur et relié au
        # message), en plus du bandeau d'erreur ; le titre de la page commence par « Erreur : ».
        "answer_error": PRIORITY_ANSWER_MESSAGE if slot.priority and request.GET.get("erreur") == ANSWER_ERROR else "",
    }
    return render(request, "personal/move_confirm.html", context)


def perform_move(request, link, now):
    """Traite le formulaire de confirmation (POST) et déplace le rendez-vous."""
    booking = link.booking
    if not security.allow(f"personal-change:{link.pk}", CHANGE_LIMIT, CHANGE_WINDOW_SECONDS):
        return too_many_attempts(request)
    form = MoveConfirmForm(request.POST)
    reference = booking.reference
    if not form.is_valid():
        messages.error(request, "Votre demande n'a pas pu être enregistrée. Choisissez de nouveau un créneau.")
        return redirect(move_url(reference=reference))
    starts_at = form.cleaned_data["creneau"]
    # Choisir l'horaire déjà occupé par ce rendez-vous n'a pas de sens. Mais si la version a changé, c'est
    # plutôt un double envoi du formulaire (le déplacement a déjà eu lieu) : le service le détectera plus bas.
    if starts_at == booking.starts_at and form.cleaned_data["version"] == booking.version:
        messages.error(request, "Ce créneau est déjà celui de votre rendez-vous. Choisissez un autre horaire.")
        return redirect(move_url(timeutils.to_local(starts_at).date(), reference=reference))

    answer = request.POST.get("priority_answer") or None
    # Sans réponse à la question : retour à la même page, l'erreur affichée dans la question (« erreur=reponse »).
    query = urlencode({"creneau": starts_at.isoformat(), "ref": reference, "erreur": ANSWER_ERROR})
    confirm_again = f"{reverse('personal:move_confirm')}?{query}"
    try:
        moved = move_booking(
            booking_id=booking.pk,
            new_starts_at=starts_at,
            expected_version=form.cleaned_data["version"],
            actor=Actor.family(),
            now=now,
            priority_answer=answer,
            keep_duration=False,
        )
    except PriorityAnswerRequired:
        messages.error(request, PRIORITY_ANSWER_MESSAGE)
        return redirect(confirm_again)
    except ReplacementRefused:
        # Créneau prioritaire déjà réservé, choisi avec « Non » : il faut un autre créneau.
        messages.error(
            request,
            f"Ce créneau est déjà réservé\u00a0: il reste possible seulement pour "
            f"{priority.someone(booking.priority_reason)}. Votre rendez-vous n'a pas été modifié\u00a0: choisissez "
            "un autre créneau.",
        )
        return redirect(move_url(timeutils.to_local(starts_at).date(), reference=reference))
    except SlotUnavailable:
        messages.error(
            request,
            "Ce créneau n'est plus disponible. Votre rendez-vous n'a pas été modifié\u00a0: "
            "choisissez un autre créneau.",
        )
        return redirect(move_url(timeutils.to_local(starts_at).date(), reference=reference))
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

    security.log_event("personal_move", request, booking=booking.pk, **priority.log_detail(moved))
    messages.success(request, "Votre rendez-vous a été déplacé. Un e-mail de confirmation va vous être envoyé.")
    return redirect("personal:home")


# ---------------------------------------------------------------------------
# Annulation
# ---------------------------------------------------------------------------


@private_page
@require_http_methods(["GET", "HEAD", "POST"])
@family_session_required
def cancel(request, link):
    """Annulation : GET affiche la page de confirmation, POST annule réellement.

    Une réservation en attente de confirmation peut aussi être annulée, avant son échéance (audit ux-familles#8) :
    la famille qui s'est trompée libère le créneau tout de suite, sans devoir la confirmer d'abord.
    """
    mismatch = other_booking(request, link)
    if mismatch is not None:
        return mismatch
    booking = link.booking
    now = timeutils.now()
    site_settings = SiteSettings.load()
    if booking.status == Booking.Status.CANCELLED:
        # Double clic ou page rouverte : le rendez-vous est déjà annulé, on le dit simplement.
        return redirect("personal:cancelled")
    pending = family_can_cancel_pending(booking, now)
    if not pending and not family_can_change(booking, now, site_settings):
        messages.error(request, display.change_blocked_reason(booking, site_settings, now))
        return redirect("personal:home")

    if request.method == "POST":
        return perform_cancel(request, link, now, pending)
    return render_cancel(request, booking, now, pending, CancelForm())


def render_cancel(request, booking, now, pending, form):
    """Page « Annuler » : récapitulatif, motif à choisir (avec ses erreurs éventuelles) et confirmation."""
    context = {
        "summary": display.booking_summary(booking, now),
        "pending": pending,
        # Demande prioritaire : elle n'occupe pas le créneau, son annulation ne « libère » donc rien.
        "is_claim": booking.status == Booking.Status.CLAIM,
        "form": form,
        "error_list": form.error_list() if form.is_bound else [],
    }
    return render(request, "personal/cancel.html", context)


def family_can_cancel_pending(booking, now):
    """Vrai pour une réservation (ou une demande prioritaire) en attente de confirmation dont l'échéance n'est pas
    passée."""
    return booking.status in Booking.AWAITING_STATUSES and not (booking.confirm_by and now >= booking.confirm_by)


def cancelled_by_family(booking):
    """Vrai si la dernière annulation de ce rendez-vous vient de la famille (lien personnel)."""
    last = (
        booking.events.filter(action=BookingEvent.Action.CANCELLED).order_by("-at", "-pk").first()
        if booking.status == Booking.Status.CANCELLED
        else None
    )
    return last is not None and last.actor_type == BookingEvent.ActorType.FAMILY


def perform_cancel(request, link, now, pending):
    """Traite le formulaire de confirmation (POST) et annule le rendez-vous, avec le motif choisi (obligatoire)."""
    booking = link.booking
    if not security.allow(f"personal-change:{link.pk}", CHANGE_LIMIT, CHANGE_WINDOW_SECONDS):
        return too_many_attempts(request)
    form = CancelForm(request.POST)
    if not form.is_valid():
        if form.has_error("version"):
            messages.error(request, "Votre demande n'a pas pu être enregistrée. Veuillez recommencer.")
            return redirect(f"{reverse('personal:cancel')}?{urlencode({'ref': booking.reference})}")
        if form.cleaned_data["version"] != booking.version:
            # Rendez-vous modifié depuis l'affichage : même réponse que si l'annulation avait été tentée, plutôt qu'une
            # page qui montrerait en silence la nouvelle version à confirmer.
            messages.error(request, VersionConflict.message)
            return redirect("personal:home")
        # Motif manquant ou à préciser : la page revient avec le message, le choix déjà fait reste coché.
        return render_cancel(request, booking, now, pending, form)

    try:
        cancel_booking(
            booking_id=booking.pk,
            expected_version=form.cleaned_data["version"],
            actor=Actor.family(),
            reason=form.reason(),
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
    if booking.status != Booking.Status.CANCELLED:
        return redirect("personal:home")
    # Une réservation jamais confirmée n'est « annulée par vous » que si la famille l'a annulée elle-même ; sinon
    # (délai dépassé, annulation par le conservatoire) « Mon rendez-vous » explique ce qui s'est passé.
    never_confirmed = booking.never_confirmed
    if never_confirmed and not cancelled_by_family(booking):
        return redirect("personal:home")
    context = {
        "summary": display.booking_summary(booking),
        "email_sent": not never_confirmed,
        "was_claim": never_confirmed and priority.was_claim(booking),
    }
    return render(request, "personal/cancelled.html", context)
