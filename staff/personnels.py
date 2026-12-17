"""Créneaux personnels de l'agenda : ajouter, voir, modifier, supprimer (demande du propriétaire).

Un créneau personnel (réunion, concert, répétition, simple note…) est posé dans l'agenda d'un professeur :
- il n'est vu QUE des agents qui voient cet agenda (core.permissions.visible_teacher_ids), en lecture seule pour
  ceux qui ne le gèrent pas ; un créneau d'un agenda hors du périmètre de l'agent est « introuvable » (404) ;
- seuls les agents qui GÈRENT cet agenda (managed_teacher_ids) l'ajoutent, le modifient ou le suppriment (sinon 403,
  rien ne change) ; toute modification passe par POST + jeton CSRF et est écrite dans le journal de sécurité ;
- « Bloquer les réservations » (coché par défaut) : ses heures ne sont plus proposées aux familles. Posé sur des
  rendez-vous déjà pris, il ne les annule jamais : la page les liste d'abord et l'agent confirme (deuxième envoi du
  même formulaire, avec la liste vue). Les écritures sont dans core/services/personal.py.
Chaque page fonctionne sans JavaScript ; le détail s'ouvre aussi dans la boîte de dialogue de l'agenda
(?fragment=1, staff/static/staff/agenda.js), comme celui d'un rendez-vous.
"""

import re
from urllib.parse import parse_qsl, urlencode, urlsplit

from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_safe

from core import security, timeutils
from core.francais import de
from core.models import Booking, PersonalSlot, StaffUser
from core.services import categories, personal
from staff.common import managed_teachers, message_page, next_url_of, permissions_of, too_many_actions
from staff.display import personal_row
from staff.forms import PersonalSlotForm, SeriesScopeForm
from staff.links import item_copy_url, item_move_url, url_with_query

NBSP = " "


# ---------------------------------------------------------------------------
# Outils
# ---------------------------------------------------------------------------


def period_text(starts_at, ends_at):
    """« jeudi 12 novembre 2026, de 14:00 à 15:30 » (heure de Paris)."""
    start, end = timeutils.to_local(starts_at), timeutils.to_local(ends_at)
    return f"{timeutils.format_day(start.date())}, de {start:%H:%M} à {end:%H:%M}"


def agenda_url(slot):
    """L'agenda de la semaine du créneau, sur l'agenda de son professeur."""
    monday = timeutils.monday_of(timeutils.to_local(slot.starts_at).date())
    return f"{reverse('staff:agenda')}?{urlencode({'semaine': monday.isoformat(), 'prof': slot.teacher_id})}"


def agenda_after(next_url, slot):
    """Où revenir après un ajout ou une modification : l'agenda d'où vient l'agent, sur la semaine du créneau.

    Les autres choix de l'agent (professeur affiché, vue Liste, annulations) sont gardés ; si l'agenda montrait un
    autre professeur, celui du créneau est affiché (sinon l'agent ne verrait pas ce qu'il vient d'enregistrer).
    """
    if not next_url:
        return agenda_url(slot)
    parts = urlsplit(next_url)
    if parts.path != reverse("staff:agenda"):
        return next_url
    params = dict(parse_qsl(parts.query, keep_blank_values=True))
    params["semaine"] = timeutils.monday_of(timeutils.to_local(slot.starts_at).date()).isoformat()
    if params.get("prof") and params["prof"] != str(slot.teacher_id):
        params["prof"] = str(slot.teacher_id)
    return f"{parts.path}?{urlencode(params)}"


def comes_from_agenda(next_url):
    """Vrai si l'adresse de retour est l'agenda (ou s'il n'y en a pas : le retour se fait alors vers l'agenda)."""
    return not next_url or urlsplit(next_url).path == reverse("staff:agenda")


