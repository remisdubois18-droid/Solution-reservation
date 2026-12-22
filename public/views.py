"""Vues du parcours public de réservation (EF-01 à EF-09).

Les mêmes vues servent deux adresses :
- la page autonome (espace de noms « public »),
- la version intégrable dans le site d'un tiers (espace de noms « embed », /integre/).

Ne codez jamais une adresse en dur : utilisez `url_for()` dans les vues et
`{% url 'public:…' %}` dans les gabarits. Django choisit tout seul l'espace de
noms de la page en cours, donc tous les liens restent dans /integre/ quand
la page est intégrée.

Le parcours : accueil (choix du professeur) → disponibilités (choix du
créneau) → formulaire de l'élève → page de confirmation. Rien n'est
enregistré avant l'envoi du formulaire.
"""

import datetime as dt

from django.http import HttpResponseRedirect
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import urlencode
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_http_methods, require_safe

from core import antirobot, instruments, security, timeutils
from core.models import Booking, Instrument, OutboundEmail, SiteSettings, Teacher
from core.services import availability as availability_service
from core.services import confirmation, priority
from core.services.booking import (
    AddressBlocked,
    BookingError,
    LimitReached,
    PriorityAnswerRequired,
    SlotUnavailable,
    create_booking,
    family_email_verified,
)

from . import planning, protection
from .forms import BookingForm, EmailCorrectionForm

# Nom du champ piège (honeypot) : invisible pour les familles, rempli par les robots.
HONEYPOT_FIELD = "site_web"

STEP_LABELS = ["Professeur", "Disponibilités", "L'élève", "Réservation"]
STEP_TEACHER, STEP_SLOT, STEP_STUDENT, STEP_DONE = range(4)

# Messages affichés en haut du formulaire quand la réservation n'a pas abouti.
# "contact" = afficher aussi les coordonnées du conservatoire, après le début de phrase donné (voir plus bas).
# \u00a0 est l'espace insécable : en français, elle évite qu'un deux-points se retrouve seul en début de ligne.
# « Réservé » sans dire par qui : la famille peut être celle qui l'occupe déjà (même créneau réservé une seconde fois
# avec une adresse corrigée). Ce cas, reconnu par la session, a son propre message (NOTICE_SLOT_YOURS).
NOTICE_SLOT_TAKEN = {
    "title": "Ce créneau n'est plus disponible",
    "text": "Il vient d'être réservé ou n'est plus ouvert. "
    "Vos informations sont conservées\u00a0: choisissez un autre créneau ci-dessous.",
}
NOTICE_SLOT_TAKEN_NO_ALTERNATIVE = {
    "title": "Ce créneau n'est plus disponible",
    "text": "Il vient d'être réservé ou n'est plus ouvert, et aucun autre créneau n'est "
    "libre prochainement pour ce professeur. Aucune réservation n'a été enregistrée.",
}
NOTICE_SLOT_YOURS = {
    "title": "Vous avez déjà réservé ce créneau",
    "text": "Votre réservation de ce créneau est bien enregistrée. Ouvrez-la pour la vérifier\u00a0: vous pourrez "
    "y corriger l'adresse e-mail si elle est fausse. Pour un autre élève, choisissez un autre créneau ci-dessous.",
}
# Valeur de « contact » : début de la phrase qui renvoie vers le conservatoire, complétée par le composant commun
# resco/_contact.html (« …, contactez le conservatoire : » et ses coordonnées, ou « …, adressez-vous directement au
# conservatoire. » si aucune n'est renseignée).
# Preuve anti-robot absente, périmée ou déjà utilisée : le plus souvent, une page restée ouverte longtemps. Le texte
# dit quoi faire, sans jargon ; le cas « navigateur sans JavaScript » est expliqué dans le formulaire (<noscript>).
NOTICE_VERIFICATION = {
    "title": "Votre réservation n'est pas encore enregistrée",
    "text": "La page est restée ouverte longtemps, ou la vérification automatique n'a pas eu le temps de se terminer. "
    "Vos informations sont conservées\u00a0: appuyez de nouveau sur «\u00a0{button}\u00a0».",
    "contact": "Si ce message revient",
}
NOTICE_RATE_LIMIT = {
    "title": "Trop de tentatives depuis votre connexion",
    "text": "Pour protéger le service, le nombre de réservations par heure est limité. "
    "Vos informations sont conservées\u00a0: réessayez un peu plus tard.",
    "contact": "Pour réserver sans attendre",
}
NOTICE_EXPIRED = {
    "title": "Le formulaire est resté ouvert trop longtemps",
    "text": "Par sécurité, il a été renouvelé. Vos informations sont conservées\u00a0: "
    "vérifiez-les puis appuyez de nouveau sur «\u00a0{button}\u00a0».",
}
NOTICE_ALREADY_USED = {
    "title": "Cette demande a déjà été traitée",
    "text": "Le rendez-vous correspondant a été annulé depuis. Si vous souhaitez réserver à nouveau, "
    "appuyez de nouveau sur «\u00a0{button}\u00a0»\u00a0: vos informations sont conservées.",
}
# Volontairement vague : ce message ne doit pas révéler si une adresse e-mail a déjà des rendez-vous.
NOTICE_LIMIT_REACHED = {
    "title": "Réservation impossible en ligne pour le moment",
    "text": "Nous ne pouvons pas enregistrer cette réservation en ligne.",
    "contact": "Pour organiser votre rendez-vous",
}
# Adresse ou domaine de la liste de blocage (EF-24) : exactement le même message que ci-dessus, pour que la
# famille (ou le robot) ne puisse pas savoir que son adresse est bloquée.
NOTICE_BLOCKED = NOTICE_LIMIT_REACHED
NOTICE_GENERIC = {
    "title": "La réservation n'a pas pu être enregistrée",
    "text": "Aucun rendez-vous n'a été créé. Vos informations sont conservées\u00a0: réessayez.",
    "contact": "Si le problème continue",
}
NOTICE_PICK_SLOT = {
    "title": "Aucun créneau choisi",
    "text": "Sélectionnez l'un des créneaux proposés, puis validez.",
}


