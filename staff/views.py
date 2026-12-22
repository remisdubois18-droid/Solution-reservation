"""Vues de consultation de l'espace agents : agenda, liste des réservations, détail, notifications.

Les actions (modifier, déplacer, annuler, présence, lien, saisie) sont dans staff/actions.py.
Les règles communes (droits, rendez-vous visibles, adresse de retour) sont dans staff/common.py.
"""

import datetime as dt
from urllib.parse import urlencode

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_safe

from core import access_log, permissions, security, teacher_colors, timeutils
from core.models import AvailabilityException, Booking, PersonalLink, SiteSettings, StaffUser, Teacher
from core.services import mail, personal, priority
from staff import affichage, agenda_edit, categories, prioritaires
from staff.agenda import SCALES, build_week, week_label
from staff.common import (
    get_visible_booking,
    message_page,
    next_url_of,
    permissions_of,
    too_many_actions,
    visible_teachers,
)
from staff.display import day_entries, history_items, make_row, personal_row
from staff.forms import AgendaFilterForm, BookingFilterForm, NotificationForm
from staff.links import booking_links

PAGE_SIZE = 25
# Période proposée par défaut dans la liste des réservations.
DEFAULT_PAST_DAYS = 7
DEFAULT_FUTURE_DAYS = 90
MAX_SEARCH_WORDS = 5


# ---------------------------------------------------------------------------
# Accueil et agenda (EF-12)
# ---------------------------------------------------------------------------


@require_safe
def home(request):
    """/gestion/ : l'agenda. Un professeur y voit déjà SON agenda (voir `agenda`)."""
    return redirect("staff:agenda")


def agenda_query(monday, teacher_id, show_cancelled, mode, look=None, all_hours=False):
    """Paramètres d'adresse de l'agenda. « prof » est toujours présent : vide = tous les professeurs.

    « annules » et « vue » ne sont écrits que s'ils diffèrent de ce que l'agent voit à l'ouverture (`look` : ses
    réglages, staff/affichage.py ; sans réglage, annulations masquées et vue Semaine, comme avant). « heures=toutes »
    (« Afficher toutes les heures ») n'est écrit que pour un agent qui a choisi ses heures : il garde ce choix d'une
    semaine à l'autre, jusqu'à « Revenir à vos heures ».
    """
    default_cancelled = look.show_cancelled if look is not None else False
    default_mode = look.default_view if look is not None else "semaine"
    params = {"semaine": monday.isoformat(), "prof": teacher_id or ""}
    if show_cancelled != default_cancelled:
        params["annules"] = "1" if show_cancelled else "0"
    if mode != default_mode:
        params["vue"] = mode
    if all_hours and look is not None and look.fixed_hours:
        params["heures"] = "toutes"
    return urlencode(params)