def visible_slot(request, pk):
    """Créneau personnel demandé, s'il est dans un agenda que l'agent voit ; sinon None.

    None vaut pour un créneau supprimé comme pour un créneau d'un agenda hors du périmètre : la vue répond par la même
    page « introuvable » (slot_gone_page), qui ne révèle pas son existence. La tentative hors périmètre est notée au
    journal de sécurité.
    """
    snapshot = permissions_of(request)
    slot = (
        PersonalSlot.objects.select_related("teacher", "created_by", "category")
        .filter(pk=pk, teacher_id__in=snapshot.visible)
        .first()
    )
    if slot is None and PersonalSlot.objects.filter(pk=pk).exists():
        security.log_event("staff_personal_slot_refused", request, user=request.user, personal_slot=pk)
    return slot


def typed_values(request):
    """Ce que l'agent avait saisi dans le formulaire de modification (pour qu'il ne le perde pas), sinon None.

    Seulement des valeurs qu'il vient lui-même d'envoyer, coupées aux longueurs du formulaire et jamais mises dans
    une adresse (le titre et la note sont des textes libres).
    """
    post = request.POST
    title = (post.get("title") or "").strip()[:80]
    note = (post.get("note") or "").strip()[:500]
    day = timeutils.parse_iso_date((post.get("date") or "").strip())
    start = (post.get("start_time") or "").strip()[:5]
    end = (post.get("end_time") or "").strip()[:5]
    if not (title or note or day or start or end):
        return None
    hours = f"de {start} à {end}" if start and end else start or end
    return {
        "title": title,
        "note": note,
        "day": day,
        "hours": hours,
        "blocks": bool(post.get("blocks_bookings")),
        "add_query": urlencode(
            {
                key: value
                for key, value in (
                    ("jour", day.isoformat() if day else ""),
                    ("debut", start),
                    ("fin", end),
                    ("next", next_url_of(request)),
                )
                if value
            }
        ),
    }


def slot_gone_page(request, *, typed=None, deleting=False):
    """Page 404 d'un créneau personnel introuvable (supprimé entre-temps, ou hors des agendas de l'agent).

    Même texte dans les deux cas : l'existence d'un créneau d'un autre agenda n'est pas révélée. Elle ramène à la page
    d'où vient l'agent (adresse de retour) ou à l'agenda. Après l'envoi du formulaire de modification, elle redonne
    ce qu'il avait saisi (`typed`) et, s'il gère un agenda, propose de l'ajouter de nouveau (jour et heures repris).
    """
    next_url = next_url_of(request)
    context = {
        "nav_section": "agenda",
        "typed": typed,
        "deleting": deleting,
        "can_add": bool(typed) and bool(permissions_of(request).availability),
        "back_url": next_url or reverse("staff:agenda"),
        "back_label": "Retour à l'agenda" if comes_from_agenda(next_url) else "Retour à la page précédente",
    }
    return render(request, "staff/personal_slot_gone.html", context, status=404)


def refuse_unless_manager(request, slot, action):
    """Page 403 si l'agent ne gère pas l'agenda de ce créneau ; sinon None."""
    if slot.teacher_id in permissions_of(request).availability:
        return None
    security.log_event(
        "staff_action_refused", request, user=request.user, personal_slot=slot.pk, action=action
    )
    return message_page(
        request,
        403,
        "Lecture seule",
        f"Ce créneau personnel est dans l'agenda {de(slot.teacher.display_name)}. Vous pouvez le consulter, mais vous "
        "n'avez pas le droit de le modifier.",
    )


def series_text(items):
    """« le jeudi de 14:00 à 15:00, du 12/11/2026 au 10/12/2026 (5 dates) » : une série, pour les messages."""
    first, last = timeutils.to_local(items[0].starts_at), timeutils.to_local(items[-1].starts_at)
    end = timeutils.to_local(items[0].ends_at)
    weekday = timeutils.format_day(first.date()).split(" ")[0]
    return (
        f"le {weekday} de {first:%H:%M} à {end:%H:%M}, du {first:%d/%m/%Y} au {last:%d/%m/%Y} "
        f"({len(items)}{NBSP}dates)"
    )