def priority_only_notice(slot):
    """Créneau prioritaire déjà réservé, choisi avec la réponse « Non » : il faut choisir un autre créneau."""
    return {
        "title": "Ce créneau n'est possible que pour un élève prioritaire",
        "text": f"Il est déjà réservé\u00a0; il reste possible seulement pour {slot.priority_someone}. "
        "Vos informations sont conservées\u00a0: choisissez un autre créneau ci-dessous.",
    }


def priority_warning(slot, now=None, *, on_confirmation=False):
    """Phrase sous la question d'un créneau prioritaire (core.services.priority.form_warning).

    `on_confirmation` : la confirmation par e-mail est exigée ; un créneau « Déjà réservé » choisi avec « Oui » n'est
    alors attribué qu'à la confirmation, s'il peut encore l'être (demande prioritaire).
    """
    return priority.form_warning(slot, now or timeutils.now(), on_confirmation=on_confirmation)


# Bouton d'envoi du formulaire : il annonce ce qui se passe vraiment au clic.
SUBMIT_NOW = "Confirmer la réservation"  # réservation enregistrée tout de suite
SUBMIT_BY_EMAIL = "Recevoir le lien de confirmation"  # confirmation par e-mail exigée : un e-mail part d'abord


def submit_label(site_settings):
    """Libellé du bouton d'envoi : réservation enregistrée au clic, ou à confirmer d'abord par e-mail."""
    return SUBMIT_BY_EMAIL if site_settings.require_email_confirmation else SUBMIT_NOW


def delay_label(minutes):
    """« 30 minutes », « 1 heure », « 1 heure et 30 minutes », « 24 heures »."""
    hours, rest = divmod(int(minutes), 60)
    parts = []
    if hours:
        parts.append("1 heure" if hours == 1 else f"{hours} heures")
    if rest or not hours:
        parts.append(f"{rest} minute{'s' if rest > 1 else ''}")
    return " et ".join(parts)


# État de l'e-mail que la famille attend (OutboundEmail) : un e-mail EN FILE n'est jamais annoncé comme envoyé.
EMAIL_SENT, EMAIL_QUEUED, EMAIL_FAILED = "sent", "queued", "failed"
FAMILY_BOOKING_KINDS = ("family_confirmation", "family_confirm_request")


def email_state(booking):
    """« sent », « queued » ou « failed » : dernier e-mail de confirmation (ou de demande de confirmation) de cette
    réservation vers son adresse actuelle. Les e-mails partent par la file d'envoi (minuteur, chaque minute) : juste
    après la réservation, il est presque toujours « queued » ; la page le dit ainsi au lieu d'annoncer un envoi
    qui n'a pas encore eu lieu."""
    email = (
        OutboundEmail.objects.filter(booking=booking, to_address=booking.email, kind__in=FAMILY_BOOKING_KINDS)
        .exclude(status=OutboundEmail.Status.CANCELLED)
        .order_by("-created_at", "-pk")
        .first()
    )
    if email is None or email.status == OutboundEmail.Status.PENDING:
        return EMAIL_QUEUED
    return EMAIL_SENT if email.status == OutboundEmail.Status.SENT else EMAIL_FAILED


def slot_items(slots, url_of):
    """Créneaux d'une journée prêts à afficher (core.services.priority.slot_groups)."""
    return priority.slot_groups(slots, url_of)


# ---------------------------------------------------------------------------
# Petits outils communs
# ---------------------------------------------------------------------------


def is_embed(request):
    """Vrai si la page est affichée par la version intégrable (/integre/)."""
    return request.resolver_match.namespace == "embed"


def url_for(request, name, query=None, **kwargs):
    """Adresse d'une page du parcours, dans l'espace de noms de la page en cours.

    `query` est un dictionnaire de paramètres d'adresse ; `kwargs` les
    arguments du chemin (teacher_id…). `redirect("public:…")` ne convient pas
    ici : il ignorerait l'espace de noms et renverrait vers /… depuis /integre/.
    """
    url = reverse(f"public:{name}", kwargs=kwargs, current_app=request.resolver_match.namespace)
    return f"{url}?{urlencode(query)}" if query else url


