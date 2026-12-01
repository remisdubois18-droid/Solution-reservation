"""Administration : professeurs (liste, ajout, fiche, « Changer l'ordre », « Retirer de la réservation »,
suppression d'un professeur créé par erreur). Règles communes : administration/views_admin.py.

Choix du propriétaire (version 0.7.0-rc2, noms 11, 12, 14, 15 et 32) : une action principale par ligne de la liste
(« Ouvrir la fiche ») et un menu « Autres actions » (élément details, sans script) ; l'ordre se change sur sa propre
page (« Monter » / « Descendre ») et le champ numérique « Ordre d'affichage » a quitté la fiche ; « Retirer de la
réservation » / « Remettre dans la réservation » (bouton qui n'est pas rouge, sans confirmation : l'action se défait
d'un clic) ; la durée d'un rendez-vous se règle dans les Disponibilités (la fiche l'affiche avec un lien « Changer ») ;
« Couper le lien avec Outlook » et « Aide Outlook pas à pas ».
"""

from urllib.parse import urlencode

from django.contrib import messages
from django.db import IntegrityError, transaction
from django.db.models import Count, ProtectedError, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts import services as account_services
from administration.common import (
    DEFAULT_COLOR,
    TOO_MANY_MAILS,
    Role,
    allow_mail_action,
    confirmation_page,
    log,
    log_about,
    move_item,
    page,
    posted_data,
    return_url,
    safe_color,
)
from administration.decorators import administrator_required
from administration.forms_admin import (
    EMAIL_TAKEN,
    RIGHTS_FIELDS,
    TeacherCreateForm,
    TeacherForm,
    account_snapshot,
    snapshot_changes,
    teacher_snapshot,
)
from administration.views_availability import has_schedule, own_durations, schedule_annotations
from core import timeutils
from core.francais import de
from core.models import (
    Booking,
    OutboundEmail,
    SiteSettings,
    StaffUser,
    Teacher,
)
from core.services import availability as availability_service
from core.services import mail as mail_service
from core.services import outlook

# ---------------------------------------------------------------------------
# Professeurs
# ---------------------------------------------------------------------------


@administrator_required
@require_safe
def teachers(request):
    now = timeutils.now()
    upcoming = Q(bookings__starts_at__gte=now) & ~Q(bookings__status=Booking.Status.CANCELLED)
    teachers_list = list(
        Teacher.objects.annotate(
            bookings_total=Count("bookings", distinct=True),
            bookings_upcoming=Count("bookings", filter=upcoming, distinct=True),
            accounts_total=Count("accounts", distinct=True),
            **schedule_annotations(now),
        ).order_by("position", "display_name")
    )
    rows = [
        {
            "teacher": teacher,
            "color": safe_color(teacher.color),
            "has_schedule": teacher.has_weekly or teacher.has_opening,
            **teacher_links(teacher),
        }
        for teacher in teachers_list
    ]
    return page(
        request,
        "administration/admin_teachers.html",
        "teachers",
        "Professeurs",
        rows=rows,
        here=reverse("administration:teachers"),
    )


def teacher_links(teacher):
    """Adresses des pages d'un professeur citées par la liste et par la fiche (Disponibilités et leurs sections).

    Les pages visées revérifient elles-mêmes les droits (views_availability)."""
    availability = reverse("administration:availability")
    return {
        "availability_url": f"{availability}?{urlencode({'prof': teacher.pk})}",
        # « Ajouter des horaires habituels » : le formulaire d'ajout directement.
        "schedule_url": reverse("administration:availability_weekly_add", args=[teacher.pk]),
        # « Changer » la durée : la section #duree, formulaire ouvert (même adresse que l'agenda).
        "duration_url": f"{availability}?{urlencode({'prof': teacher.pk, 'changer': 'duree'})}#duree",
        "priority_url": reverse("administration:availability_open_add", kwargs={"teacher_id": teacher.pk})
        + "?"
        + urlencode({"prioritaire": "1"}),
        "closure_url": reverse("administration:availability_closure_add", kwargs={"teacher_id": teacher.pk}),
    }