@require_safe
def agenda(request):
    """Agenda hebdomadaire : ?semaine=AAAA-MM-JJ&prof=<id>&annules=1&vue=semaine|liste&heures=toutes."""
    snapshot = permissions_of(request)
    teachers = visible_teachers(request)
    user = request.user
    now = timeutils.now()
    today = timeutils.local_today(now)

    # Affichage choisi par l'agent pour lui-même (« Personnaliser mon agenda », staff/affichage.py) : couleurs, contenu
    # des cases, heures et jours de la grille, présentation et annulations à l'ouverture. Sans réglage : l'origine.
    look = affichage.look_for(user)

    data = request.GET.copy()
    if "prof" not in data and user.role == StaffUser.Role.PROFESSOR and user.teacher_id in snapshot.visible:
        # Un professeur arrive sur son propre agenda ; « Tous les professeurs » reste un choix.
        data["prof"] = str(user.teacher_id)
    form = AgendaFilterForm(data, teachers=teachers)
    form.is_valid()  # une valeur invalide est signalée plus bas, la valeur par défaut est utilisée
    cleaned = form.cleaned_data
    monday = timeutils.monday_of(cleaned.get("semaine") or today)
    teacher_id = int(cleaned["prof"]) if cleaned.get("prof") else None
    # Annulations et présentation : celles de l'adresse si elle les donne, sinon celles choisies par l'agent.
    show_cancelled = bool(cleaned.get("annules")) if "annules" in data else look.show_cancelled
    mode = (cleaned.get("vue") or "semaine") if data.get("vue") else look.default_view
    # Heures choisies par l'agent : tenues pour les créneaux libres et les heures fermées, sauf « Afficher toutes les
    # heures » (heures=toutes). Sans heures choisies : la grille s'agrandit pour tout montrer, comme avant.
    all_hours = look.fixed_hours and cleaned.get("heures") == "toutes"

    # Plusieurs agendas superposés (« Tous les professeurs ») ou l'agenda d'un seul professeur : dans ce dernier cas,
    # le nom du professeur n'est pas répété sur chaque case, et ses créneaux libres et ses heures fermées sont dessinés.
    several = teacher_id is None and len(teachers) > 1
    single = None
    if not several:
        single = next((t for t in teachers if t.pk == teacher_id), None) if teacher_id else (teachers or [None])[0]
    # Droits de l'agent sur l'agenda d'un seul professeur : modifier ses rendez-vous ou ses disponibilités
    # (organizes), et régler ses disponibilités (availability).
    can_edit_single = single is not None and single.pk in snapshot.organizes
    can_plan_single = single is not None and single.pk in snapshot.availability

    start, _ = timeutils.day_bounds(monday)
    _, end = timeutils.day_bounds(monday + dt.timedelta(days=6))
    # Un rendez-vous anonymisé n'a plus de date réelle (début ramené au premier jour du mois, audit RGP-06) : il
    # n'est plus dessiné dans la grille. Il reste compté dans les statistiques.
    bookings = Booking.objects.filter(
        starts_at__gte=start, starts_at__lt=end, teacher_id__in=snapshot.visible, anonymized_at__isnull=True
    )
    if teacher_id:
        bookings = bookings.filter(teacher_id=teacher_id)
    if not show_cancelled:
        bookings = bookings.exclude(status=Booking.Status.CANCELLED)
    # Une demande prioritaire à confirmer n'occupe pas le créneau : elle n'est pas dans la grille (le détail du
    # rendez-vous qu'elle vise la signale).
    bookings = bookings.exclude(status=Booking.Status.CLAIM)
    # L'agenda n'affiche aucune coordonnée : on ne les charge même pas.
    bookings = list(bookings.select_related("teacher", "category").defer("email", "phone").order_by("starts_at", "pk"))
    # Créneaux prioritaires : marque « Prioritaire · Oui/Non » sur les rendez-vous, date limite d'un « Non » encore
    # remplaçable, créneaux prioritaires libres et ouvertures de la semaine (staff/prioritaires.py).
    states = priority.priorities_of(bookings, now)
    rows = [
        make_row(booking, snapshot, now, priority=states.get(booking.pk), show_teacher=several) for booking in bookings
    ]
    full_path = request.get_full_path()
    shown = [single] if single is not None else teachers
    # Ouvertures ponctuelles et fermetures de la semaine : une requête pour toute la page. Heures d'ouverture de la
    # semaine (une requête de plus, seulement s'il y a des fermetures) : pour dessiner les fermetures, et dire dans la
    # liste de la semaine qu'une fermeture n'en touche aucune.
    exceptions = agenda_edit.week_exceptions([teacher.pk for teacher in shown], monday)
    hours = {}
    if any(item.kind == AvailabilityException.Kind.CLOSED for item in exceptions):
        hours = agenda_edit.week_hours(shown, monday, exceptions)
    # Créneaux personnels : vus de tous les agents qui voient l'agenda (lecture seule s'ils ne le gèrent pas), jamais
    # des familles (staff/personnels.py).
    personal_slots = personal.between([teacher_id] if teacher_id else snapshot.visible, start, end)
    if single is not None:
        # Agenda d'un professeur : tous ses créneaux libres (ordinaires et prioritaires), tels que les familles les
        # voient, et ses heures habituelles fermées (staff/agenda_edit.py). Paramètres du site et créneaux personnels
        # déjà lus : pas de requête de plus.
        request._resco_site = SiteSettings.load()
        free_slots = agenda_edit.free_slot_rows(
            single,
            monday,
            now,
            can_manage=can_plan_single,
            # Tout agenda consulté : un clic sur un créneau libre ouvre la saisie d'un rendez-vous, sauf pour un profil
            # en consultation seule (constat d'audit DRO-03).
            can_book=permissions.can_book(user),
            agenda_url=full_path,
            show_teacher=False,
            settings=request._resco_site,
            personal_slots=[slot for slot in personal_slots if slot.teacher_id == single.pk],
            openings=exceptions,
        )
        closures = agenda_edit.closure_rows(
            single,
            monday,
            can_manage=can_plan_single,
            agenda_url=full_path,
            exceptions=exceptions,
            hours=hours.get(single.pk),
        )
        _free, priority_openings = prioritaires.week_priority(
            snapshot, teachers, single.pk, monday, now, full_path, with_free=False, exceptions=exceptions
        )
    else:
        # Agendas superposés : seuls les créneaux PRIORITAIRES libres sont dessinés (tous les créneaux libres de tous
        # les professeurs rendraient la grille illisible) ; il suffit de choisir un professeur pour voir les autres.
        free_slots, priority_openings = prioritaires.week_priority(
            snapshot, teachers, teacher_id, monday, now, full_path, exceptions=exceptions
        )
        closures = []
    personal_rows = [personal_row(slot, snapshot, show_teacher=several) for slot in personal_slots]
    # Hauteur des heures : celle de l'agent (staff.affichage.AgendaLook.week_scale). Toujours un nom de SCALES :
    # « Normale, sans agrandissement » (« fixe ») y est déjà traduite en « normal ». Une semaine de rendez-vous courts
    # en « Normale » garde l'échelle normale à la souris et s'agrandit au doigt seulement (classe de la grille,
    # AgendaLook.grid_scale_class ; audit du 21 décembre 2026, constat DES-01).
    shown_rows = rows + free_slots + personal_rows
    scale = look.week_scale(shown_rows)
    pixels_per_minute = SCALES[scale]
    grid = build_week(
        rows + free_slots + personal_rows + closures,
        monday,
        today,
        start_minute=look.start_minute,
        end_minute=look.end_minute,
        weekdays=look.weekdays,
        pixels_per_minute=pixels_per_minute,
        fixed_hours=look.fixed_hours and not all_hours,
    )

    # Ajouter depuis l'agenda : agent qui gère l'agenda affiché (ou, en vue « Tous les professeurs », au moins un
    # agenda ; le professeur se choisit alors dans la fenêtre des actions).
    can_edit_shown = can_edit_single if single is not None else any(t.pk in snapshot.organizes for t in teachers)
    actions_teacher = single.pk if single is not None else ""
    for day in grid.days:
        # Vue Liste : lignes dans l'ordre des instants. Elle montre aussi les créneaux libres et les heures fermées en
        # dehors des heures choisies par l'agent (day.rows) : sans grille, ces heures n'y ont pas de raison d'être, et
        # le téléphone montre toujours la liste.
        day.entries = day_entries(day.rows)
        if can_edit_shown and day.date >= today:  # rien ne s'ajoute à un jour passé
            day.add_url = agenda_edit.actions_url(actions_teacher, day.date, full_path)
    # Semaine où l'on peut encore ajouter quelque chose (un jour d'aujourd'hui ou à venir) : grille vide affichée,
    # consigne « Ajouter » et clic sur les heures. Une semaine passée n'offre rien de tout cela.
    can_add_here = can_edit_shown and monday + dt.timedelta(days=6) >= today
    # Au-delà de l'horizon de réservation, aucun créneau n'est proposé, ni aux familles ni dans l'agenda : la page dit
    # jusqu'à quand les réservations sont ouvertes.
    if not hasattr(request, "_resco_site"):
        request._resco_site = SiteSettings.load()  # relu par le gabarit (core.context_processors) : une seule requête
    horizon_day = today + dt.timedelta(days=request._resco_site.booking_horizon_days)
    horizon_note = ""
    if monday + dt.timedelta(days=6) > horizon_day:
        horizon_note = (
            f"Les réservations sont ouvertes jusqu'au {timeutils.format_day(horizon_day)}, pour les familles comme "
            "dans l'agenda\u00a0: aucun créneau libre n'est montré après cette date."
        )

    shown_teacher_ids = (
        {row.teacher_id for row in rows}
        | {row.teacher_id for row in free_slots}
        | {row.teacher_id for row in personal_rows}
    )
    # Couleur de chaque professeur : classe de la feuille /couleurs-professeurs.css (core/teacher_colors.py).
    legend = [(t.display_name, teacher_colors.class_name(t.pk)) for t in teachers if t.pk in shown_teacher_ids]
    # Catégories et couleurs propres des éléments (version 0.6.0) : une classe par couleur, servie par la feuille des
    # teintes (staff.categories.tints_css) ; légende des catégories présentes, nom écrit à côté de la pastille.
    all_rows = [row for day in grid.days for row in day.rows]
    category_legend = look.category_legend(all_rows)
    agenda_tints_url = categories.tints_url(look.tints(all_rows))

    def query(week, mode_value=mode, all_hours_value=all_hours, cancelled=show_cancelled):
        return agenda_query(week, teacher_id, cancelled, mode_value, look, all_hours=all_hours_value)

    base = reverse("staff:agenda")
    changes = agenda_edit.week_changes(snapshot, shown, exceptions, full_path, hours=hours or None)
    grid_actions_url = ""
    if can_add_here:
        actions_query = urlencode({"prof": actions_teacher, "next": full_path})
        grid_actions_url = f"{reverse('staff:agenda_actions')}?{actions_query}"
    booking_url = new_booking_url(snapshot, single, monday, today, full_path)
    # « Nouveau rendez-vous » : pour tout agenda consulté (version 0.7.0-rc3) ; le menu « Ajouter ou modifier » ne le
    # reprend que pour qui gère un agenda affiché (ses autres entrées lui sont réservées).
    # Constat d'audit DRO-03 : sauf pour un profil en consultation seule (case « saisir un rendez-vous » décochée).
    can_create = permissions.can_book(user) and any(t.active for t in teachers)
    can_manage_create = any(t.active and t.pk in snapshot.managed for t in teachers)
    # Catégories : pour qui gère un agenda, et pour l'administrateur même avant le premier professeur (catégories
    # communes, staff/categories.py).
    can_categories = bool(snapshot.organizes) or permissions.is_admin(user)
    categories_url = f"{reverse('staff:category_list')}?{urlencode({'next': full_path})}" if can_categories else ""
    # Menu « Ajouter ou modifier » de la barre (staff/agenda_edit.py) : tout ce qui change l'agenda (rendez-vous,
    # créneaux, fermetures, horaires habituels, durée, catégories), chaque entrée seulement pour qui peut s'en servir.
    # « Un professeur » : l'administrateur ajoute un professeur sans quitter l'agenda (version 0.7.0-rc7) ; c'est aussi
    # la première chose à faire sur un site qui n'en compte encore aucun.
    # Version 1.4.0 : aussi le gestionnaire (fiches des professeurs et comptes en Modification).
    can_add_teacher = all(
        permissions.admin_level(user, element) == permissions.Level.WRITE
        for element in ("teachers_admin", "accounts_admin")
    )
    add_teacher_url = reverse("administration:teacher_create") if can_add_teacher else ""
    menu = agenda_edit.edit_menu(
        snapshot,
        teachers,
        single,
        monday,
        today,
        full_path,
        booking_url=booking_url if can_manage_create else "",
        personal_url=add_personal_url(snapshot, teachers, teacher_id, monday, today, full_path),
        categories_url=categories_url,
        teacher_url=add_teacher_url,
    )
    context = {
        "nav_section": "agenda",
        "form": form,
        "error_list": agenda_errors(form, teachers),
        "teachers": teachers,
        "selected_teacher": teacher_id,
        "show_cancelled": show_cancelled,
        "mode": mode,
        "monday": monday,
        "week_title": week_label(monday),
        "grid": grid,
        "legend": legend,
        "previous_url": f"{base}?{query(monday - dt.timedelta(days=7))}",
        "next_url": f"{base}?{query(monday + dt.timedelta(days=7))}",
        "today_url": f"{base}?{query(timeutils.monday_of(today))}",
        "week_mode_url": f"{base}?{query(monday, 'semaine')}",
        "list_mode_url": f"{base}?{query(monday, 'liste')}",
        "refresh_url": full_path,
        # Lien « Afficher les annulations » / « Masquer les annulations » de la ligne sous la barre de l'agenda.
        "cancelled_toggle_url": f"{base}?{query(monday, cancelled=not show_cancelled)}",
        "next_qs": urlencode({"next": full_path}),
        "can_create": can_create,
        "priority_openings": priority_openings,
        "changes": changes,
        "changes_summary": changes_summary(priority_openings, changes),
        "new_booking_url": booking_url,
        "edit_menu": menu,
        # Nom du professeur sur les cases : seulement quand plusieurs agendas sont superposés (« Tous les
        # professeurs ») ; dans l'agenda d'un professeur, il serait répété partout.
        "show_teacher_names": several,
        "single_teacher": single,
        "can_edit_shown": can_edit_shown,
        "can_add_here": can_add_here,
        "add_teacher_url": add_teacher_url,
        "horizon_note": horizon_note,
        # Clic sur une heure de la grille (staff/static/staff/agenda.js) : fenêtre des actions de ce moment.
        "grid_actions_url": grid_actions_url,
        # Glisser-déposer, étirer, copier-coller (staff/static/staff/agenda.js) : adresses « Déplacer » et « Dupliquer »
        # (SORTE et 0 remplacés par le script), pour un agent qui gère l'agenda affiché (staff/agenda_moves.py).
        "move_base": reverse("staff:agenda_move", args=["SORTE", 0]),
        "copy_base": reverse("staff:agenda_copy", args=["SORTE", 0]),
        "duration_base": reverse("staff:agenda_duration", args=["SORTE", 0]),
        "today": today,
        "pixels_per_minute": f"{pixels_per_minute:g}",
        "grid_scale_class": look.grid_scale_class(shown_rows),
        # Affichage choisi par l'agent (staff/affichage.py) et lien vers la page où il le règle.
        "look": look,
        "legend_statuses": look.legend_statuses(grid.booking_rows) if look.status_legend else [],
        "forced_days": ", ".join(day.name.lower() for day in grid.forced_days),
        "hidden_days": ", ".join(day.name.lower() for day in grid.hidden_days),
        # Créneaux libres et heures fermées en dehors des heures choisies par l'agent : nommés sous le titre, avec
        # « Afficher toutes les heures » ; puis « Revenir à vos heures ».
        "outside_hours_notes": affichage.outside_hours_notes(grid.outside_hours, look),
        "all_hours": all_hours,
        "all_hours_url": f"{base}?{query(monday, all_hours_value=True)}",
        "own_hours_url": f"{base}?{query(monday, all_hours_value=False)}",
        "display_url": f"{reverse('staff:agenda_display')}?{urlencode({'next': full_path})}",
        "category_legend": category_legend,
        "tints_url": agenda_tints_url,
    }
    return render(request, "staff/agenda.html", context)