def get_active_teacher(teacher_id):
    """Professeur proposé au public, ou None (professeur inconnu ou désactivé)."""
    return Teacher.objects.filter(pk=teacher_id, active=True).first()


def teacher_not_found(request):
    """Réponse 404 propre au parcours : le lien de retour reste dans l'espace de noms de la page en cours.

    La page 404 générale du site renverrait vers « / », qui ne peut pas s'afficher dans une iframe.
    """
    return show_message(
        request,
        404,
        "Professeur introuvable",
        "Ce professeur n'existe pas ou ne propose plus de rendez-vous en ligne.",
    )


def has_several_teachers():
    """Vrai s'il y a plusieurs professeurs actifs : « Changer de professeur » n'a de sens que dans ce cas."""
    return Teacher.objects.filter(active=True).count() > 1


def booking_period(site_settings):
    """(aujourd'hui, dernier jour réservable) en heure de Paris."""
    today = timeutils.local_today()
    return today, today + dt.timedelta(days=site_settings.booking_horizon_days)


def steps_for(current):
    """Les 4 étapes du fil d'Ariane avec leur état (terminée, en cours ou à venir)."""
    steps = []
    for index, label in enumerate(STEP_LABELS):
        state = "complete" if index < current else "active" if index == current else ""
        steps.append({"number": index + 1, "label": label, "state": state})
    return steps


def base_context(current_step, **extra):
    context = {"steps": steps_for(current_step)}
    context.update(extra)
    return context


def show_message(request, status, title, text, extra_headers=None):
    """Page de message simple (trop de demandes, envoi refusé…)."""
    response = render(request, "public/message.html", {"title": title, "text": text}, status=status)
    for header, value in (extra_headers or {}).items():
        response[header] = value
    return response


def too_many_requests(request):
    return show_message(
        request,
        429,
        "Trop de demandes",
        "Vous avez consulté ce service très souvent en peu de temps. Patientez quelques minutes avant de réessayer.",
        {"Retry-After": str(protection.CONSULT_WINDOW)},
    )


# ---------------------------------------------------------------------------
# Étape 1 : choix du professeur
# ---------------------------------------------------------------------------


@require_safe
def home(request):
    """Liste des professeurs actifs. Avec un seul professeur, l'étape est validée automatiquement."""
    teachers = list(Teacher.objects.filter(active=True))
    if len(teachers) == 1:
        return redirect(url_for(request, "availability", teacher_id=teachers[0].pk))
    return render(request, "public/home.html", base_context(STEP_TEACHER, teachers=teachers))


# ---------------------------------------------------------------------------
# Étape 2 : disponibilités
# ---------------------------------------------------------------------------