def skipped_message(request, skipped):
    """Dates d'une série non créées : leur heure n'existe pas ou existe deux fois (nuit du changement d'heure)."""
    if not skipped:
        return
    days = ", ".join(timeutils.format_day(day) for day in skipped)
    messages.warning(
        request,
        f"Rien n'a été ajouté le {days}\u00a0: cette nuit-là, l'heure change et l'heure choisie n'existe pas ou "
        "existe deux fois. Ajoutez cette date à la main avec une autre heure si besoin.",
    )


def unchanged_message(request, unchanged):
    """Dates d'une série laissées à leurs heures (changement d'heure, ou moment déjà passé)."""
    if not unchanged:
        return
    days = ", ".join(timeutils.format_day(timeutils.to_local(item.starts_at).date()) for item in unchanged)
    messages.warning(
        request,
        f"Heures non changées le {days}\u00a0: la nouvelle heure tombe pendant le changement d'heure ou serait "
        "déjà passée. Modifiez cette date seule si besoin.",
    )


def booking_items(bookings, now):
    """Rendez-vous sous un créneau personnel, pour la liste montrée à l'agent (sans coordonnées).

    `claim` : demande prioritaire à confirmer (personal.is_claim) ; elle n'occupe pas le créneau et n'aboutira pas si
    ces heures sont encore bloquées quand la famille la confirmera.
    """
    return [
        {
            "pk": booking.pk,
            "period": period_text(booking.starts_at, booking.ends_at),
            "student_name": booking.student_name,
            "status": booking.display_status(now),
            "pending": booking.status == Booking.Status.PENDING,
            "claim": personal.is_claim(booking),
        }
        for booking in bookings
    ]


def under_counts(items):
    """Nombre de rendez-vous laissés en place et de demandes prioritaires à confirmer, pour les gabarits."""
    claims = sum(1 for item in items if item["claim"])
    return {"kept_count": len(items) - claims, "claim_count": claims}


def journal_counts(under):
    """Détails du journal : rendez-vous laissés en place, et demandes prioritaires à confirmer s'il y en a."""
    kept, claims = personal.split_under(under)
    detail = {"bookings_under": len(kept)}
    if claims:
        detail["claims_under"] = len(claims)
    return detail


def slot_links(slot_id, next_url, *, movable=True):
    """Adresses des pages d'un créneau personnel. `movable` faux : créneau terminé (il ne se déplace plus, il se
    duplique encore)."""
    return {
        "move": item_move_url("personal", slot_id, next_url) if movable else "",
        "copy": item_copy_url("personal", slot_id, next_url),
        "detail": url_with_query("staff:personal_slot_detail", slot_id, next=next_url),
        "edit": url_with_query("staff:personal_slot_edit", slot_id, next=next_url),
        "delete": url_with_query("staff:personal_slot_delete", slot_id, next=next_url),
        "look": url_with_query("staff:item_look", "personnel", slot_id, next=next_url),
    }


def form_page(request, form, *, slot=None, teachers=(), next_url="", conflict=None, status=200):
    """Formulaire d'ajout ou de modification, avec, s'il le faut, la liste des rendez-vous à laisser en place."""
    now = timeutils.now()
    adding = slot is None
    items = booking_items(conflict.bookings, now) if conflict is not None else []
    context = {
        "nav_section": "agenda",
        "form": form,
        "error_list": form.error_list() if form.is_bound else [],
        "adding": adding,
        "slot": slot,
        # Créneau terminé : on peut encore corriger son titre, sa note ou le blocage (jour et heures gardés).
        "slot_over": slot is not None and slot.ends_at <= now,
        "teacher": slot.teacher if slot is not None else None,
        "single_teacher": teachers[0] if adding and len(teachers) == 1 else None,
        "next_url": next_url,
        "back_url": (
            url_with_query("staff:personal_slot_detail", slot.pk, next=next_url)
            if slot is not None
            else (next_url or reverse("staff:agenda"))
        ),
        "conflict": items,
        "conflict_counts": under_counts(items),
        "conflict_changed": bool(conflict is not None and conflict.changed),
        "conflict_ids": ",".join(str(booking.pk) for booking in conflict.bookings) if conflict is not None else "",
    }
    return render(request, "staff/personal_slot_form.html", context, status=status)