def agenda_errors(form, teachers):
    """Résumé des erreurs des filtres de l'agenda. Un seul agenda visible : la liste « Professeur » n'est pas
    affichée (rien à choisir), l'erreur sur ce champ (adresse modifiée à la main) est donc dite sans lien vers lui.
    Réservé à l'agenda : la liste des réservations affiche toujours cette liste (form.error_list)."""
    entries = form.error_list()
    if len(teachers) > 1:
        return entries
    target = form["prof"].id_for_label
    return [
        ("", "", message) if field_id == target else (field_id, label, message) for field_id, label, message in entries
    ]


def changes_summary(priority_openings, changes):
    """Ce que contient la liste repliée « Créneaux ponctuels, prioritaires et fermetures de la semaine » : « 2 périodes
    de créneaux prioritaires, 1 fermeture ». Écrit dans son titre, pour qu'on sache s'il vaut la peine de la déplier.
    Une ligne de la liste est une période ajoutée (plusieurs créneaux) : on compte les périodes."""
    closures = sum(1 for item in changes if item.is_closure)
    counts = (
        (len(priority_openings), "période de créneaux prioritaires", "périodes de créneaux prioritaires"),
        (len(changes) - closures, "période de créneaux ponctuels", "périodes de créneaux ponctuels"),
        (closures, "fermeture", "fermetures"),
    )
    return ", ".join(f"{count} {one if count == 1 else many}" for count, one, many in counts if count)