@never_cache
@require_safe
def availability(request, teacher_id):
    """Semaine de disponibilités d'un professeur, jour choisi et liste de ses créneaux libres."""
    teacher = get_active_teacher(teacher_id)
    if teacher is None:
        return teacher_not_found(request)
    if not protection.consult_allowed(request):
        return too_many_requests(request)
    site_settings = SiteSettings.load()
    today, last_day = booking_period(site_settings)

    week_start = planning.requested_week(request.GET, today, last_day)
    week_days = [week_start + dt.timedelta(days=offset) for offset in range(7)]
    # Une seule passe de calcul pour toute la semaine (trois requêtes SQL en tout). Les créneaux prioritaires déjà
    # réservés avec « Non » et encore remplaçables sont proposés aussi, présentés à part (core/services/priority.py).
    slots_by_day = availability_service.free_slots_by_day(
        teacher, week_days[0], week_days[-1], settings=site_settings, include_replaceable=True, family=True
    )
    # Hors période réservable (jours passés, au-delà de l'horizon) il n'y a jamais de créneau.
    shown_by_day = {day: slots_by_day[day] if today <= day <= last_day else [] for day in week_days}
    counts = {day: len(shown_by_day[day]) for day in week_days}
    # Créneaux « Déjà réservé » (possibles seulement pour un élève prioritaire) et créneaux vraiment libres : comptés à
    # part partout (case du jour, phrase lue, titres des groupes), avec les mêmes mots (core/services/priority.py).
    reserved_counts = {day: sum(1 for slot in shown_by_day[day] if slot.is_replaceable) for day in week_days}
    free_counts = {day: counts[day] - reserved_counts[day] for day in week_days}

    selected_day = planning.requested_day(request.GET, week_start)
    if selected_day is not None and not today <= selected_day <= last_day:
        selected_day = None
    if selected_day is None:
        # Par défaut, le premier jour de la semaine qui a des créneaux libres ; à défaut, le premier qui propose un
        # créneau « Déjà réservé » (seul cas où un élève prioritaire peut encore réserver cette semaine).
        selected_day = next((day for day in week_days if free_counts[day]), None) or next(
            (day for day in week_days if counts[day]), None
        )

    def day_url(day):
        query = {"semaine": week_start.isoformat(), "jour": day.isoformat()}
        return url_for(request, "availability", query, teacher_id=teacher.pk) + "#creneaux"

    days = [
        {
            "date": day,
            "short": timeutils.WEEKDAY_NAMES[day.weekday()][:3],
            "long": timeutils.format_day(day, with_year=False),
            "number": day.day,
            "count": counts[day],
            "replaceable": reserved_counts[day],
            # Chiffre visible sous le jour : créneaux libres seulement ; les créneaux « Déjà réservé » ont leur propre
            # chiffre, après une étoile (public/_day_label.html).
            "free": free_counts[day],
            "counts_text": priority.day_counts_text(
                free_counts[day], reserved_counts[day], priority.audience_of(shown_by_day[day])
            ),
            "is_today": day == today,
            "is_selected": day == selected_day,
            "url": day_url(day) if counts[day] else None,
        }
        for day in week_days
    ]

    slots = []
    if selected_day is not None and counts[selected_day]:
        slots = shown_by_day[selected_day]
    shown = slot_items(slots, lambda slot: url_for(request, "booking_form", {"debut": slot.iso}, teacher_id=teacher.pk))

    first_monday = timeutils.monday_of(today)
    is_current_week = week_start == first_monday
    previous_url = None
    if week_start > first_monday:
        previous_url = url_for(
            request, "availability", {"semaine": (week_start - dt.timedelta(days=7)).isoformat()}, teacher_id=teacher.pk
        )
    next_url = None
    if week_start + dt.timedelta(days=7) <= last_day:
        next_url = url_for(
            request, "availability", {"semaine": (week_start + dt.timedelta(days=7)).isoformat()}, teacher_id=teacher.pk
        )

    # Aucun créneau LIBRE cette semaine : on cherche la prochaine semaine qui en a. Le raccourci est aussi proposé quand
    # la semaine n'a plus que des créneaux « Déjà réservé » : ils ne servent qu'aux élèves prioritaires.
    week_has_free = any(free_counts.values())
    next_week = None
    if not week_has_free:
        monday = planning.next_week_with_slots(teacher, week_start + dt.timedelta(days=7), last_day, site_settings)
        if monday is not None:
            next_week = {
                "label": planning.week_label(monday),
                "url": url_for(request, "availability", {"semaine": monday.isoformat()}, teacher_id=teacher.pk),
            }
    # Jour choisi sans créneau libre (seulement des créneaux « Déjà réservé ») : lien vers un jour libre de la semaine.
    next_free = None
    if selected_day is not None and counts[selected_day] and not free_counts[selected_day] and week_has_free:
        later = [day for day in week_days if day > selected_day and free_counts[day]]
        earlier = [day for day in week_days if day < selected_day and free_counts[day]]
        day = later[0] if later else earlier[-1]  # le jour libre le plus proche, plutôt après
        next_free = {
            "url": day_url(day),
            "text": f"Voir le {timeutils.format_day(day, with_year=False)}\u00a0: "
            f"{priority.free_count_label(free_counts[day])}",
        }

    context = base_context(
        STEP_SLOT,
        teacher=teacher,
        multiple_teachers=has_several_teachers(),
        week_title=f"Semaine du {planning.week_label(week_start)}",
        days=days,
        selected_day=selected_day,
        slots=shown["free"] + shown["replaceable"],
        shown=shown,
        previous_url=previous_url,
        next_url=next_url,
        current_week_url=url_for(request, "availability", teacher_id=teacher.pk),
        is_current_week=is_current_week,
        next_week=next_week,
        next_free=next_free,
        week_has_slots=any(counts.values()),
        week_has_free=week_has_free,
        # Seulement des créneaux « Déjà réservé » cette semaine : la page le dit une fois, pour la semaine (prochaine
        # semaine libre, ou coordonnées du conservatoire s'il n'y en a plus), pas de nouveau pour le jour.
        week_notice=any(counts.values()) and not week_has_free,
        # Étoile sous un jour (créneau prioritaire « Déjà réservé ») : expliquée sous la semaine, avec le motif réglé.
        week_has_replaceable=any(day["replaceable"] for day in days),
        week_audience=priority.audience_of(slot for day in week_days for slot in shown_by_day[day]),
        date_min=today.isoformat(),
        date_max=last_day.isoformat(),
        horizon_label=timeutils.format_day(last_day),
        date_value=(selected_day or max(week_start, today)).isoformat(),
        date_notice=planning.date_notice(request.GET, today, last_day),
    )
    return render(request, "public/availability.html", context)


# ---------------------------------------------------------------------------
# Étape 3 : formulaire de l'élève, puis enregistrement
# ---------------------------------------------------------------------------


def _initial_form(post):
    """Formulaire non validé qui reprend les saisies, sans afficher d'erreur."""
    return BookingForm(initial={name: post.get(name, "") for name in BookingForm.base_fields})