@administrator_required
@require_safe
def teacher_order(request):
    """« Changer l'ordre » : une page avec « Monter » / « Descendre » (le numéro d'ordre ne se saisit plus).

    Chaque bouton poste vers teacher_move (POST + jeton CSRF), qui revient ici, à la ligne du professeur (ancre)."""
    teachers_list = list(Teacher.objects.order_by("position", "display_name"))
    rows = [
        {
            "pk": teacher.pk,
            "name": teacher.display_name,
            "retired": not teacher.active,
            "move_url": reverse("administration:teacher_move", kwargs={"pk": teacher.pk}),
            "is_first": index == 0,
            "is_last": index == len(teachers_list) - 1,
        }
        for index, teacher in enumerate(teachers_list)
    ]
    return page(
        request,
        "administration/admin_list_order.html",
        "teachers",
        "Changer l'ordre des professeurs",
        "Les familles voient les professeurs dans cet ordre. Chaque bouton déplace le professeur d'une place.",
        rows=rows,
        here=reverse("administration:teacher_order"),
        back_url=reverse("administration:teachers"),
        back_label="Retour à la liste des professeurs",
        list_label="Professeurs, dans l'ordre où les familles les voient",
        retired_label="Retiré de la réservation",
        empty_title="Aucun professeur enregistré",
    )


@administrator_required
@require_http_methods(["GET", "POST"])
def teacher_create(request):
    """Ajout d'un professeur et de son compte (rôle Professeur, invitation par e-mail), enregistrés ensemble."""
    form = TeacherCreateForm(posted_data(request))
    if request.method == "POST" and form.is_valid():
        if not allow_mail_action(request):
            form.add_error(None, TOO_MANY_MAILS)
        else:
            data = form.cleaned_data
            try:
                with transaction.atomic():
                    teacher = form.save(commit=False)
                    copied = not teacher.notification_email and mail_service.domain_allowed(
                        data["account_email"], mail_service.notification_domains()
                    )
                    if copied:
                        teacher.notification_email = data["account_email"]  # ses notifications arrivent dans sa boîte
                    teacher.save()
                    account = StaffUser.objects.create_user(
                        email=data["account_email"],
                        full_name=teacher.display_name,
                        role=Role.PROFESSOR,
                        teacher=teacher,
                        all_teachers=data["account_all_teachers"],
                        contacts_scope=data["account_contacts"],
                    )
                    account_services.send_invitation(account, request)
            except IntegrityError:
                # Un autre administrateur vient de créer un compte avec cette adresse.
                form.add_error("account_email", EMAIL_TAKEN)
            else:
                log(request, "admin_teacher_created", teacher=teacher.pk, name=teacher.display_name)
                rights = {name: value for name, value in account_snapshot(account).items() if name in RIGHTS_FIELDS}
                log_about(request, "admin_user_created", account, **rights)
                next_step = (
                    "Il reste à ajouter ses horaires habituels (bouton «\u00a0Disponibilités\u00a0» en haut de sa "
                    "fiche), pour que des créneaux soient proposés aux familles."
                    if teacher.active
                    else "Il reste à ajouter ses horaires habituels (bouton «\u00a0Disponibilités\u00a0» en haut de sa "
                    "fiche), puis à choisir «\u00a0Remettre dans la réservation\u00a0» pour que les familles puissent "
                    "réserver."
                )
                # Phrases sans accord : le genre du professeur n'est pas connu.
                messages.success(
                    request,
                    f"Fiche et compte créés pour {teacher.display_name}\u00a0: une invitation est envoyée à "
                    f"{account.email} pour choisir son mot de passe. {next_step}",
                )
                if not teacher.notification_email:
                    messages.info(
                        request,
                        "Son adresse de notification est vide\u00a0: l'adresse du compte n'est pas dans les domaines "
                        "autorisés («\u00a0Données et sécurité\u00a0», «\u00a0Informations aux familles\u00a0»). "
                        "Indiquez-en une ci-dessous, ou laissez le professeur la choisir depuis «\u00a0Mes "
                        "notifications\u00a0».",
                    )
                return redirect("administration:teacher_edit", pk=teacher.pk)
    return page(
        request,
        "administration/admin_teacher_form.html",
        "teachers",
        "Ajouter un professeur",
        form=form,
        teacher=None,
        color=DEFAULT_COLOR,
    )