def add_personal_url(snapshot, teachers, teacher_id, monday, today, agenda_url):
    """« Ajouter un créneau personnel » : pour le professeur affiché (s'il le gère), ou au choix dans le formulaire.

    Pas de bouton si l'agent ne gère aucun des agendas qu'il voit, ou si le professeur affiché n'est pas le sien.
    """
    managed = [teacher for teacher in teachers if teacher.pk in snapshot.availability]
    if not managed or (teacher_id is not None and teacher_id not in snapshot.availability):
        return ""
    query = {"jour": max(monday, today).isoformat(), "next": agenda_url}
    if teacher_id is not None:
        query["prof"] = teacher_id
    return f"{reverse('staff:personal_slot_add')}?{urlencode(query)}"


def new_booking_url(snapshot, single, monday, today, agenda_url):
    """« Nouveau rendez-vous » de l'agenda : dans l'agenda d'un seul professeur (qu'il le gère ou le consulte
    seulement, version 0.7.0-rc3), la saisie s'ouvre sur ce professeur et sur le premier jour à venir de la semaine
    affichée (aujourd'hui pour une semaine passée), comme « Ajouter un créneau personnel ». Sinon (plusieurs agendas),
    le professeur se choisit dans la page de saisie. Retour à l'agenda par `next` dans tous les cas.
    """
    query = {}
    if single is not None and single.active and single.pk in snapshot.visible:
        query = {"prof": single.pk, "jour": max(monday, today).isoformat()}
    query["next"] = agenda_url
    return f"{reverse('staff:booking_create')}?{urlencode(query)}"