def _render_form(request, teacher, form, site_settings, *, starts_at=None, lost_start=None, notice=None, status=200):
    """Affiche le formulaire avec le récapitulatif du créneau.

    - `starts_at` : créneau demandé. S'il n'est plus libre, on affiche le
      message « créneau plus disponible » et des créneaux proches.
    - `lost_start` : créneau que l'on sait déjà indisponible (conflit à l'enregistrement).
    Sans créneau valide, la famille choisit un autre créneau : ses saisies sont conservées.
    """
    slot = None
    if starts_at is not None:
        slot = availability_service.find_slot(
            teacher, starts_at, settings=site_settings, include_replaceable=True, family=True
        )
        if slot is None:
            lost_start, notice = starts_at, NOTICE_SLOT_TAKEN
    if lost_start is not None and notice is NOTICE_SLOT_TAKEN and _own_recent_booking(request, teacher, lost_start):
        notice = {**NOTICE_SLOT_YOURS, "link": {"url": url_for(request, "success"), "label": "Voir ma réservation"}}
    today, last_day = booking_period(site_settings)

    alternatives = []
    back_query = None
    if slot is not None:
        day = timeutils.to_local(slot.starts_at).date()
        back_query = {"semaine": timeutils.monday_of(day).isoformat(), "jour": day.isoformat()}
    else:
        around = timeutils.to_local(lost_start).date() if lost_start is not None else today
        alternatives = planning.alternative_slots(teacher, around, today, last_day, site_settings)
        if not alternatives and notice is NOTICE_SLOT_TAKEN:
            # Rien à proposer : on ne promet donc pas « vos informations sont conservées » (aucun champ n'est affiché).
            notice = NOTICE_SLOT_TAKEN_NO_ALTERNATIVE
    back_url = url_for(request, "availability", back_query, teacher_id=teacher.pk)
    if back_query:
        back_url += "#creneaux"

    form.link_errors_to_fields()
    button = submit_label(site_settings)
    # Confirmation par e-mail exigée : l'échéance ne dépasse jamais le début du rendez-vous (deadline_for). Créneau
    # qui commence avant la fin du délai réglé : la note annonce l'échéance réelle, comme la page suivante.
    confirmation_until = None
    if slot is not None and site_settings.require_email_confirmation:
        now = timeutils.now()
        deadline = confirmation.deadline_for(now, slot.starts_at, site_settings)
        if deadline < now + dt.timedelta(minutes=site_settings.confirmation_minutes):
            confirmation_until = deadline
    if notice and "{button}" in notice.get("text", ""):
        notice = {**notice, "text": notice["text"].format(button=button)}
    context = base_context(
        STEP_STUDENT,
        teacher=teacher,
        multiple_teachers=has_several_teachers(),
        form=form,
        error_list=form.error_list(),
        notice=notice,
        slot=slot,
        alternatives=alternatives,
        token=protection.new_form_token(),
        honeypot_field=HONEYPOT_FIELD,
        back_url=back_url,
        # Confirmation par e-mail exigée : le formulaire le dit AVANT l'envoi, et le bouton annonce l'e-mail.
        email_step=site_settings.require_email_confirmation,
        submit_label=button,
        confirmation_delay=delay_label(site_settings.confirmation_minutes),
        confirmation_until=confirmation_until,
        priority_warning=priority_warning(slot, on_confirmation=site_settings.require_email_confirmation),
        priority_answer=form["priority_answer"].value() or "",
        priority_error=form.errors.get("priority_answer", [""])[0],
    )
    response = render(request, "public/booking_form.html", context, status=status)
    # Avec « Referrer-Policy: no-referrer », les navigateurs envoient « Origin: null » à l'envoi
    # d'un formulaire, même vers le même site : le contrôle CSRF de Django et le contrôle d'origine de la
    # version intégrée refuseraient toutes les réservations. Le réglage général du site est déjà
    # « same-origin » ; on le répète ici volontairement pour que cette page ne dépende pas d'un réglage global.
    response["Referrer-Policy"] = "same-origin"
    return response


def _own_recent_booking(request, teacher, starts_at):
    """Vrai si le créneau est occupé par la réservation que CETTE session vient de faire (page autonome).

    Sans cela, la famille qui réserve de nouveau son créneau (par exemple avec l'adresse corrigée) lisait qu'il
    venait d'être pris par quelqu'un d'autre. La version intégrée n'a pas de session : message habituel.
    """
    if is_embed(request):
        return False
    booking_id = protection.recall_from_session(request)
    if booking_id is None:
        return False
    booking = Booking.objects.filter(
        pk=booking_id, teacher=teacher, source=Booking.Source.PUBLIC, status__in=Booking.UPCOMING_STATUSES
    ).first()
    return booking is not None and booking.starts_at.timestamp() == starts_at.timestamp()


def _show_booking_form(request, teacher):
    """GET : affiche le formulaire. Le clic sur un créneau n'enregistre rien."""
    if not protection.consult_allowed(request):
        return too_many_requests(request)
    site_settings = SiteSettings.load()
    today, last_day = booking_period(site_settings)
    starts_at = planning.parse_start(request.GET.get("debut"), today, last_day)
    if starts_at is None:
        return redirect(url_for(request, "availability", teacher_id=teacher.pk))
    form = BookingForm(initial={"instrument": discipline_instrument(teacher)})
    return _render_form(request, teacher, form, site_settings, starts_at=starts_at)