@administrator_required
@require_http_methods(["GET", "POST"])
def teacher_edit(request, pk):
    teacher = get_object_or_404(Teacher, pk=pk)  # affichage (voir la remarque de user_edit)
    form = TeacherForm(posted_data(request), instance=Teacher.objects.get(pk=pk))
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        changes = snapshot_changes(form.before, teacher_snapshot(saved), form.before.keys())
        if changes:
            log(request, "admin_teacher_updated", teacher=saved.pk, changes=changes)
            messages.success(request, f"Les informations {de(saved.display_name)} sont enregistrées.")
        else:
            messages.info(request, "Aucune modification à enregistrer.")
        return redirect("administration:teacher_edit", pk=saved.pk)
    return page(
        request,
        "administration/admin_teacher_form.html",
        "teachers",
        f"Professeur\u00a0: {teacher.display_name}",
        form=form,
        teacher=teacher,
        color=safe_color(teacher.color),
        linked_accounts=[
            {"account": account, "invited": account.is_active and account.is_invited}
            for account in teacher.accounts.order_by("full_name")
        ],
        new_account_url=reverse("administration:user_create")
        + "?"
        + urlencode({"role": Role.PROFESSOR, "teacher": teacher.pk, "nom": teacher.display_name}),
        notification_block=notification_block(teacher),
        outlook=outlook_block(teacher),
        here=reverse("administration:teacher_edit", kwargs={"pk": teacher.pk}),
        own_durations_note=own_durations_note(teacher),
        **teacher_links(teacher),
        **teacher_usage(teacher),
    )


# Au-delà, la phrase ne cite pas les durées : la page Disponibilités donne celle de chaque plage.
OWN_DURATIONS_LISTED = 3


def own_durations_note(teacher):
    """Phrase de la fiche, sous « Durée habituelle », quand des horaires ou des créneaux ont leur propre durée
    (« Certains horaires ont leur propre durée : 15 minutes, 1 heure (voir les Disponibilités). ») ; "" sinon."""
    durations = own_durations(teacher)
    if not durations:
        return ""
    if len(durations) > OWN_DURATIONS_LISTED:
        return "Certains horaires ont leur propre durée (voir les Disponibilités)."
    listed = ", ".join(availability_service.duration_text(minutes) for minutes in durations)
    return f"Certains horaires ont leur propre durée\u00a0: {listed} (voir les Disponibilités)."


# ---------------------------------------------------------------------------
# Lien avec Outlook d'un professeur (core/services/outlook.py)
# ---------------------------------------------------------------------------

OUTLOOK_FEED_OFF = "L'abonnement d'agenda n'est pas activé (Réglages, «\u00a0Lien avec Outlook\u00a0»)."


def outlook_block(teacher):
    """Ce que la fiche montre du lien avec Outlook de ce professeur (None si le lien n'est pas activé).

    L'administrateur voit l'adresse d'abonnement (il peut la transmettre au professeur), la crée, la change ou coupe
    le lien (« Couper le lien avec Outlook » : l'adresse cesse de fonctionner). Les invitations n'ont rien à régler
    ici : elles suivent les notifications du professeur.
    """
    site = SiteSettings.load()
    if not outlook.any_enabled(site):
        return None
    feed = outlook.feed_of(teacher)
    return {
        "feed_enabled": outlook.feed_enabled(site),
        "invitations_enabled": outlook.invitations_enabled(site),
        "feed": feed,
        "feed_url": outlook.feed_url(feed) if feed is not None else "",
        "receives_invitations": teacher.notify_each_event and bool(mail_service.teacher_address(teacher, site)),
    }