# ---------------------------------------------------------------------------
# Liste des réservations
# ---------------------------------------------------------------------------


def contact_teacher_ids(snapshot):
    """Professeurs pour lesquels l'agent a le droit de voir les coordonnées (recherche par e-mail)."""
    if snapshot.scope == StaffUser.ContactsScope.ALL:
        return set(snapshot.visible)
    if snapshot.scope == StaffUser.ContactsScope.OWN:
        return set(snapshot.managed) & set(snapshot.visible)
    return set()


def search_filter(text, contact_ids):
    """Chaque mot saisi doit correspondre au nom, au prénom ou à la référence.

    L'e-mail n'est recherché que dans les rendez-vous dont l'agent peut voir les
    coordonnées : sinon la recherche permettrait de deviner une adresse qu'il n'a pas le droit de lire.
    """
    query = Q()
    for word in text.split()[:MAX_SEARCH_WORDS]:
        condition = (
            Q(student_last_name__icontains=word) | Q(student_first_name__icontains=word) | Q(reference__iexact=word)
        )
        if contact_ids:
            condition |= Q(email__icontains=word, teacher_id__in=contact_ids)
        query &= condition
    return query


def status_filter(value, now):
    """Condition correspondant à un statut affiché (voir Booking.status_key)."""
    conditions = {
        "a_venir": Q(status=Booking.Status.CONFIRMED, starts_at__gt=now),
        "a_renseigner": Q(status=Booking.Status.CONFIRMED, starts_at__lte=now),
        "honore": Q(status=Booking.Status.ATTENDED),
        "absent": Q(status=Booking.Status.ABSENT),
        "annule": Q(status=Booking.Status.CANCELLED),
        "en_attente": Q(status=Booking.Status.PENDING),
        # Demande prioritaire (confirmation par e-mail) : n'occupe pas le créneau, à part dans le filtre.
        "demande": Q(status=Booking.Status.CLAIM),
    }
    return conditions.get(value)