def discipline_instrument(teacher):
    """Instrument de la liste de l'administrateur qui porte le nom de la discipline du professeur (« Piano »), écrit
    autrement ou non ; "" s'il n'y en a pas. Présélectionné dans le formulaire : la famille peut le changer (DES-09)."""
    if not teacher.discipline:
        return ""
    match = instruments.same_label(Instrument.objects.filter(active=True), teacher.discipline).first()
    return match.name if match else ""


def _booking_by_key(form_key):
    return (
        Booking.objects.select_related("teacher")
        .filter(idempotency_key=protection.idempotency_key(form_key))
        .first()
    )


def _booking_done(request, booking):
    """Réservation enregistrée : on redirige (POST → redirection → GET) vers la page de confirmation.

    - Page autonome : l'identifiant est mémorisé dans la session (et, pour une réservation à confirmer, dans un
      cookie signé propre aux pages « merci », qui survit à la fin de la session).
    - Version intégrable : pas de cookie fiable en iframe, on passe par un jeton signé et court dans l'adresse.
    """
    if is_embed(request):
        return HttpResponseRedirect(url_for(request, "success", {"r": protection.new_success_token(booking.pk)}))
    protection.remember_in_session(request, booking.pk)
    response = HttpResponseRedirect(url_for(request, "success"))
    # Réservation à confirmer : la page reste retrouvable après la fin de la session (8 heures), jusqu'à l'échéance.
    protection.remember_in_cookie(request, response, booking)
    return response


def _submit_booking_form(request, teacher):
    """POST : vérifie, puis enregistre la réservation.

    Ordre des contrôles (du moins coûteux au plus coûteux) :
    origine (version intégrée) → champ piège → jeton du formulaire →
    renvoi d'un formulaire déjà traité → changement de créneau →
    preuve anti-robot → limitation de débit → validation → enregistrement.
    """
    post = request.POST
    if is_embed(request) and not protection.same_origin_post(request):
        protection.log_throttled(request, "public_origin_refused")
        return show_message(request, 403, "Envoi refusé", "Cette demande ne provient pas de ce service.")

    site_settings = SiteSettings.load()
    today, last_day = booking_period(site_settings)
    starts_at = planning.parse_start(post.get("debut"), today, last_day)

    # 1. Champ piège : un robot le remplit, pas une famille. Même message qu'un échec anti-robot.
    if post.get(HONEYPOT_FIELD):
        protection.log_throttled(request, "public_honeypot", teacher=teacher.pk)
        return _render_form(
            request, teacher, _initial_form(post), site_settings, starts_at=starts_at,
            notice=NOTICE_VERIFICATION, status=400,
        )

    # 2. Jeton du formulaire (il porte la clé d'idempotence).
    form_key = protection.read_form_token(post.get("jeton"))
    if form_key is None:
        return _render_form(
            request, teacher, _initial_form(post), site_settings, starts_at=starts_at, notice=NOTICE_EXPIRED
        )

    # 3. Renvoi d'un formulaire déjà enregistré (double clic, actualisation de la page, réponse perdue).
    previous = _booking_by_key(form_key)
    if previous is not None:
        if previous.status != Booking.Status.CANCELLED:
            return _booking_done(request, previous)
        return _render_form(
            request, teacher, _initial_form(post), site_settings, starts_at=starts_at, notice=NOTICE_ALREADY_USED
        )

    # 4. Choix d'un autre créneau : on réaffiche le formulaire, rien n'est enregistré.
    if "choisir_creneau" in post:
        if not protection.consult_allowed(request):
            return too_many_requests(request)
        chosen = planning.parse_start(post.get("autre_creneau"), today, last_day)
        notice = None if chosen is not None else NOTICE_PICK_SLOT
        return _render_form(
            request, teacher, _initial_form(post), site_settings, starts_at=chosen, lost_start=starts_at, notice=notice
        )

    if starts_at is None:
        return redirect(url_for(request, "availability", teacher_id=teacher.pk))

    # 5. Preuve anti-robot (à usage unique : elle est consommée ici).
    if not antirobot.verify(post.get("antirobot", "")):
        protection.log_throttled(request, "public_antirobot_failed", teacher=teacher.pk)
        return _render_form(
            request, teacher, _initial_form(post), site_settings, starts_at=starts_at,
            notice=NOTICE_VERIFICATION, status=400,
        )

    # 6. Limitation de débit par adresse IP.
    if not protection.booking_allowed(request):
        response = _render_form(
            request, teacher, _initial_form(post), site_settings, starts_at=starts_at,
            notice=NOTICE_RATE_LIMIT, status=429,
        )
        response["Retry-After"] = str(protection.BOOKING_WINDOW)
        return response

    # 7. Validation des champs (sur un créneau prioritaire, la question est obligatoire).
    chosen_slot = availability_service.find_slot(
        teacher, starts_at, settings=site_settings, include_replaceable=True, family=True
    )
    form = BookingForm(post, priority_slot=chosen_slot)
    if not form.is_valid():
        return _render_form(request, teacher, form, site_settings, starts_at=starts_at)
    if chosen_slot is not None and chosen_slot.is_replaceable and form.cleaned_data["priority_answer"] != priority.YES:
        # Créneau prioritaire déjà réservé, choisi avec « Non » : d'autres créneaux, saisies gardées.
        return _render_form(
            request, teacher, form, site_settings, lost_start=starts_at, notice=priority_only_notice(chosen_slot)
        )

    # 8. Enregistrement (revérifie le créneau dans une transaction).
    try:
        booking, created = create_booking(
            teacher_id=teacher.pk,
            starts_at=starts_at,
            student=form.student_input(),
            idempotency_key=protection.idempotency_key(form_key),
            priority_answer=form.priority_answer_value(),
        )
    except PriorityAnswerRequired as error:
        # Le créneau est devenu prioritaire pendant la saisie : la question s'affiche, rien n'est enregistré.
        form = BookingForm(post, priority_slot=availability_service.find_slot(
            teacher, starts_at, settings=site_settings, include_replaceable=True, family=True
        ))
        form.is_valid()
        if "priority_answer" not in form.errors:
            form.add_error("priority_answer", error.message)
        return _render_form(request, teacher, form, site_settings, starts_at=starts_at)
    except SlotUnavailable:
        # Deux envois simultanés du même formulaire : si l'autre a gagné, c'est un succès.
        twin = _booking_by_key(form_key)
        if twin is not None:
            return _booking_done(request, twin)
        return _render_form(request, teacher, form, site_settings, lost_start=starts_at, notice=NOTICE_SLOT_TAKEN)
    except LimitReached:
        return _render_form(request, teacher, form, site_settings, starts_at=starts_at, notice=NOTICE_LIMIT_REACHED)
    except AddressBlocked as error:
        # Journal : le numéro de la règle, pas l'adresse saisie (elle peut être celle d'un tiers).
        protection.log_throttled(
            request, "public_booking_blocked", teacher=teacher.pk, rule=error.rule.pk, rule_kind=error.rule.kind
        )
        return _render_form(request, teacher, form, site_settings, starts_at=starts_at, notice=NOTICE_BLOCKED)
    except BookingError:
        return _render_form(request, teacher, form, site_settings, starts_at=starts_at, notice=NOTICE_GENERIC)

    if created:
        # Créneau prioritaire : réponse, rendez-vous « Non » remplacé (qui remplace qui), demande à confirmer.
        security.log_event(
            "public_booking_created", request, booking=booking.pk, teacher=teacher.pk, **priority.log_detail(booking)
        )
    return _booking_done(request, booking)


