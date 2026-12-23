"""Administration : professeurs (liste, ajout, fiche, « Changer l'ordre », « Retirer de la réservation »,
suppression d'un professeur créé par erreur). Règles communes : administration/views_admin.py.

Choix du propriétaire (version 0.7.0-rc2, noms 11, 12, 14, 15 et 32) : une action principale par ligne de la liste
(« Ouvrir la fiche ») et un menu « Autres actions » (élément details, sans script) ; l'ordre se change sur sa propre
page (« Monter » / « Descendre ») et le champ numérique « Ordre d'affichage » a quitté la fiche ; « Retirer de la
réservation » / « Remettre dans la réservation » (bouton qui n'est pas rouge, sans confirmation : l'action se défait
d'un clic) ; la durée d'un rendez-vous se règle dans les Disponibilités (la fiche l'affiche avec un lien « Changer »).
Le lien avec Outlook (noms 14, 15 et 32 : « Couper le lien avec Outlook », « Aide Outlook pas à pas ») est retiré dans
la même version : ses anciennes adresses mènent à la fiche du professeur, sans rien écrire.
"""

from urllib.parse import urlencode

from django.contrib import messages
from django.db import IntegrityError, transaction
from django.db.models import Count, ProtectedError, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts import recent_proof
from accounts import services as account_services
from administration.common import (
    DEFAULT_COLOR,
    FULL_ACCESS_LEAD,
    TOO_MANY_MAILS,
    Role,
    Source,
    allow_mail_action,
    confirmation_page,
    grants_full_access,
    log,
    log_about,
    move_item,
    page,
    posted_data,
    return_url,
    safe_color,
)
from administration.decorators import admin_access, refuse
from administration.forms_admin import (
    EMAIL_TAKEN,
    RIGHTS_FIELDS,
    GuardError,
    TeacherCreateForm,
    TeacherForm,
    account_snapshot,
    snapshot_changes,
    teacher_snapshot,
)
from administration.views_accounts import entry_text
from administration.views_availability import describe_period, has_schedule, own_durations, schedule_annotations
from core import permissions, timeutils
from core.francais import de
from core.models import (
    Booking,
    OutboundEmail,
    Profile,
    StaffUser,
    Teacher,
)
from core.services import availability as availability_service
from core.services import mail as mail_service
from core.services import school_closure
from core.services.booking import Actor

# ---------------------------------------------------------------------------
# Professeurs
# ---------------------------------------------------------------------------


def teacher_or_404(request, pk, queryset=None):
    """Le professeur, ou 404 s'il n'existe pas ou sort du périmètre d'un agent limité à certains agendas (audit du
    21/12/2026, DRO-01 : modifier, retirer, supprimer une fiche est réservé aux agents qui voient cet agenda)."""
    teacher = get_object_or_404(Teacher if queryset is None else queryset, pk=pk)
    if not permissions.teacher_in_perimeter(request.user, teacher.pk):
        raise Http404("Professeur introuvable.")
    return teacher


def refuse_if_limited(request):
    """L'ordre des professeurs est celui que voient toutes les familles : il ne se change que sans limite d'agendas."""
    return refuse(request) if permissions.limited_to_perimeter(request.user) else None