def priority_filter(queryset, value, now):
    """Filtre « Créneaux prioritaires » de la liste : réponse « Oui », « Non », ou « Non » encore remplaçable.

    « Encore remplaçable » dépend de l'ouverture et de l'heure : la liste est filtrée ici, rendez-vous par rendez-vous
    (seuls les rendez-vous « Non » à venir sont examinés).
    """
    if value == "tous":
        return queryset.exclude(priority_reason="")
    if value == "oui":
        return queryset.exclude(priority_reason="").filter(priority_answer=priority.YES)
    if value == "non":
        return queryset.exclude(priority_reason="").filter(priority_answer=priority.NO)
    if value == "remplacable":
        candidates = list(
            queryset.filter(
                priority_answer=priority.NO, status__in=Booking.UPCOMING_STATUSES, starts_at__gt=now
            ).select_related("teacher")
        )
        states = priority.priorities_of(candidates, now)
        return queryset.filter(pk__in=[pk for pk, state in states.items() if state.replaceable])
    return queryset


@require_safe
def bookings(request):
    """Liste des réservations : filtres, recherche, tri par date, 25 par page."""
    snapshot = permissions_of(request)
    teachers = visible_teachers(request)
    now = timeutils.now()
    today = timeutils.local_today(now)

    probe = BookingFilterForm(teachers=teachers)
    if any(name in request.GET for name in probe.fields):
        data = request.GET.copy()
    else:
        # Première visite : période par défaut, affichée dans les champs pour que l'agent la voie.
        data = {
            "du": (today - dt.timedelta(days=DEFAULT_PAST_DAYS)).isoformat(),
            "au": (today + dt.timedelta(days=DEFAULT_FUTURE_DAYS)).isoformat(),
        }
    form = BookingFilterForm(data, teachers=teachers)
    # L'aide indique si l'e-mail est cherché ; à poser avant la validation (qui prépare les champs).
    contact_ids = contact_teacher_ids(snapshot)
    form.fields["q"].help_text = "Nom, prénom, e-mail ou référence." if contact_ids else "Nom, prénom ou référence."
    form.is_valid()
    cleaned = form.cleaned_data

    queryset = Booking.objects.filter(teacher_id__in=snapshot.visible).select_related("teacher")
    if cleaned.get("du"):
        queryset = queryset.filter(starts_at__gte=timeutils.day_bounds(cleaned["du"])[0])
    if cleaned.get("au"):
        queryset = queryset.filter(starts_at__lt=timeutils.day_bounds(cleaned["au"])[1])
    if cleaned.get("prof"):
        queryset = queryset.filter(teacher_id=int(cleaned["prof"]))
    status_condition = status_filter(cleaned.get("statut"), now)
    if status_condition is not None:
        queryset = queryset.filter(status_condition)
    queryset = priority_filter(queryset, cleaned.get("prioritaire"), now)
    text = (cleaned.get("q") or "").strip()
    if text:
        queryset = queryset.filter(search_filter(text, contact_ids))
    descending = cleaned.get("tri") == "-date"
    queryset = queryset.order_by("-starts_at", "-pk") if descending else queryset.order_by("starts_at", "pk")
    if snapshot.scope == StaffUser.ContactsScope.NONE:
        queryset = queryset.defer("email", "phone")  # jamais affichées : inutile de les charger

    page = Paginator(queryset, PAGE_SIZE).get_page(request.GET.get("page"))
    states = priority.priorities_of(page.object_list, now)
    rows = [
        make_row(booking, snapshot, now, with_contacts=True, priority=states.get(booking.pk))
        for booking in page.object_list
    ]
    # Journal des consultations (core/access_log.py) : une ligne pour la page, si des coordonnées y sont affichées.
    access_log.record_rows(request, access_log.Kind.LIST, rows)

    def query_string(**changes):
        params = {key: value for key, value in dict(data.items()).items() if key != "page" and value}
        params.update(changes)
        return urlencode({key: value for key, value in params.items() if value})

    base = reverse("staff:bookings")
    full_path = request.get_full_path()
    all_period = {key: value for key, value in dict(data.items()).items() if key not in ("page", "du", "au") and value}
    all_period_query = urlencode({**all_period, "du": "", "au": ""})
    context = {
        "nav_section": "bookings",
        "form": form,
        # La liste « Professeur » est toujours affichée ici (même avec un seul professeur) : chaque erreur mène à son
        # champ, contrairement à l'agenda (agenda_errors).
        "error_list": form.error_list(),
        "teachers": teachers,
        "selected_teacher": int(cleaned["prof"]) if cleaned.get("prof") else None,
        "page": page,
        "rows": rows,
        "descending": descending,
        "sort_url": f"{base}?{query_string(tri='' if descending else '-date')}",
        # « Toute la période » : les mêmes filtres, sans borne de dates (des champs vides, pas des champs absents).
        "all_period_url": f"{base}?{all_period_query}",
        "previous_url": f"{base}?{query_string(page=page.previous_page_number())}" if page.has_previous() else "",
        "next_url": f"{base}?{query_string(page=page.next_page_number())}" if page.has_next() else "",
        "next_qs": urlencode({"next": full_path}),
        "show_contacts_column": snapshot.scope != StaffUser.ContactsScope.NONE,
        "can_create": permissions.can_book(request.user) and any(t.active for t in teachers),
        "can_bulk_cancel": permissions.can_bulk_cancel(request.user),
    }
    return render(request, "staff/bookings.html", context)