def _booking_form(request, teacher_id):
    teacher = get_active_teacher(teacher_id)
    if teacher is None:
        return teacher_not_found(request)
    if request.method == "POST":
        return _submit_booking_form(request, teacher)
    return _show_booking_form(request, teacher)


# Version de la vue protégée par le contrôle CSRF standard de Django.
_booking_form_with_csrf = csrf_protect(_booking_form)


@csrf_exempt
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def booking_form(request, teacher_id):
    """Formulaire de réservation (GET) et enregistrement (POST).

    Page autonome : contrôle CSRF standard de Django (cookie + champ caché).
    Version intégrable : pas de cookie CSRF possible dans une iframe d'un autre
    site. Le contrôle est remplacé par la vérification de l'en-tête « Origin »
    et par le jeton signé du formulaire (voir public/protection.py). C'est
    pourquoi la vue est exemptée du contrôle automatique (csrf_exempt) :
    le contrôle est refait ici à la main, jamais supprimé.
    """
    if is_embed(request):
        return _booking_form(request, teacher_id)
    return _booking_form_with_csrf(request, teacher_id)


# ---------------------------------------------------------------------------
# Étape 4 : confirmation
# ---------------------------------------------------------------------------


# Retour d'une correction d'adresse, passé dans l'adresse de la page (paramètre « adresse ») : pas de message en
# session, la version intégrable n'a pas de cookie. (réussite ?, texte) ; annoncés par role="status".
EMAIL_CORRECTION_NOTICES = {
    "corrigee": (
        True,
        "L'adresse a été corrigée. Un nouvel e-mail va partir vers l'adresse ci-dessus\u00a0; il arrive en général en "
        "quelques minutes.",
    ),
    "limite": (
        False,
        "Vous ne pouvez plus corriger l'adresse en ligne. Contactez le conservatoire en indiquant la référence de la "
        "réservation.",
    ),
    "conflit": (
        False,
        "La réservation a changé entre-temps. Vérifiez l'adresse affichée ci-dessus, puis recommencez si besoin.",
    ),
    "impossible": (False, "Cette adresse ne peut pas être utilisée en ligne. Contactez le conservatoire."),
    "verifiee": (
        False,
        "Cette adresse a déjà été vérifiée\u00a0: la réservation a été confirmée depuis l'e-mail reçu. Pour changer "
        "d'adresse, contactez le conservatoire en indiquant la référence de la réservation.",
    ),
}