@administrator_required
@require_POST
def teacher_outlook(request, pk):
    """Créer l'adresse d'abonnement d'un professeur (« creer »), ou choisir d'y ajouter ses créneaux personnels."""
    teacher = get_object_or_404(Teacher, pk=pk)
    back = reverse("administration:teacher_edit", kwargs={"pk": pk}) + "#lien-outlook"
    feed = outlook.feed_of(teacher)
    if request.POST.get("action") == "personnels":
        include = request.POST.get("include_personal") == "on"
        if feed is None:
            messages.error(request, "Créez d'abord l'adresse d'abonnement.")
        elif feed.include_personal != include:
            feed.include_personal = include
            feed.save(update_fields=["include_personal"])
            log(request, "outlook_feed_updated", teacher=teacher.pk, include_personal=include)
            messages.success(request, "Le contenu de l'abonnement est enregistré.")
        else:
            messages.info(request, "Aucune modification à enregistrer.")
        return redirect(back)
    if not outlook.feed_enabled():
        messages.error(request, OUTLOOK_FEED_OFF)
    elif feed is not None:
        messages.info(request, "Ce professeur a déjà une adresse d'abonnement.")
    else:
        outlook.issue_feed(teacher)
        log(request, "outlook_feed_created", teacher=teacher.pk)
        messages.success(request, f"L'adresse d'abonnement {de(teacher.display_name)} est prête.")
    return redirect(back)


@administrator_required
@require_http_methods(["GET", "POST"])
def teacher_outlook_renew(request, pk):
    return teacher_outlook_confirmed(request, pk, renew=True)


@administrator_required
@require_http_methods(["GET", "POST"])
def teacher_outlook_revoke(request, pk):
    return teacher_outlook_confirmed(request, pk, renew=False)


def teacher_outlook_confirmed(request, pk, renew):
    """Changer (nouvelle adresse) ou couper le lien avec Outlook (l'adresse d'abonnement ne fonctionne plus) :
    confirmation (GET), puis action (POST). L'adresse n'est jamais écrite au journal."""
    teacher = get_object_or_404(Teacher, pk=pk)
    back = reverse("administration:teacher_edit", kwargs={"pk": pk}) + "#lien-outlook"
    if request.method == "POST":
        if outlook.feed_of(teacher) is None:
            # Lien coupé entre-temps (par le professeur ou un autre administrateur) : rien à changer.
            messages.info(request, "Ce professeur n'a pas d'adresse d'abonnement.")
            return redirect(back)
        if renew:
            if not outlook.feed_enabled():
                messages.error(request, OUTLOOK_FEED_OFF)
                return redirect(back)
            outlook.issue_feed(teacher)
            log(request, "outlook_feed_renewed", teacher=teacher.pk)
            messages.success(
                request,
                "La nouvelle adresse est prête. Transmettez-la au professeur : il remplace l'ancien calendrier dans "
                "Outlook.",
            )
        else:
            outlook.revoke_feed(teacher)
            log(request, "outlook_feed_revoked", teacher=teacher.pk)
            messages.success(
                request,
                f"Le lien avec Outlook {de(teacher.display_name)} est coupé\u00a0: son adresse d'abonnement ne "
                "fonctionne plus.",
            )
        return redirect(back)
    if renew:
        return confirmation_page(
            request,
            f"Changer l'adresse d'abonnement {de(teacher.display_name)}\u00a0?",
            "L'adresse actuelle cessera aussitôt de fonctionner : le calendrier déjà ajouté dans Outlook ne se mettra "
            "plus à jour. Le professeur devra ajouter la nouvelle adresse.",
            "Changer l'adresse",
            back,
            section="teachers",
        )
    return confirmation_page(
        request,
        f"Couper le lien avec Outlook {de(teacher.display_name)}\u00a0?",
        "L'adresse d'abonnement cessera aussitôt de fonctionner\u00a0: le calendrier ajouté dans Outlook ne se mettra "
        "plus à jour. Une nouvelle adresse pourra être créée plus tard.",
        "Couper le lien avec Outlook",
        back,
        danger=True,
        section="teachers",
    )