# ---------------------------------------------------------------------------
# Détail d'un rendez-vous (EF-12, EF-13)
# ---------------------------------------------------------------------------


def action_flags(row, now):
    """Actions proposées pour ce rendez-vous (l'agent doit en plus passer le contrôle des droits du serveur)."""
    managed = row.can_manage and not row.anonymized
    # Une réservation en attente de confirmation par e-mail se déplace et s'annule comme une réservation confirmée.
    confirmed = row.status in Booking.UPCOMING_STATUSES
    claim = row.status == Booking.Status.CLAIM
    return {
        "edit": managed and row.is_editable and not claim,
        "move": managed and confirmed and row.starts_at > now,
        # Changer la durée : mêmes conditions que le déplacement (version 0.6.1).
        "duration": managed and confirmed and row.starts_at > now,
        # Une demande prioritaire à confirmer s'annule aussi (sans e-mail, comme une réservation en attente).
        "cancel": managed and (confirmed or claim),
        # Rendez-vous « Non » encore remplaçable : un agent peut y placer lui-même un élève prioritaire.
        "replace": managed and confirmed and row.replaceable_until is not None,
        # La présence ne se renseigne qu'une fois le rendez-vous commencé.
        "attendance": managed
        and row.is_editable
        and row.status not in Booking.AWAITING_STATUSES
        and row.starts_at <= now,
        "link": managed and row.is_editable,
    }


@require_safe
def booking_detail(request, pk):
    """Page complète du rendez-vous, ou seulement son contenu avec ?fragment=1 (boîte de dialogue)."""
    snapshot = permissions_of(request)
    booking = get_visible_booking(request, pk)
    now = timeutils.now()
    replaced_by = booking.replaced_by.reference if booking.replaced_by_id else ""
    row = make_row(
        booking, snapshot, now, with_contacts=True, priority=priority.priority_of(booking, now),
        replaced_by_reference=replaced_by,
    )
    access_log.record_rows(request, access_log.Kind.DETAIL, [row])  # seulement si les coordonnées sont affichées
    next_url = next_url_of(request)
    from_list = next_url.startswith(reverse("staff:bookings"))

    flags = action_flags(row, now)
    link_active = False
    if flags["link"]:
        link_active = PersonalLink.objects.filter(booking_id=booking.pk, revoked_at__isnull=True).exists()
    pending_claims = []
    if booking.status in Booking.UPCOMING_STATUSES and booking.ends_at > now:
        pending_claims = list(
            Booking.objects.filter(
                teacher_id=booking.teacher_id,
                status=Booking.Status.CLAIM,
                starts_at__lt=booking.ends_at,
                ends_at__gt=booking.starts_at,
            ).values_list("reference", flat=True)
        )
    replace_url = ""
    if flags["replace"]:
        day = timeutils.to_local(booking.starts_at).date()
        slot_start = timeutils.to_local(booking.starts_at).isoformat()
        query = {"prof": booking.teacher_id, "jour": day.isoformat(), "creneau": slot_start, "reponse": "yes"}
        if next_url:
            query["next"] = next_url
        replace_url = f"{reverse('staff:booking_create')}?{urlencode(query)}"
    context = {
        "nav_section": "bookings" if from_list else "agenda",
        "row": row,  # jamais l'objet Booking : il contient les coordonnées
        "flags": flags,
        "replace_url": replace_url,
        # Demandes prioritaires à confirmer sur le créneau de ce rendez-vous (rien n'est remplacé avant leur
        # confirmation par la famille). Elles ne peuvent prendre sa place que s'il est encore remplaçable
        # (« Non », date limite à venir) : sinon (« Oui », date limite passée…), le détail le dit autrement.
        "pending_claims": pending_claims,
        "claims_can_replace": row.replaceable_until is not None,
        # Rendez-vous remplacés par celui-ci (qui remplace qui).
        "replaced_references": list(booking.replaced.values_list("reference", flat=True)),
        "link_active": link_active,
        # Fiche de la famille (page « Données personnelles » de l'administration) : seulement pour qui peut l'ouvrir.
        "family_url": family_url(request.user, booking),
        "history": history_items(list(booking.events.all()), row.can_view_contacts),
        "links": booking_links(booking.pk, next_url),
        "next_url": next_url,
        "back_url": next_url or reverse("staff:agenda"),
        "back_label": "Retour à la liste des réservations" if from_list else "Retour à l'agenda",
    }
    template = "staff/booking_fragment.html" if request.GET.get("fragment") == "1" else "staff/booking_detail.html"
    return render(request, template, context)