@admin_access("teachers_admin")
@require_safe
def teachers(request):
    now = timeutils.now()
    upcoming = Q(bookings__starts_at__gte=now) & ~Q(bookings__status=Booking.Status.CANCELLED)
    teachers_qs = Teacher.objects.all()
    if permissions.limited_to_perimeter(request.user):
        teachers_qs = teachers_qs.filter(pk__in=permissions.perimeter_teacher_ids(request.user))
    teachers_list = list(
        teachers_qs.annotate(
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


@admin_access("teachers_admin", write=True)
@require_safe
def teacher_order(request):
    """« Changer l'ordre » : une page avec « Monter » / « Descendre » (le numéro d'ordre ne se saisit plus).

    Chaque bouton poste vers teacher_move (POST + jeton CSRF), qui revient ici, à la ligne du professeur (ancre)."""
    refused = refuse_if_limited(request)
    if refused:
        return refused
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
        retired_label="Hors réservation",
        empty_title="Aucun professeur enregistré",
    )


@admin_access("teachers_admin", write=True)
@require_http_methods(["GET", "POST"])
def teacher_create(request):
    """Ajout d'un professeur et de son compte (rôle Professeur), enregistrés ensemble. Compte local : invitation par
    e-mail ; compte de l'annuaire ou Microsoft (version 1.1.0) : le compte est relié à son entrée, et l'e-mail
    d'activation part à la place de l'invitation (accounts.services.switch_auth_source).

    Version 1.4.0 : le compte est créé en même temps, donc il faut aussi « Comptes des agents » en Modification."""
    if permissions.admin_level(request.user, "accounts_admin") != permissions.Level.WRITE:
        return refuse(request)
    form = TeacherCreateForm(posted_data(request))
    if request.method == "POST" and form.is_valid():
        # Droits du compte de ce professeur (nouveau compte, ou compte Lecteur existant qui devient Professeur) : mêmes
        # garde-fous que la création d'un compte (version 1.4.0, relecture).
        gives_profile = form.existing_account is None or form.existing_account.role == Role.READER
        profile = Profile.for_teacher(form.cleaned_data["account_contacts"])
        refusal = teacher_account_refusal(request.user, profile, form.cleaned_data["account_all_teachers"])
        if gives_profile and refusal:
            form.add_error(None, refusal)
        elif gives_profile and grants_full_access(Role.PROFESSOR, profile.contacts_scope, profile):
            proven, error = recent_proof.verify_posted_code(request, "admin_account")
            if not proven:
                return recent_proof.step_up_page(
                    request,
                    title="Ajouter un professeur",
                    lead=FULL_ACCESS_LEAD,
                    submit_label="Confirmer et ajouter",
                    cancel_url=reverse("administration:teacher_create"),
                    error=error,
                )
    if request.method == "POST" and form.is_valid() and form.existing_account is not None:
        # Adresse d'un compte existant, case « Relier ce professeur à ce compte » cochée (sinon formulaire refusé).
        teacher = link_existing_account(request, form)
        if teacher is not None:
            return redirect("administration:teacher_edit", pk=teacher.pk)
    elif request.method == "POST" and form.is_valid():
        if not allow_mail_action(request):
            form.add_error(None, TOO_MANY_MAILS)
        else:
            data = form.cleaned_data
            entry = form.directory_entry  # compte de l'annuaire : l'entrée trouvée par le formulaire ; sinon None
            oidc_id = form.oidc_external_id  # compte Microsoft : l'identifiant épinglé ; sinon ""
            try:
                # Fiche, compte et e-mail (invitation ou activation) sont enregistrés ensemble : l'un sans l'autre
                # n'existe pas.
                with transaction.atomic():
                    teacher = form.save(commit=False)
                    copied = not teacher.notification_email and mail_service.domain_allowed(
                        data["account_email"], mail_service.notification_domains()
                    )
                    if copied:
                        teacher.notification_email = data["account_email"]  # ses notifications arrivent dans sa boîte
                    teacher.save()
                    permissions.add_to_perimeter(request.user, teacher)  # DRO-01 : il garde la main sur sa fiche
                    closed = school_closure.apply_to_new_teacher(teacher, actor=Actor.staff(request.user))
                    # Profil « Le sien » tel que l'administrateur l'a réglé (page Profils).
                    profile = Profile.for_teacher(data["account_contacts"])
                    if not permissions.can_assign_profile(request.user, profile):
                        raise GuardError(
                            f"Le profil «\u00a0{profile.name}\u00a0» a plus de droits que le vôtre\u00a0: demandez à "
                            "un administrateur d'ajouter ce professeur."
                        )
                    account = StaffUser.objects.create_user(
                        email=data["account_email"],
                        full_name=teacher.display_name,
                        profile=profile,
                        teacher=teacher,
                        all_teachers=data["account_all_teachers"],
                    )
                    if entry is not None:
                        # Source, identifiant de l'entrée, mot de passe inutilisable, e-mail d'activation, journal.
                        account_services.switch_auth_source(
                            account, Source.LDAP, external_id=entry.external_id, by=request.user, request=request
                        )
                    elif oidc_id:
                        account_services.switch_auth_source(
                            account, Source.OIDC, external_id=oidc_id, by=request.user, request=request
                        )
                    else:
                        account_services.send_invitation(account, request)
            except GuardError as error:
                form.add_error(None, str(error))  # version 1.4.0 : profil plus large que celui du gestionnaire
            except IntegrityError:
                # Un autre administrateur vient de créer un compte avec cette adresse, ou de relier la même entrée.
                form.explain_conflict()
            except ValueError as error:
                if entry is None and not oidc_id:
                    raise
                # Refus de switch_auth_source (message affichable), par exemple entrée reliée entre-temps.
                form.add_error(None, str(error))
            else:
                log(request, "admin_teacher_created", teacher=teacher.pk, name=teacher.display_name)
                rights = {name: value for name, value in account_snapshot(account).items() if name in RIGHTS_FIELDS}
                if entry is not None or oidc_id:
                    rights["source"] = account.auth_source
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
                if entry is not None:
                    sent = (
                        f"compte relié à {entry_text(entry)}. Un e-mail d'activation est envoyé à "
                        f"{account.email}\u00a0: la personne y saisira le mot de passe de sa session, puis "
                        "configurera sa double authentification."
                    )
                elif oidc_id:
                    sent = (
                        "compte relié au compte Microsoft d'identifiant "
                        f"{account_services.short_external_id(oidc_id)}. Un e-mail d'activation est envoyé à "
                        f"{account.email}\u00a0: la personne s'y connectera avec son compte Microsoft, puis "
                        "configurera sa double authentification."
                    )
                else:
                    sent = f"une invitation est envoyée à {account.email} pour choisir son mot de passe."
                messages.success(
                    request, f"Fiche et compte créés pour {teacher.display_name}\u00a0: {sent} {next_step}"
                )
                tell_school_closures(request, closed)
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


def teacher_account_refusal(actor, profile, all_teachers):
    """Raison de refuser le compte d'un nouveau professeur à `actor`, ou "" : jamais un profil qui a plus de droits que
    le sien, ni « Tous les agendas » pour qui ne les voit pas tous (core.permissions)."""
    if not permissions.can_assign_profile(actor, profile):
        return (
            f"Le profil «\u00a0{profile.name}\u00a0» a plus de droits que le vôtre\u00a0: demandez à un administrateur "
            "d'ajouter ce professeur."
        )
    if all_teachers and not permissions.is_admin(actor) and not actor.all_teachers:
        return (
            "Vous ne voyez pas tous les agendas\u00a0: le compte de ce professeur ne peut pas les voir tous. "
            "Choisissez son agenda seulement, ou demandez à un administrateur."
        )
    return ""


def link_existing_account(request, form):
    """« Ajouter un professeur » avec l'adresse d'un compte existant : la fiche est créée et reliée à ce compte, sans
    nouveau compte ni invitation. Un compte Lecteur devient Professeur (avec les choix « Agendas » et « Coordonnées
    des familles » de la page) ; un gestionnaire limité à certains agendas reçoit celui-ci, pour voir et gérer ses
    propres rendez-vous ; un administrateur garde ses droits. Renvoie le professeur créé, ou None si le compte a été
    relié à un autre professeur entre-temps (erreur ajoutée au formulaire)."""
    data = form.cleaned_data
    with transaction.atomic():
        account = StaffUser.objects.select_for_update().get(pk=form.existing_account.pk)
        if account.teacher_id:
            form.add_error("account_email", f"{EMAIL_TAKEN} Il vient d'être relié à un autre professeur.")
            return None
        if not permissions.can_manage_account(request.user, account):
            # Version 1.4.0 : un gestionnaire ne touche pas aux comptes d'administrateur ou de DPO, ni au sien.
            form.add_error(
                "account_email",
                f"{EMAIL_TAKEN} Vous ne gérez pas ce compte\u00a0: demandez à un administrateur de lui relier ce "
                "professeur.",
            )
            return None
        before = account_snapshot(account)
        teacher = form.save(commit=False)
        if not teacher.notification_email and mail_service.domain_allowed(
            account.email, mail_service.notification_domains()
        ):
            teacher.notification_email = account.email  # ses notifications arrivent dans sa boîte
        teacher.save()
        permissions.add_to_perimeter(request.user, teacher)  # DRO-01 : il garde la main sur sa fiche
        closed = school_closure.apply_to_new_teacher(teacher, actor=Actor.staff(request.user))
        account.teacher = teacher
        fields = ["teacher"]
        if account.role == Role.READER:
            account.apply_profile(Profile.for_teacher(data["account_contacts"]))
            account.all_teachers = data["account_all_teachers"]
            fields += ["profile", "role", "all_teachers", "contacts_scope"]
        account.save(update_fields=fields)
        if account.role == Role.MANAGER and not account.all_teachers:
            account.perimeter.add(teacher)
    log(request, "admin_teacher_created", teacher=teacher.pk, name=teacher.display_name)
    rights = snapshot_changes(before, account_snapshot(account), RIGHTS_FIELDS)
    if rights:
        log_about(request, "admin_rights_changed", account, changes=rights)
    messages.success(
        request,
        f"Fiche créée pour {teacher.display_name} et reliée au compte existant de {account.full_name} "
        f"({account.email}, rôle {account.get_role_display()})\u00a0: aucune invitation n'est envoyée, la personne se "
        "connecte comme d'habitude. Il reste à ajouter ses horaires habituels (bouton «\u00a0Disponibilités\u00a0» en "
        "haut de sa fiche), pour que des créneaux soient proposés aux familles.",
    )
    tell_school_closures(request, closed)
    return teacher


def tell_school_closures(request, closed):
    """Dit à l'agent quelles fermetures de l'établissement s'appliquent aussi au professeur qu'il vient d'ajouter."""
    if not closed:
        return
    named = [describe_period(group.starts_at, group.ends_at) for group in closed[:3]]
    periods = "\u00a0; ".join(text[:1].lower() + text[1:] for text in named)
    if len(closed) > 3:
        periods += f"\u00a0; et {len(closed) - 3}\u00a0autres"
    messages.info(
        request,
        f"Les fermetures de l'établissement à venir s'appliquent aussi à ce professeur\u00a0: {periods}. S'il "
        "travaille pendant l'une d'elles, retirez-la dans ses disponibilités.",
    )


@admin_access("teachers_admin")
@require_http_methods(["GET", "POST"])
def teacher_edit(request, pk):
    teacher = teacher_or_404(request, pk)  # affichage (voir la remarque de user_edit)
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
# Anciennes adresses du lien avec Outlook d'un professeur (retiré)
# ---------------------------------------------------------------------------

OUTLOOK_RETIRED = "Le lien avec Outlook n'existe plus\u00a0: il n'y a rien à régler pour ce professeur."


@admin_access("teachers_admin", write=True)
@require_http_methods(["GET", "HEAD", "POST"])
def teacher_outlook(request, pk):
    """Anciennes adresses « Créer son adresse d'abonnement », « Changer l'adresse » et « Couper le lien avec
    Outlook » de la fiche : retour à la fiche avec un message. Rien n'est écrit, même en POST (formulaire resté ouvert
    pendant la mise à jour) : aucune adresse d'abonnement créée, changée ou supprimée, rien au journal."""
    teacher = teacher_or_404(request, pk)
    messages.info(request, OUTLOOK_RETIRED)
    return redirect("administration:teacher_edit", pk=teacher.pk)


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


@admin_access("teachers_admin", write=True)
@require_POST
def teacher_toggle(request, pk):
    """« Retirer de la réservation » (état « Hors réservation » : les familles ne peuvent plus réserver avec ce
    professeur) ou « Remettre dans la réservation » (état « Réservation ouverte »). Sans confirmation : l'action se
    défait d'un clic, et rien n'est perdu (rendez-vous, horaires).

    Le champ « active » (« 1 » ou « 0 »), envoyé par les boutons, dit l'état voulu : un double clic ou un second
    onglet ne défait pas l'action. Si le professeur est déjà dans cet état, rien n'est enregistré ni inscrit au
    journal de sécurité (qui ne compte ainsi que les vrais changements), et un message le dit. Sans ce champ (ancien
    formulaire), l'état est inversé, comme avant."""
    wanted = request.POST.get("active")
    with transaction.atomic():
        teacher = teacher_or_404(request, pk, Teacher.objects.select_for_update())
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
            text += " Attention\u00a0: les familles ne peuvent plus réserver avec aucun professeur."
        messages.success(request, text)
    return redirect(return_url(request, reverse("administration:teachers")))


@admin_access("teachers_admin", write=True)
@require_POST
def teacher_move(request, pk):
    """« Monter » / « Descendre » de la page « Changer l'ordre » (POST + jeton CSRF)."""
    teacher_or_404(request, pk)
    refused = refuse_if_limited(request)
    if refused:
        return refused
    direction = request.POST.get("direction")
    if direction not in ("up", "down"):
        raise Http404
    move_item(Teacher, pk, direction)
    log(request, "admin_teacher_reordered", teacher=pk, direction=direction)
    # Pas de message, comme pour les instruments (views_lists.list_item_move) : la page « Changer l'ordre » revient à
    # la ligne du professeur (ancre), et Tab mène à son bouton suivant ; un message prendrait le focus en haut de page.
    return redirect(return_url(request, reverse("administration:teacher_order")))


@admin_access("teachers_admin", write=True)
@require_http_methods(["GET", "POST"])
def teacher_delete(request, pk):
    """Suppression définitive : seulement pour un professeur sans rendez-vous, et sans compte associé ou avec un
    compte jamais utilisé (invitation en attente, aucune connexion), supprimé avec lui (audit ux-agents#12)."""
    teacher = teacher_or_404(request, pk)
    edit_url = reverse("administration:teacher_edit", kwargs={"pk": pk})
    usage = teacher_usage(teacher)
    if usage["bookings_total"]:
        # Phrases sans accord : le genre du professeur n'est pas connu.
        messages.error(
            request,
            f"{teacher.display_name} a des rendez-vous (passés, à venir ou annulés)\u00a0: la suppression est "
            "impossible. Choisissez plutôt «\u00a0Retirer de la réservation\u00a0»\u00a0: les familles ne pourront "
            "plus réserver avec ce professeur, et ses rendez-vous et leur historique restent intacts.",
        )
        return redirect(edit_url)
    accounts = usage["unused_accounts"]
    if accounts and not all(permissions.can_manage_account(request.user, account) for account in accounts):
        # Version 1.4.0 : le compte part avec le professeur ; il faut pouvoir le gérer (« Comptes des agents »).
        messages.error(
            request,
            f"Vous ne pouvez pas supprimer {teacher.display_name}\u00a0: son compte serait supprimé avec lui, et vous "
            "ne gérez pas ce compte. Demandez-le à un administrateur.",
        )
        return redirect(edit_url)
    if usage["accounts_total"] and not accounts:
        messages.error(
            request,
            f"Vous ne pouvez pas supprimer {teacher.display_name}\u00a0: "
            f"{ACCOUNT_BLOCKER_TEXTS.get(usage['account_blocker'], ACCOUNT_BLOCKER_TEXTS['used'])}. Pour que les "
            "familles ne puissent plus réserver avec ce professeur, choisissez «\u00a0Retirer de la "
            "réservation\u00a0». Si la personne est partie, désactivez son compte, puis supprimez-le définitivement "
            "depuis sa fiche. Si le compte doit servir à autre chose, changez son rôle ou retirez-lui ce professeur "
            "associé. Vous pourrez ensuite supprimer le professeur.",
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
            # Messages sans accord, comme les refus plus haut : le genre du professeur n'est pas connu.
            messages.error(
                request,
                f"Suppression impossible\u00a0: {name} vient de recevoir un rendez-vous, ou son compte vient d'être "
                "activé. Choisissez plutôt «\u00a0Retirer de la réservation\u00a0».",
            )
            return redirect(edit_url)
        except Teacher.DoesNotExist:
            messages.info(request, f"La fiche {de(name)} était déjà supprimée.")
            return redirect("administration:teachers")
        log(request, "admin_teacher_deleted", teacher=pk, name=name)
        if accounts:
            messages.success(
                request, f"{name} et son compte sont supprimés\u00a0; l'invitation envoyée ne fonctionne plus."
            )
        else:
            messages.success(request, f"La fiche {de(name)} est supprimée.")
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
        "Cette action est irréversible. Si les familles doivent seulement ne plus pouvoir réserver avec ce professeur, "
        "choisissez plutôt «\u00a0Retirer de la réservation\u00a0»."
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