def notification_block(teacher):
    """Pourquoi aucun e-mail ne part vers l'adresse de notification de ce professeur (texte vide si elle sert)."""
    if not teacher.notification_email:
        return ""
    domains = mail_service.notification_domains()
    if not mail_service.domain_allowed(teacher.notification_email, domains):
        return (
            "Aucun e-mail n'est envoyé à ce professeur\u00a0: son adresse de notification n'est pas dans les domaines "
            f"autorisés. Indiquez une adresse qui se termine par {mail_service.domains_label(domains)}."
        )
    if mail_service.teacher_has_left(teacher):
        return (
            "Aucun e-mail n'est envoyé à ce professeur\u00a0: son compte Professeur est désactivé. S'il reprend ses "
            "rendez-vous, réactivez ce compte (section «\u00a0Compte de l'espace agents\u00a0», plus bas, bouton "
            "«\u00a0Ouvrir le compte\u00a0», puis «\u00a0Réactiver le compte\u00a0»)."
        )
    return ""


def account_never_used(account):
    """Compte Professeur créé avec le professeur et jamais utilisé : invitation (ou activation) en attente, aucune
    connexion, aucun téléphone. Seul ce cas permet de supprimer le compte avec le professeur (audit ux-agents#12 :
    professeur ajouté par erreur, faute de frappe, doublon). Un compte qui a servi ne part pas avec le professeur : il
    se désactive, puis peut être supprimé depuis sa fiche (version 0.4.1, views_accounts_delete), le journal gardant
    son nom ; le professeur, sans compte, redevient alors supprimable s'il n'a aucun rendez-vous."""
    return account.role == Role.PROFESSOR and not account_used(account)


def account_used(account):
    """Compte qui a déjà servi : une connexion, un téléphone enregistré, ou plus en attente d'invitation."""
    return account.last_login is not None or account.has_mfa or not account.is_invited


def teacher_usage(teacher):
    """Ce qui rattache un professeur au reste de l'application (et empêche de le supprimer)."""
    now = timeutils.now()
    bookings = teacher.bookings.all()
    accounts = list(teacher.accounts.order_by("full_name"))
    return {
        "bookings_total": bookings.count(),
        # Une demande prioritaire à confirmer n'est pas un rendez-vous (elle n'occupe aucun créneau).
        "bookings_upcoming": bookings.filter(starts_at__gte=now).exclude(status__in=Booking.FREEING_STATUSES).count(),
        "accounts_total": len(accounts),
        # Comptes jamais utilisés, supprimables avec le professeur (liste vide si l'un d'eux a servi).
        "unused_accounts": accounts if accounts and all(account_never_used(item) for item in accounts) else [],
        # Pourquoi un compte associé empêche la suppression (relecture 1 : un compte Gestionnaire ou Lecteur jamais
        # utilisé était dit « déjà servi ») : "used" si l'un a servi, sinon "role" (compte qui n'est pas Professeur).
        "account_blocker": account_blocker(accounts),
    }


def account_blocker(accounts):
    """« used » si un compte associé a déjà servi, « role » si aucun n'a servi mais l'un n'est pas un compte
    Professeur, « » si tous sont supprimables avec le professeur (ou s'il n'y en a aucun)."""
    if any(account_used(item) for item in accounts):
        return "used"
    if any(item.role != Role.PROFESSOR for item in accounts):
        return "role"
    return ""


ACCOUNT_BLOCKER_TEXTS = {
    "used": "un compte associé a déjà servi",
    "role": "un compte associé n'est pas un compte Professeur (seul un compte Professeur jamais utilisé se supprime "
    "avec le professeur)",
}