def family_url(user, booking):
    """Adresse de la fiche de la famille du rendez-vous (export, anonymisation), ou "" si l'agent ne peut pas l'ouvrir.

    Mêmes droits que les pages « Données personnelles » (administration/views_rgpd.py) : DPO, ou administrateur qui voit
    toutes les coordonnées (version 1.4.0). Un rendez-vous anonymisé n'a plus de fiche.
    """
    if booking.anonymized_at is not None or not permissions.can_handle_privacy_requests(user):
        return ""
    return reverse("administration:rgpd_family", args=[booking.pk])


# ---------------------------------------------------------------------------
# Préférences de notification du professeur (EF-17)
# ---------------------------------------------------------------------------


@require_http_methods(["GET", "HEAD", "POST"])
def notifications(request):
    """Un Professeur règle les e-mails qu'il reçoit ; les autres rôles sont renvoyés à l'administrateur."""
    user = request.user
    teacher = None
    if user.role == StaffUser.Role.PROFESSOR and user.teacher_id:
        teacher = Teacher.objects.filter(pk=user.teacher_id).first()

    if teacher is None:
        if request.method == "POST":
            security.log_event("staff_action_refused", request, user=user, action="notifications")
            return message_page(
                request, 403, "Action non autorisée", "Ces réglages sont faits par l'administrateur.", nav_section=""
            )
        return render(request, "staff/notifications.html", {"nav_section": "", "teacher": None})

    domains = mail.notification_domains()
    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        form = NotificationForm(request.POST, domains=domains, current_address=teacher.notification_email)
        if form.is_valid():
            data = form.cleaned_data
            previous_address = teacher.notification_email
            teacher.notification_email = data["notification_email"]
            teacher.notify_each_event = data["notify_each_event"]
            teacher.notify_daily_digest = data["notify_daily_digest"]
            teacher.digest_hour = data["digest_hour"]
            teacher.save(
                update_fields=["notification_email", "notify_each_event", "notify_daily_digest", "digest_hour"]
            )
            detail = {"teacher": teacher.pk}
            if teacher.notification_email.lower() != previous_address.lower():
                # Audit rgpd-donnees#1 : l'administrateur voit vers quel domaine partent désormais les noms des élèves
                # (le domaine seulement, pas l'adresse entière).
                detail["notification_domain"] = teacher.notification_email.rpartition("@")[2].lower() or "aucune"
            security.log_event("staff_notifications_updated", request, user=user, **detail)
            messages.success(request, "Vos préférences de notification ont été enregistrées.")
            return redirect("staff:notifications")
    else:
        form = NotificationForm(
            initial={
                "notification_email": teacher.notification_email,
                "notify_each_event": teacher.notify_each_event,
                "notify_daily_digest": teacher.notify_daily_digest,
                "digest_hour": teacher.digest_hour,
            },
            domains=domains,
        )
    context = {
        "nav_section": "notifications",  # lien « Mes notifications » du menu commun surligné
        "teacher": teacher,
        "form": form,
        "error_list": form.error_list() if form.is_bound else [],
        # Adresse enregistrée refusée depuis (domaines autorisés réglés par l'administrateur) : rien ne lui est envoyé.
        "address_refused": bool(teacher.notification_email)
        and not mail.domain_allowed(teacher.notification_email, domains),
        "domains_label": mail.domains_label(domains),
    }
    return render(request, "staff/notifications.html", context)