def values_of(form):
    data = form.cleaned_data
    return personal.SlotValues(
        starts_at=form.starts_at,
        ends_at=form.ends_at,
        title=data["title"],
        note=data["note"],
        blocks_bookings=bool(data["blocks_bookings"]),
        category_id=form.look_values()[0],
        color=form.look_values()[1],
    )


def save_reminder(request, slot, form):
    """Enregistre le rappel choisi par l'agent pour ce créneau. Renvoie le nouveau délai s'il a changé, sinon None."""
    before = categories.reminder_of(request.user, categories.PERSONAL, slot.pk)
    after = categories.set_reminder(request.user, categories.PERSONAL, slot.pk, form.look_values()[2])
    return after if after != before else None


def reminder_message(minutes):
    if not minutes:
        return "Rappel retiré."
    return (
        f"Rappel enregistré{NBSP}: {categories.reminder_label(minutes).lower()}, dans votre navigateur quand votre "
        "agenda est ouvert."
    )


def confirmed_ids(request, form):
    """Rendez-vous que l'agent a vus et accepte de laisser sous le créneau (bouton « … quand même »), sinon None."""
    return form.cleaned_data["rdv_vus"] if request.POST.get("confirmer") == "1" else None


def left_in_place_message(request, under):
    """Message après l'enregistrement d'un créneau bloquant posé sur des rendez-vous : ils restent en place ; les
    demandes prioritaires à confirmer sur ces heures n'aboutiront pas si le blocage reste."""
    kept, claims = personal.split_under(under)
    texts = []
    if len(kept) == 1:
        texts.append(
            "1 rendez-vous déjà pris sur ce créneau reste en place\u00a0: rien n'est annulé. Ouvrez-le depuis l'agenda "
            "pour le déplacer ou l'annuler si besoin."
        )
    elif kept:
        texts.append(
            f"{len(kept)}{NBSP}rendez-vous déjà pris sur ce créneau restent en place\u00a0: rien n'est annulé. "
            "Ouvrez-les depuis l'agenda pour les déplacer ou les annuler si besoin."
        )
    if len(claims) == 1:
        texts.append(
            "1 demande prioritaire attend la confirmation de sa famille sur ces heures\u00a0: elle n'aboutira pas si "
            "elles sont encore bloquées quand la famille confirmera."
        )
    elif claims:
        texts.append(
            f"{len(claims)}{NBSP}demandes prioritaires attendent la confirmation de leur famille sur ces heures\u00a0: "
            "elles n'aboutiront pas si ces heures sont encore bloquées quand les familles confirmeront."
        )
    if texts:
        messages.info(request, " ".join(texts))


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------