@administrator_required
@require_POST
def teacher_toggle(request, pk):
    """« Retirer de la réservation » (le professeur n'est plus proposé aux familles) ou « Remettre dans la
    réservation ». Sans confirmation : l'action se défait d'un clic, et rien n'est perdu (rendez-vous, horaires).

    Le champ « active » (« 1 » ou « 0 »), envoyé par les boutons, dit l'état voulu : un double clic ou un second
    onglet ne défait pas l'action. Si le professeur est déjà dans cet état, rien n'est enregistré ni inscrit au
    journal de sécurité (qui ne compte ainsi que les vrais changements), et un message le dit. Sans ce champ (ancien
    formulaire), l'état est inversé, comme avant."""
    wanted = request.POST.get("active")
    with transaction.atomic():
        teacher = get_object_or_404(Teacher.objects.select_for_update(), pk=pk)
        target = (wanted == "1") if wanted in ("0", "1") else not teacher.active
        changed = target != teacher.active
        if changed:
            teacher.active = target
            teacher.save(update_fields=["active"])
    if not changed:
        # Phrases sans accord : le genre du professeur n'est pas connu.
        if teacher.active:
            text = f"Les familles peuvent déjà réserver avec {teacher.display_name}\u00a0: rien n'a changé."
        else:
            text = f"Les familles ne peuvent déjà plus réserver avec {teacher.display_name}\u00a0: rien n'a changé."
        messages.info(request, text)
        return redirect(return_url(request, reverse("administration:teachers")))
    log(request, "admin_teacher_activation", teacher=teacher.pk, name=teacher.display_name, active=teacher.active)
    # Phrases sans accord (« Les familles peuvent réserver avec… ») : le genre du professeur n'est pas connu.
    if teacher.active:
        if has_schedule(teacher):
            text = f"Les familles peuvent de nouveau réserver avec {teacher.display_name}."
        else:
            text = (
                f"Les familles pourront réserver avec {teacher.display_name} dès que des horaires habituels seront "
                "enregistrés\u00a0: ajoutez-en dans ses Disponibilités."
            )
        messages.success(request, text)
    else:
        usage = teacher_usage(teacher)
        text = (
            f"Les familles ne peuvent plus réserver avec {teacher.display_name}. Pour annuler, choisissez "
            "«\u00a0Remettre dans la réservation\u00a0»."
        )
        upcoming = usage["bookings_upcoming"]
        if upcoming == 1:
            text += " Son rendez-vous à venir est conservé."
        elif upcoming:
            text += f" Ses {upcoming} rendez-vous à venir sont conservés."
        if not Teacher.objects.filter(active=True).exists():
            text += " Attention\u00a0: plus aucun professeur n'est proposé aux familles."
        messages.success(request, text)
    return redirect(return_url(request, reverse("administration:teachers")))


@administrator_required
@require_POST
def teacher_move(request, pk):
    """« Monter » / « Descendre » de la page « Changer l'ordre » (POST + jeton CSRF)."""
    direction = request.POST.get("direction")
    if direction not in ("up", "down"):
        raise Http404
    move_item(Teacher, pk, direction)
    log(request, "admin_teacher_reordered", teacher=pk, direction=direction)
    # Pas de message, comme pour les instruments (views_lists.list_item_move) : la page « Changer l'ordre » revient à
    # la ligne du professeur (ancre), et Tab mène à son bouton suivant ; un message prendrait le focus en haut de page.
    return redirect(return_url(request, reverse("administration:teacher_order")))