def page_booking(request, token=None):
    """Réservation de la page « merci » : (réservation, page_expirée).

    - (réservation, False) : la page est consultable ;
    - (None, True) : la famille a bien réservé depuis ce navigateur, mais la page n'est plus consultable : on le lui
      dit (au lieu de la renvoyer sans un mot vers l'accueil) ;
    - (None, False) : rien ne correspond (aucune réservation dans la session, jeton absent ou falsifié…).
    La réservation est retrouvée par la session (page autonome, ou son cookie signé de secours pour une réservation à
    confirmer) ou par un jeton signé (version intégrable) : jamais par sa référence, que n'importe qui pourrait
    essayer de deviner.
    """
    if is_embed(request):
        entry, window = protection.success_token_entry(token), protection.SUCCESS_TOKEN_MAX_AGE
    else:
        # Session terminée (8 heures) alors que la réservation attend encore : cookie signé de secours.
        entry = protection.session_entry(request) or protection.cookie_entry(request)
        window = protection.SESSION_MAX_AGE
    if entry is None:
        return None, False
    booking_id, since = entry
    booking = (
        Booking.objects.select_related("teacher")
        .filter(pk=booking_id, source=Booking.Source.PUBLIC, anonymized_at__isnull=True)
        .first()
    )
    if booking is None:
        return None, False
    if not protection.page_open(since, window, booking):
        return None, True
    return booking, False


def page_gone(request):
    """La page « merci » (ou « Vérifiez votre boîte e-mail ») n'est plus consultable : on explique quoi faire."""
    response = show_message(
        request,
        200,
        "Cette page n'est plus disponible",
        "Le récapitulatif d'une réservation ne reste affiché que peu de temps. Si vous avez réservé, l'e-mail reçu "
        "contient toutes les informations et votre lien personnel\u00a0; pensez à regarder dans vos courriers "
        "indésirables. Vous ne le trouvez pas\u00a0? Contactez le conservatoire.",
    )
    # Le cookie de secours ne sert plus à rien : il est retiré.
    return protection.forget_cookie(request, response)


def booking_page_url(request, query=None, token=""):
    """Adresse de la page « merci » ; dans la version intégrée, avec le même jeton (jamais un nouveau)."""
    query = dict(query or {})
    if is_embed(request):
        query["r"] = token
    return url_for(request, "success", query or None)


def prefill_data(booking, *, all_fields=False):
    """Valeurs reprises par form.js après « Réserver pour un autre élève » (coordonnées seulement) ou « Réserver de
    nouveau » (toute la saisie) : la famille n'a pas à tout retaper."""
    data = {"email": booking.email, "phone": booking.phone}
    if all_fields:
        data.update(
            student_last_name=booking.student_last_name,
            student_first_name=booking.student_first_name,
            instrument=booking.instrument,
        )
    return data


def correction_context(request, booking, correction_form=None):
    """Contexte commun du formulaire « Corriger l'adresse e-mail » des pages « merci »."""
    notice = EMAIL_CORRECTION_NOTICES.get(request.GET.get("adresse", ""))
    return {
        # Adresse déjà prouvée : le bloc « Corriger l'adresse e-mail » n'est plus proposé.
        "correction_allowed": not family_email_verified(booking),
        "correction_form": correction_form or EmailCorrectionForm(initial={"version": booking.version}),
        "correction_open": correction_form is not None,
        "correction_notice_ok": bool(notice and notice[0]),
        "correction_notice": notice[1] if notice else "",
        "embed_token": (request.POST if request.method == "POST" else request.GET).get("r", "")
        if is_embed(request)
        else "",
    }


def render_booking_page(request, booking, *, correction_form=None, status=200):
    """Page « merci » d'une réservation à venir : enregistrée, à confirmer, ou délai de confirmation dépassé."""
    if booking.status in Booking.AWAITING_STATUSES or booking.never_confirmed:
        # Confirmation par e-mail exigée : « Vérifiez votre boîte e-mail » (import ici : ce module importe celui-ci).
        from .views_confirmation import check_email_page

        return check_email_page(request, booking, correction_form=correction_form, status=status)
    context = base_context(
        STEP_DONE,
        booking=booking,
        teacher=booking.teacher,
        multiple_teachers=has_several_teachers(),
        priority=priority.priority_of(booking),
        email_state=email_state(booking),
        new_booking_url=url_for(request, "availability", teacher_id=booking.teacher_id),
        prefill=prefill_data(booking),
        **correction_context(request, booking, correction_form),
    )
    return render(request, "public/success.html", context, status=status)


@never_cache
@require_safe
def success(request):
    """Page « merci » (voir page_booking pour la façon dont la réservation est retrouvée)."""
    booking, gone = page_booking(request, request.GET.get("r"))
    if gone:
        return page_gone(request)
    if booking is None:
        return redirect(url_for(request, "home"))
    if booking.status == Booking.Status.CANCELLED and not booking.never_confirmed:
        # Annulée depuis la réservation (par la famille avec son lien, ou par le conservatoire).
        return show_message(
            request,
            200,
            "Cette réservation est annulée",
            "Le créneau a été libéré. Vous pouvez choisir un autre créneau quand vous le souhaitez.",
        )
    return render_booking_page(request, booking)