@require_http_methods(["GET", "HEAD", "POST"])
def personal_slot_add(request):
    """Ajouter un créneau personnel dans l'agenda d'un professeur que l'agent gère.

    GET : formulaire (professeur, jour et heures éventuellement donnés par l'adresse : ?prof=3&jour=2026-11-12&
    debut=14:00&fin=15:00, depuis l'agenda). POST : enregistrement, ou liste des rendez-vous déjà pris à confirmer.
    """
    snapshot = permissions_of(request)
    teachers = managed_teachers(request, categories.PERSONAL)
    next_url = next_url_of(request)
    if not teachers:
        security.log_event("staff_action_refused", request, user=request.user, action="personal_slot_add")
        return message_page(
            request,
            403,
            "Ajout non autorisé",
            "Votre compte permet de consulter l'agenda, pas d'y ajouter des créneaux.",
        )
    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        form = PersonalSlotForm(request.POST, teachers=teachers)
        refused_teacher(request, teachers)
        if form.is_valid():
            teacher_id = form.teacher_id()
            if teacher_id not in snapshot.availability:  # garde-fou : la liste ne propose que les agendas gérés
                security.log_event("staff_action_refused", request, user=request.user, action="personal_slot_add")
                return message_page(
                    request, 403, "Ajout non autorisé", "Vous ne pouvez pas ajouter de créneau dans cet agenda."
                )
            values = values_of(form)
            until = form.repeat_until()
            skipped = []
            try:
                if until is not None:
                    slots, under, skipped = personal.add_series(
                        teacher_id, values, until, user=request.user, confirmed_ids=confirmed_ids(request, form)
                    )
                    slot = slots[0]
                else:
                    slot, under = personal.add(
                        teacher_id, values, user=request.user, confirmed_ids=confirmed_ids(request, form)
                    )
                    slots = [slot]
            except personal.BookingsUnderSlot as conflict:
                return form_page(request, form, teachers=teachers, next_url=next_url, conflict=conflict)
            except personal.PersonalSlotError as error:
                form.add_error(None, error.message)
            else:
                reminder = save_reminder(request, slot, form)
                for other in slots[1:]:
                    categories.set_reminder(request.user, categories.PERSONAL, other.pk, form.look_values()[2])
                security.log_event(
                    "staff_personal_slot_added",
                    request,
                    user=request.user,
                    teacher=teacher_id,
                    personal_slot=slot.pk,
                    starts_at=personal.journal_moment(slot.starts_at),
                    ends_at=personal.journal_moment(slot.ends_at),
                    blocks_bookings=slot.blocks_bookings,
                    **journal_counts(under),
                    **({"reminder": reminder} if reminder else {}),
                    **({"series_count": len(slots)} if len(slots) > 1 else {}),
                )
                if len(slots) > 1:
                    messages.success(
                        request, f"Créneau personnel ajouté chaque semaine : « {slot.title} », {series_text(slots)}."
                    )
                else:
                    messages.success(
                        request,
                        f"Créneau personnel ajouté : « {slot.title} », "
                        f"{period_text(slot.starts_at, slot.ends_at)}.",
                    )
                skipped_message(request, skipped)
                left_in_place_message(request, under)
                return redirect(agenda_after(next_url, slot))
    else:
        form = PersonalSlotForm(initial=add_initial(request, teachers, snapshot), teachers=teachers)
    return form_page(request, form, teachers=teachers, next_url=next_url)


def refused_teacher(request, teachers):
    """Agenda demandé hors de ceux que l'agent gère (requête forgée, ou droits retirés depuis l'affichage) : noté au
    journal, comme la saisie d'un rendez-vous et la page des actions. Le formulaire le refuse ensuite lui-même
    (« Vous ne pouvez pas ajouter de créneau dans l'agenda de ce professeur. ») : rien n'est créé, la saisie reste.
    """
    wanted = request.POST.get("prof") or ""
    if not wanted or wanted in {str(teacher.pk) for teacher in teachers}:
        return
    # Numéro du professeur demandé seulement s'il est fait de chiffres ordinaires (« ² ».isdigit() est vrai, mais
    # int(« ² ») échouerait).
    asked = {"teacher": int(wanted)} if re.fullmatch(r"[0-9]{1,9}", wanted) else {}
    security.log_event("staff_action_refused", request, user=request.user, action="personal_slot_add", **asked)


def add_initial(request, teachers, snapshot):
    """Valeurs proposées : professeur et jour de l'agenda d'où vient l'agent, heures éventuelles, blocage coché."""
    initial = {"blocks_bookings": True, **PersonalSlotForm.look_initial()}
    managed = {str(teacher.pk) for teacher in teachers}
    wanted = request.GET.get("prof") or ""
    user = request.user
    if wanted in managed:
        initial["prof"] = wanted
    elif len(teachers) == 1:
        initial["prof"] = str(teachers[0].pk)
    elif user.role == StaffUser.Role.PROFESSOR and str(user.teacher_id) in managed:
        initial["prof"] = str(user.teacher_id)
    day = timeutils.parse_iso_date(request.GET.get("jour"))
    initial["date"] = day if day is not None and day >= timeutils.local_today() else timeutils.local_today()
    for name, key in (("start_time", "debut"), ("end_time", "fin")):
        value = (request.GET.get(key) or "")[:5]
        if len(value) == 5 and value[2] == ":" and value.replace(":", "").isdigit():
            initial[name] = value
    return initial