@administrator_required
@require_http_methods(["GET", "POST"])
def teacher_delete(request, pk):
    """Suppression définitive : seulement pour un professeur sans rendez-vous, et sans compte associé ou avec un
    compte jamais utilisé (invitation en attente, aucune connexion), supprimé avec lui (audit ux-agents#12)."""
    teacher = get_object_or_404(Teacher, pk=pk)
    edit_url = reverse("administration:teacher_edit", kwargs={"pk": pk})
    usage = teacher_usage(teacher)
    if usage["bookings_total"]:
        messages.error(
            request,
            f"{teacher.display_name} a des rendez-vous (passés, à venir ou annulés)\u00a0: il ne peut pas être "
            "supprimé. Choisissez plutôt «\u00a0Retirer de la réservation\u00a0»\u00a0: il ne sera plus proposé "
            "aux familles et son historique reste intact.",
        )
        return redirect(edit_url)
    accounts = usage["unused_accounts"]
    if usage["accounts_total"] and not accounts:
        messages.error(
            request,
            f"{teacher.display_name} ne peut pas être supprimé parce qu'"
            f"{ACCOUNT_BLOCKER_TEXTS.get(usage['account_blocker'], ACCOUNT_BLOCKER_TEXTS['used'])}. Pour ne "
            "plus proposer ce professeur, choisissez «\u00a0Retirer de la réservation\u00a0». Si la personne est "
            "partie, désactivez son compte, puis supprimez-le définitivement depuis sa fiche. Si le compte doit "
            "servir à autre chose, changez son rôle ou retirez-lui ce professeur associé. Vous pourrez ensuite "
            "supprimer le professeur.",
        )
        return redirect(edit_url)
    if request.method == "POST":
        name = teacher.display_name
        try:
            with transaction.atomic():
                locked = Teacher.objects.select_for_update().get(pk=pk)
                fresh_accounts = list(StaffUser.objects.select_for_update().filter(teacher=locked).order_by("pk"))
                if {item.pk for item in fresh_accounts} != {item.pk for item in accounts} or not all(
                    account_never_used(item) for item in fresh_accounts
                ):
                    raise ProtectedError("compte utilisé entre-temps", fresh_accounts)
                for account in fresh_accounts:
                    # L'invitation (ou l'e-mail d'activation) qui n'est pas encore partie ne partira plus.
                    mail_service.cancel_unsent(
                        OutboundEmail.objects.filter(kind__startswith="staff_", to_address__iexact=account.email)
                    )
                    log(request, "admin_user_deleted", name=account.full_name, email=account.email, teacher=pk)
                    # Ses lignes du journal (invitation envoyée, compte créé) gardent son nom.
                    account_services.keep_names_of_deleted_account(account)
                    account.delete()
                locked.delete()
        except ProtectedError:
            # Un rendez-vous vient d'être pris, ou le compte vient d'être activé, entre la confirmation et le clic.
            messages.error(
                request,
                f"{name} vient de recevoir un rendez-vous, ou son compte vient d'être activé\u00a0: il ne peut plus "
                "être supprimé. Choisissez plutôt «\u00a0Retirer de la réservation\u00a0».",
            )
            return redirect(edit_url)
        except Teacher.DoesNotExist:
            messages.info(request, f"{name} a déjà été supprimé.")
            return redirect("administration:teachers")
        log(request, "admin_teacher_deleted", teacher=pk, name=name)
        if accounts:
            messages.success(
                request, f"{name} et son compte sont supprimés\u00a0; l'invitation envoyée ne fonctionne plus."
            )
        else:
            messages.success(request, f"{name} est supprimé.")
        return redirect("administration:teachers")
    points = ["Ses horaires habituels, créneaux ponctuels et prioritaires, fermetures et créneaux personnels sont "
        "supprimés avec lui."]
    if accounts:
        emails = ", ".join(item.email for item in accounts)
        points.append(
            f"Son compte de l'espace agents ({emails}), jamais utilisé, est supprimé aussi\u00a0: le lien de "
            "l'invitation déjà envoyée ne fonctionnera plus. Pour un professeur à garder sous un autre nom ou une "
            "autre adresse, corrigez plutôt sa fiche et son compte."
        )
    points.append(
        "Cette action est irréversible. Pour simplement ne plus le proposer, choisissez plutôt «\u00a0Retirer de la "
        "réservation\u00a0»."
    )
    return confirmation_page(
        request,
        f"Supprimer {teacher.display_name}{' et son compte' if accounts else ''}\u00a0?",
        "Ce professeur n'a aucun rendez-vous\u00a0: il peut être supprimé définitivement.",
        "Supprimer définitivement",
        edit_url,
        points=points,
        danger=True,
        section="teachers",
    )