@require_safe
def personal_slot_detail(request, pk):
    """Détail d'un créneau personnel (page complète, ou contenu seul avec ?fragment=1 pour la boîte de dialogue)."""
    snapshot = permissions_of(request)
    slot = visible_slot(request, pk)
    if slot is None:
        return slot_gone_page(request)
    now = timeutils.now()
    row = personal_row(slot, snapshot)
    next_url = next_url_of(request)
    under = []
    if slot.blocks_bookings and slot.ends_at > now:
        under = booking_items(personal.bookings_under(slot.teacher_id, slot.starts_at, slot.ends_at, now), now)
    context = {
        "nav_section": "agenda",
        "row": row,
        "period": period_text(slot.starts_at, slot.ends_at),
        "under": under,
        "under_counts": under_counts(under),
        "links": slot_links(slot.pk, next_url, movable=slot.ends_at > now),
        "series_count": len(personal.series_members(slot, now)) if slot.series is not None else 0,
        "next_url": next_url,
        "back_url": next_url or agenda_url(slot),
        # Venu d'une autre page que l'agenda (Disponibilités, par exemple) : le bouton y ramène et le dit.
        "back_label": "Retour à l'agenda" if comes_from_agenda(next_url) else "Retour à la page précédente",
    }
    if request.GET.get("fragment") == "1":
        return render(request, "staff/personal_slot_fragment.html", context)
    return render(request, "staff/personal_slot_detail.html", context)


@require_http_methods(["GET", "HEAD", "POST"])
def personal_slot_edit(request, pk):
    """Modifier un créneau personnel : jour, heures, titre, note, blocage (le professeur ne change pas)."""
    slot = visible_slot(request, pk)
    if slot is None:
        # Supprimé pendant que le formulaire était ouvert (ou hors des agendas de l'agent) : page claire, et la
        # saisie envoyée est redonnée pour ne pas la perdre.
        return slot_gone_page(request, typed=typed_values(request) if request.method == "POST" else None)
    next_url = next_url_of(request)
    refused = refuse_unless_manager(request, slot, "personal_slot_edit")
    if refused:
        return refused
    count = len(personal.series_members(slot)) if slot.series is not None else 0
    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        form = PersonalSlotForm(request.POST, teachers=[], slot=slot, series_count=count)
        if form.is_valid():
            unchanged = []
            whole = "scope" in form.fields and form.applies_to_series()
            try:
                if whole:
                    members, before, under, fields, unchanged = personal.update_series(
                        slot.pk,
                        values_of(form),
                        expected_updated_at=form.cleaned_data["modifie"],
                        confirmed_ids=confirmed_ids(request, form),
                    )
                    saved = next(member for member in members if member.pk == slot.pk)
                else:
                    saved, before, under, fields = personal.update(
                        slot.pk,
                        values_of(form),
                        expected_updated_at=form.cleaned_data["modifie"],
                        confirmed_ids=confirmed_ids(request, form),
                    )
                    members = [saved]
            except personal.BookingsUnderSlot as conflict:
                return form_page(request, form, slot=slot, next_url=next_url, conflict=conflict)
            except personal.SlotChanged as error:
                messages.error(request, error.message)
                return redirect(url_with_query("staff:personal_slot_detail", slot.pk, next=next_url))
            except personal.SlotGone as error:
                messages.error(request, error.message)
                return redirect(next_url or agenda_url(slot))
            except personal.PersonalSlotError as error:
                form.add_error(None, error.message)
            else:
                # Rappel de l'agent (propre à lui) : enregistré à part, il ne compte pas comme une modification du
                # créneau que voient ses collègues.
                reminder = save_reminder(request, saved, form)
                if not fields:
                    if reminder is not None:
                        security.log_event(
                            "staff_item_look_saved",
                            request,
                            user=request.user,
                            item_kind=categories.PERSONAL,
                            item_id=saved.pk,
                            reminder=reminder,
                        )
                        messages.success(request, reminder_message(reminder))
                    else:
                        messages.info(request, "Aucune modification à enregistrer.")
                    return redirect(agenda_after(next_url, saved))
                extra = {"reminder": reminder} if reminder is not None else {}
                if whole:
                    extra["series_count"] = len(members)
                security.log_event(
                    "staff_personal_slot_updated",
                    request,
                    user=request.user,
                    teacher=saved.teacher_id,
                    personal_slot=saved.pk,
                    before=before,
                    after=personal.snapshot(saved),
                    fields=fields,
                    **journal_counts(under),
                    **extra,
                )
                if whole:
                    messages.success(
                        request,
                        f"Série modifiée ({len(members)}{NBSP}dates à venir) : « {saved.title} », "
                        f"{period_text(saved.starts_at, saved.ends_at)} pour la date choisie.",
                    )
                else:
                    messages.success(
                        request,
                        f"Créneau personnel modifié : « {saved.title} », "
                        f"{period_text(saved.starts_at, saved.ends_at)}.",
                    )
                unchanged_message(request, unchanged)
                left_in_place_message(request, under)
                return redirect(agenda_after(next_url, saved))
    else:
        initial = PersonalSlotForm.initial_for(slot)
        initial["reminder"] = categories.reminder_of(request.user, categories.PERSONAL, slot.pk)
        form = PersonalSlotForm(initial=initial, teachers=[], slot=slot, series_count=count)
    return form_page(request, form, slot=slot, next_url=next_url)


@require_http_methods(["GET", "HEAD", "POST"])
def personal_slot_delete(request, pk):
    """Supprimer un créneau personnel : page de confirmation (GET), puis suppression (POST)."""
    slot = visible_slot(request, pk)
    if slot is None:
        return slot_gone_page(request, deleting=request.method == "POST")
    next_url = next_url_of(request)
    refused = refuse_unless_manager(request, slot, "personal_slot_delete")
    if refused:
        return refused
    period = period_text(slot.starts_at, slot.ends_at)
    count = len(personal.series_members(slot)) if slot.series is not None else 0
    scope_form = SeriesScopeForm(request.POST if request.method == "POST" else None, count=count) if count else None
    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        whole = scope_form is not None and scope_form.is_valid() and scope_form.applies_to_series()
        try:
            if whole:
                deleted, values = personal.delete_series(slot.pk, expected_teacher_id=slot.teacher_id)
            else:
                values, deleted = personal.delete(slot.pk, expected_teacher_id=slot.teacher_id), 1
        except personal.PersonalSlotError as error:
            messages.info(request, error.message)
            return redirect(next_url or agenda_url(slot))
        security.log_event(
            "staff_personal_slot_deleted",
            request,
            user=request.user,
            teacher=slot.teacher_id,
            personal_slot=slot.pk,
            starts_at=values["starts_at"],
            ends_at=values["ends_at"],
            blocks_bookings=values["blocks_bookings"],
            **({"series_count": deleted} if whole else {}),
        )
        if whole:
            text = f"Série supprimée : « {slot.title} », {deleted}{NBSP}dates à venir. Les dates passées restent."
        else:
            text = f"Créneau personnel supprimé : « {slot.title} », {period}."
        if slot.blocks_bookings and slot.ends_at > timeutils.now():
            text += (
                " Ces heures sont de nouveau proposées aux familles, si elles font partie des horaires du professeur."
            )
        messages.success(request, text)
        return redirect(next_url or agenda_url(slot))
    context = {
        "nav_section": "agenda",
        "row": personal_row(slot, permissions_of(request)),
        "period": period,
        "next_url": next_url,
        "back_url": url_with_query("staff:personal_slot_detail", slot.pk, next=next_url),
        "scope_form": scope_form,
    }
    return render(request, "staff/personal_slot_delete.html", context)
