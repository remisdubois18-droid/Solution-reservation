"""Administration : comptes des agents (liste, création, modification, invitations, liens, double authentification,
verrouillage) et rattachement à l'annuaire de la collectivité.

Mêmes règles que tout l'espace d'administration (administration/views_admin.py) : administrateurs seulement, POST et
CSRF pour toute modification, page de confirmation pour les actions graves, journal de sécurité. La connexion par
l'annuaire (docs/cadrage/05-connexion-annuaire.md, section 9) passe uniquement par accounts.services, qui écrit lui-même
son journal (bascule, nouveau rattachement).
"""


from django.contrib import messages
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts import recent_proof
from accounts import services as account_services
from administration.common import (
    EMAIL_CHANGE_LEAD,
    FULL_ACCESS_LEAD,
    TOO_MANY_MAILS,
    Role,
    Scope,
    Source,
    allow_mail_action,
    confirmation_page,
    grants_full_access,
    log_about,
    page,
    paginate,
    posted_data,
    return_url,
)
from administration.decorators import administrator_required
from administration.forms_admin import (
    IDENTITY_FIELDS,
    RIGHTS_FIELDS,
    AccountFilterForm,
    AccountForm,
    DirectoryLinkForm,
    GuardError,
    account_snapshot,
    check_admin_guard,
    snapshot_changes,
)
from core import timeutils
from core.francais import de
from core.models import (
    SiteSettings,
    StaffUser,
    Teacher,
    deleted_account_label,
)
from core.services import mail as mail_service

# ---------------------------------------------------------------------------
# Comptes des agents
# ---------------------------------------------------------------------------


def is_locked(account, now):
    """Compte verrouillé après des codes de double authentification faux (politique locale, toutes sources)."""
    return bool(account.locked_until and account.locked_until > now)


def is_ldap_suspended(account, now):
    """Accès par l'annuaire suspendu après des mots de passe d'annuaire refusés (section 8.3)."""
    return bool(account.ldap_locked_until and account.ldap_locked_until > now)


def locked_filter(now):
    """Requête « verrouillé » : codes faux, ou accès par l'annuaire suspendu (filtre « Verrouillés »)."""
    return Q(locked_until__gt=now) | Q(ldap_locked_until__gt=now)


def ldap_link_refusal(account):
    """Pourquoi ce compte ne peut pas être relié à l'annuaire (message affichable), ou "" s'il le peut."""
    if not account_services.directory_enabled():
        return account_services.DIRECTORY_DISABLED
    if account.role == Role.ADMIN:
        return account_services.ADMIN_MUST_BE_LOCAL
    return ""


def oidc_link_refusal(account):
    """Pourquoi ce compte ne peut pas être relié à un compte Microsoft (message affichable), ou "" s'il le peut."""
    if not account_services.oidc_enabled():
        return account_services.OIDC_DISABLED
    if account.role == Role.ADMIN:
        return account_services.ADMIN_MUST_BE_LOCAL_OIDC
    return ""


def account_actions(account, acting_user, now):
    """Actions possibles sur un compte. La même règle sert à afficher les boutons ET à refuser côté serveur."""
    is_self = account.pk == acting_user.pk
    return {
        "can_deactivate": account.is_active and not is_self,
        "can_reactivate": not account.is_active,
        # Invitation (compte local) ou e-mail d'activation (compte de l'annuaire). Pour un compte de l'annuaire,
        # seulement si la fonction est activée : sinon le lien mènerait à une page absente.
        "can_invite": (
            account.is_active
            and account.is_invited
            and (account.is_local or account_services.activation_possible(account))
        ),
        # Compte local qui a choisi son mot de passe mais n'a pas (ou plus) de téléphone enregistré : le lien
        # d'activation du téléphone (le mot de passe seul ne suffit pas pour l'enregistrer).
        "can_send_phone_activation": (
            account.is_active and account.is_local and account.has_usable_password() and not account.has_mfa
        ),
        # Un compte qui n'est pas local n'a pas de mot de passe dans l'application.
        "can_password_link": account.is_active and account.is_local and account.has_usable_password(),
        "can_reset_mfa": account.is_active and account.has_mfa and not is_self,
        # Codes faux, ou accès par l'annuaire suspendu. Jamais à cause du seul compteur d'échecs d'annuaire :
        # il reste à N - 1 après un déblocage (section 8.4), et le bouton ne disparaîtrait plus.
        "can_unlock": is_locked(account, now) or is_ldap_suspended(account, now) or account.failed_logins > 0,
        "can_ldap_link": not ldap_link_refusal(account),
        "can_ldap_unlink": account.auth_source == Source.LDAP,
        # Compte Microsoft de la collectivité (OIDC) : administration/views_oidc.py.
        "can_oidc_link": not oidc_link_refusal(account),
        "can_oidc_unlink": account.auth_source == Source.OIDC,
        # Suppression définitive : seulement un compte désactivé, jamais le sien (deletion_refusal).
        "can_delete": not deletion_refusal(account, acting_user),
    }


def deletion_refusal(account, acting_user):
    """Pourquoi ce compte ne peut pas être supprimé (message affichable), ou "" s'il le peut.

    Un compte actif se désactive d'abord : un administrateur actif n'est donc jamais supprimé, et le site garde
    toujours l'administrateur qui agit (accounts.services.delete_account refait ces contrôles sous verrou)."""
    if account.pk == acting_user.pk:
        return account_services.DELETE_OWN_ACCOUNT
    if account.is_active:
        return account_services.DELETE_ACTIVE_ACCOUNT
    return ""


def perimeter_text(account):
    """Ce que le compte peut consulter, en une phrase courte."""
    if account.role == Role.ADMIN:
        return "Tous les agendas, tous les droits"
    if account.role == Role.PROFESSOR:
        own = account.teacher.display_name if account.teacher_id else "aucun agenda associé"
        extra = [t.display_name for t in account.extra_managed.all()]
        if account.all_teachers:
            text = f"Son agenda ({own})\u00a0; les autres en lecture seule"
        else:
            seen = [t.display_name for t in account.perimeter.all()]
            text = f"Son agenda ({own})"
            text += f"\u00a0; consulte aussi\u00a0: {', '.join(seen)}" if seen else " seulement"
        return f"{text}\u00a0; gère aussi\u00a0: {', '.join(extra)}" if extra else text
    if account.all_teachers:
        return "Tous les professeurs"
    names = [t.display_name for t in account.perimeter.all()]
    return ", ".join(names) if names else "Aucun professeur"


@administrator_required
@require_safe
def users(request):
    now = timeutils.now()
    form = AccountFilterForm(request.GET)
    filters = form.cleaned_data if form.is_valid() else {}
    accounts = StaffUser.objects.select_related("teacher").prefetch_related("perimeter", "extra_managed")

    term = filters.get("q", "").strip()
    if term:
        accounts = accounts.filter(Q(full_name__icontains=term) | Q(email__icontains=term))
    if filters.get("role"):
        accounts = accounts.filter(role=filters["role"])
    state = filters.get("state")
    if state == "active":
        accounts = accounts.filter(is_active=True)
    elif state == "inactive":
        accounts = accounts.filter(is_active=False)
    elif state == "invited":
        accounts = accounts.filter(is_active=True, pk__in=StaffUser.objects.invited().values("pk"))
    elif state == "locked":
        accounts = accounts.filter(locked_filter(now), is_active=True)
    elif state == "no_mfa":
        accounts = accounts.filter(is_active=True).filter(Q(totp_secret="") | Q(totp_confirmed_at__isnull=True))

    page_obj, query = paginate(request, accounts.order_by("full_name", "email"))
    rows = [
        {
            "account": account,
            "perimeter": perimeter_text(account),
            "locked": is_locked(account, now) or is_ldap_suspended(account, now),
            "invited": account.is_active and account.is_invited,
        }
        for account in page_obj
    ]
    return page(
        request,
        "administration/admin_users.html",
        "users",
        "Comptes des agents",
        "Créez les comptes, attribuez les rôles et les habilitations. "
        "L'accès aux coordonnées des familles est un droit distinct du droit de voir les agendas.",
        filter_form=form,
        filters_active=bool(term or filters.get("role") or state),
        page_obj=page_obj,
        query=query,
        rows=rows,
    )


def record_account_changes(request, account, before, after):
    """Écrit dans le journal chaque changement « ancien → nouveau ». Renvoie True s'il y en a eu."""
    rights = snapshot_changes(before, after, RIGHTS_FIELDS)
    identity = snapshot_changes(before, after, IDENTITY_FIELDS)
    if rights:
        log_about(request, "admin_rights_changed", account, changes=rights)
    if identity:
        log_about(request, "admin_user_updated", account, changes=identity)
    return bool(rights or identity)


def entry_text(entry):
    """« l'entrée « Nom » de l'annuaire ». Le nom affiché de l'entrée est le contrôle visuel de l'administrateur
    contre un rattachement à la mauvaise entrée (section 9.2) : il est montré, jamais enregistré ni journalisé."""
    if entry.display_name:
        return f"l'entrée «\u00a0{entry.display_name}\u00a0» de l'annuaire"
    return "une entrée de l'annuaire sans nom affiché (vérifiez ce rattachement avec la DSI)"


def account_initial(request):
    """Valeurs pré-remplies du formulaire « Nouveau compte » ouvert depuis la fiche d'un professeur sans compte
    (?role=professor&teacher=<id>&nom=<nom>). Seulement à l'affichage : un envoi ne relit que le formulaire."""
    if request.method != "GET":
        return {}
    initial = {}
    if request.GET.get("role") in Role.values:
        initial["role"] = request.GET["role"]
    if initial.get("role") == Role.PROFESSOR:
        # Audit ux-agents#3 : mêmes droits de départ que « Ajouter un professeur » (TeacherCreateForm) : son agenda
        # seulement, et les coordonnées des familles de ses rendez-vous. Sans cela, « Créer son compte » partait des
        # valeurs du modèle (tous les agendas, aucune coordonnée). L'administrateur peut toujours les changer.
        initial["all_teachers"] = False
        initial["contacts_scope"] = Scope.OWN
    teacher_id = request.GET.get("teacher", "")
    if teacher_id.isdigit() and Teacher.objects.filter(pk=int(teacher_id)).exists():
        initial["teacher"] = int(teacher_id)
    name = " ".join(request.GET.get("nom", "").split())[:150]
    if name:
        initial["full_name"] = name
    return initial


@administrator_required
@require_http_methods(["GET", "POST"])
def user_create(request):
    form = AccountForm(posted_data(request), acting_user=request.user, initial=account_initial(request))
    if request.method == "POST" and form.is_valid():
        if grants_full_access(form.cleaned_data.get("role"), form.cleaned_data.get("contacts_scope")):
            proven, error = recent_proof.verify_posted_code(request, "admin_account")
            if not proven:
                return recent_proof.step_up_page(
                    request,
                    title="Créer un compte",
                    lead=FULL_ACCESS_LEAD,
                    submit_label="Confirmer et créer le compte",
                    cancel_url=reverse("administration:users"),
                    error=error,
                )
        if not allow_mail_action(request):
            form.add_error(None, TOO_MANY_MAILS)
        else:
            entry = form.directory_entry  # compte de l'annuaire : l'entrée trouvée par le formulaire ; sinon None
            oidc_id = form.oidc_external_id  # compte Microsoft : l'identifiant épinglé ; sinon ""
            external = entry is not None or bool(oidc_id)
            try:
                # Le compte et son e-mail (invitation, ou activation pour un compte de l'annuaire) sont enregistrés
                # ensemble : l'un sans l'autre n'existe pas.
                with transaction.atomic():
                    account = form.save()
                    if oidc_id:
                        # Compte Microsoft : identifiant épinglé, mot de passe inutilisable, e-mail d'activation.
                        account_services.switch_auth_source(
                            account, Source.OIDC, external_id=oidc_id, by=request.user, request=request
                        )
                    elif entry is None:
                        account_services.send_invitation(account, request)
                    else:
                        # Source, identifiant de l'entrée, mot de passe inutilisable, e-mail d'activation, journal.
                        account_services.switch_auth_source(
                            account, Source.LDAP, external_id=entry.external_id, by=request.user, request=request
                        )
            except IntegrityError:
                # Un autre administrateur vient d'enregistrer la même adresse ou de relier la même entrée.
                if not form.explain_conflict():
                    raise
            except ValueError as error:
                if not external:
                    raise
                # Refus de switch_auth_source (message affichable), par exemple entrée reliée entre-temps.
                form.add_error(None, str(error))
            else:
                rights = {name: value for name, value in account_snapshot(account).items() if name in RIGHTS_FIELDS}
                if oidc_id:
                    log_about(request, "admin_user_created", account, source=account.auth_source, **rights)
                    messages.success(
                        request,
                        f"Compte créé et relié au compte Microsoft d'identifiant "
                        f"{account_services.short_external_id(oidc_id)}. Un e-mail d'activation a été mis en file "
                        f"d'envoi à {account.email}\u00a0: la personne s'y connectera avec son compte Microsoft, puis "
                        "configurera sa double authentification.",
                    )
                elif entry is None:
                    log_about(request, "admin_user_created", account, **rights)
                    messages.success(
                        request,
                        f"Le compte {de(account.full_name)} est créé. Une invitation a été mise en file d'envoi à "
                        f"{account.email}\u00a0: la personne y choisira son mot de passe.",
                    )
                else:
                    log_about(request, "admin_user_created", account, source=account.auth_source, **rights)
                    messages.success(
                        request,
                        f"Compte créé et relié à {entry_text(entry)}. Un e-mail d'activation a été mis en file "
                        f"d'envoi à {account.email}\u00a0: la personne y saisira le mot de passe de sa session, "
                        "puis configurera sa double authentification.",
                    )
                return redirect("administration:users")
    intro = (
        "La personne recevra un e-mail d'invitation pour choisir son mot de passe puis activer la "
        "double authentification."
    )
    if form.asks_auth_mode:
        # Seuls les modes activés sont cités : rien de l'annuaire, ni de Microsoft, quand la fonction est désactivée.
        # (asks_auth_mode n'est vrai que si l'une des deux est activée : la liste n'est jamais vide.)
        links = []
        if account_services.directory_enabled():
            links.append("un lien d'activation qui lui demandera le mot de passe de sa session (compte de l'annuaire)")
        if account_services.oidc_enabled():
            links.append("un lien d'activation où elle se connectera avec son compte Microsoft de la collectivité")
        intro = (
            "La personne recevra un e-mail\u00a0: une invitation pour choisir son mot de passe (compte local), ou "
            + ", ou ".join(links)
            + ". Elle activera ensuite la double authentification."
        )
    return page(
        request,
        "administration/admin_user_form.html",
        "users",
        "Créer un compte",
        intro,
        form=form,
        account=None,
    )


@administrator_required
@require_http_methods(["GET", "POST"])
def user_edit(request, pk):
    # `account` sert à l'affichage ; le formulaire travaille sur sa propre copie, car Django y recopie les
    # valeurs saisies avant même de les valider (on ne veut pas afficher en titre un nom non enregistré).
    account = get_object_or_404(StaffUser, pk=pk)
    form = AccountForm(posted_data(request), instance=StaffUser.objects.get(pk=pk), acting_user=request.user)
    if request.method == "POST" and form.is_valid():
        new_role = form.cleaned_data.get("role", account.role)
        new_scope = form.cleaned_data.get("contacts_scope", account.contacts_scope)
        gains = (new_role == Role.ADMIN and account.role != Role.ADMIN) or (
            new_scope == Scope.ALL and account.contacts_scope != Scope.ALL
        )
        new_email = form.cleaned_data.get("email", account.email) or ""
        # Une simple différence de majuscules désigne la même boîte : pas de code pour elle.
        email_changes = new_email.strip().lower() != (account.email or "").strip().lower()
        if gains or email_changes:
            proven, error = recent_proof.verify_posted_code(
                request, "admin_account" if gains else "account_email"
            )
            if not proven:
                leads = [FULL_ACCESS_LEAD] if gains else []
                if email_changes:
                    leads.append(EMAIL_CHANGE_LEAD.format(email=new_email))
                return recent_proof.step_up_page(
                    request,
                    title=f"Compte {de(account.full_name)}",
                    lead=" ".join(leads),
                    submit_label="Confirmer et enregistrer",
                    cancel_url=reverse("administration:user_edit", kwargs={"pk": pk}),
                    error=error,
                )
        try:
            with transaction.atomic():
                # Compte supprimé entre l'ouverture de la page et l'envoi : sans ce verrou, l'enregistrement le
                # recréerait (Django insère une ligne quand la mise à jour n'en trouve aucune).
                if not StaffUser.objects.select_for_update().filter(pk=pk).exists():
                    messages.info(request, account_services.ACCOUNT_ALREADY_DELETED)
                    return redirect("administration:users")
                saved = form.save()
                if email_changes:
                    # Les liens déjà envoyés à l'ancienne adresse meurent avec elle (le jeton contient l'adresse) ;
                    # une activation commencée par le mauvais destinataire s'arrête aussi (preuve de la boîte
                    # e-mail antérieure à cette date : accounts.authentication.activation_proof_current).
                    account_services.revoke_links(saved)
        except GuardError as error:
            form.add_error("role", str(error))
        except IntegrityError:
            # Un autre administrateur vient de prendre cette adresse, ou de relier ce compte à l'annuaire.
            if not form.explain_conflict():
                raise
        else:
            if record_account_changes(request, saved, form.before, account_snapshot(saved)):
                text = f"Les modifications du compte {de(saved.full_name)} sont enregistrées."
                actions = account_actions(saved, request.user, timeutils.now())
                if email_changes and (actions["can_invite"] or actions["can_send_phone_activation"]):
                    # Activation pas finie : sans nouvel envoi, la personne n'aurait aucun lien valable.
                    if not actions["can_invite"]:
                        button = "Envoyer le lien d'activation"
                    elif saved.is_local:
                        button = "Renvoyer l'invitation"
                    else:
                        button = "Renvoyer l'e-mail d'activation"
                    text += (
                        " Les liens envoyés à l'ancienne adresse ne fonctionnent plus\u00a0: cliquez sur "
                        f"«\u00a0{button}\u00a0» plus bas pour en envoyer un à la nouvelle adresse."
                    )
                messages.success(request, text)
            else:
                messages.info(request, "Aucune modification à enregistrer.")
            return redirect("administration:user_edit", pk=saved.pk)
    now = timeutils.now()
    return page(
        request,
        "administration/admin_user_form.html",
        "users",
        f"Compte {de(account.full_name)}",
        form=form,
        account=account,
        locked=is_locked(account, now),
        ldap_suspended=is_ldap_suspended(account, now),
        # L'identifiant de l'entrée d'annuaire n'est jamais affiché en entier (8 premiers caractères).
        external_id_short=account_services.short_external_id(account.external_id),
        is_self=account.pk == request.user.pk,
        **account_actions(account, request.user, now),
    )


def check_deactivation(account, acting_user, lock=False):
    """Lève GuardError si ce compte ne peut pas être désactivé (soi-même, dernier administrateur)."""
    check_admin_guard(
        pk=account.pk,
        role=account.role,
        is_active=account.is_active,
        new_role=account.role,
        new_active=False,
        acting_user=acting_user,
        lock=lock,
    )


@administrator_required
@require_http_methods(["GET", "POST"])
def user_deactivate(request, pk):
    account = get_object_or_404(StaffUser, pk=pk)
    edit_url = reverse("administration:user_edit", kwargs={"pk": pk})
    if request.method == "POST":
        try:
            with transaction.atomic():
                # On relit le compte en le verrouillant : son rôle a pu changer depuis l'affichage de la page.
                account = StaffUser.objects.select_for_update().get(pk=pk)
                check_deactivation(account, request.user, lock=True)
                if account.is_active:
                    account.is_active = False
                    account.save(update_fields=["is_active"])
                    # Un cookie volé ne doit pas redevenir valable si le compte est un jour réactivé.
                    account_services.end_sessions(account)
        except GuardError as error:
            messages.error(request, str(error))
            return redirect(edit_url)
        log_about(request, "admin_user_deactivated", account)
        messages.success(
            request, f"Le compte {de(account.full_name)} est désactivé\u00a0: il ne peut plus se connecter."
        )
        return redirect(return_url(request, reverse("administration:users")))
    try:
        check_deactivation(account, request.user)
    except GuardError as error:
        messages.error(request, str(error))
        return redirect(edit_url)
    points = [
        "Vous pourrez le réactiver à tout moment, ou le supprimer définitivement ensuite depuis sa fiche.",
        "Les sessions déjà ouvertes sont refusées aussitôt.",
    ]
    teacher = account.teacher
    if (
        teacher is not None
        and teacher.notification_email
        and account.role == Role.PROFESSOR
        and mail_service.teacher_has_left(teacher, account.pk)
    ):
        # Audit rgpd-donnees#1 : après le départ d'un professeur, les noms des élèves ne partent plus vers son adresse.
        # Seul un compte Professeur compte (mail_service.teacher_has_left) : désactiver un gestionnaire rattaché « par
        # commodité » ne coupe pas les notifications du professeur, et la page n'en dit rien.
        points.append(
            f"{teacher.display_name} ne recevra plus aucun e-mail de notification (rendez-vous pris, déplacés ou "
            "annulés, récapitulatif) tant que son compte Professeur n'est pas réactivé."
        )
    return confirmation_page(
        request,
        f"Désactiver le compte {de(account.full_name)}\u00a0?",
        "La personne ne pourra plus se connecter. Ses rendez-vous et l'historique sont conservés.",
        "Désactiver ce compte",
        edit_url,
        points=points,
        danger=True,
    )


@administrator_required
@require_POST
def user_reactivate(request, pk):
    with transaction.atomic():
        # Relu sous verrou : une suppression en cours (user_delete) se termine d'abord, et la page répond alors 404
        # au lieu d'une erreur.
        account = get_object_or_404(StaffUser.objects.select_for_update(), pk=pk)
        if account.is_active:
            messages.info(request, "Ce compte est déjà actif.")
        else:
            account.is_active = True
            account.save(update_fields=["is_active"])
            log_about(request, "admin_user_reactivated", account)
            messages.success(request, f"Le compte {de(account.full_name)} est réactivé.")
    return redirect(return_url(request, reverse("administration:user_edit", kwargs={"pk": pk})))


def deletion_points(account, counts, removed_address, site):
    """Ce que la suppression enlève et ce qu'elle garde, en phrases (page de confirmation de user_delete)."""
    password = ", son mot de passe" if account.is_local else ""
    removed = [
        f"Le compte {de(account.full_name)}{password}, son rôle ({account.get_role_display()}), ses agendas "
        "accessibles et son accès aux coordonnées des familles.",
    ]
    if account.has_mfa or counts["recovery_codes"]:
        codes = counts["recovery_codes"]
        removed.append(
            "Sa double authentification"
            + (f" et ses {codes} codes de secours." if codes > 1 else " et son code de secours." if codes else ".")
        )
    removed.append("Ses sessions et ses appareils reconnus : aucune connexion ne reste ouverte.")
    if counts["reports"]:
        reports = counts["reports"]
        text = f"Ses {reports}\u00a0rapports enregistrés." if reports > 1 else "Son rapport enregistré."
        # Un rapport partagé n'est proposé aux autres que si son auteur peut encore en faire (core.permissions) : la
        # désactivation l'a déjà retiré de leur liste.
        shared = counts["shared_reports"]
        if shared > 1:
            text += (
                f" Les {shared}\u00a0rapports partagés ne sont déjà plus proposés aux autres agents depuis la "
                "désactivation du compte."
            )
        elif shared:
            text += " Le rapport partagé n'est déjà plus proposé aux autres agents depuis la désactivation du compte."
        removed.append(text)
    links = "Les liens déjà envoyés à cette personne (invitation, mot de passe, activation) : ils ne mèneront à rien."
    if counts["pending_mails"]:
        pending = counts["pending_mails"]
        links += (
            f" {pending} e-mails pas encore partis vers son adresse sont annulés."
            if pending > 1
            else " L'e-mail pas encore parti vers son adresse est annulé."
        )
    removed.append(links)
    teacher = account.teacher
    if removed_address:
        removed.append(
            f"L'adresse de notification {de(teacher.display_name)} ({removed_address}), retirée de sa fiche : il "
            "ne recevait plus d'e-mails depuis la désactivation de ce compte, et aucun ne repartira. S'il reprend ses "
            "rendez-vous, créez-lui un nouveau compte et indiquez de nouveau son adresse sur sa fiche."
        )
    kept = ["Tous les rendez-vous, et leur historique."]
    if teacher is not None:
        kept.append(
            f"Le professeur associé, {teacher.display_name}, qui reste dans la liste des professeurs avec ses "
            "horaires et ses rendez-vous."
        )
    kept.append(
        "Le journal de sécurité, le journal des consultations et l'historique des rendez-vous, où son nom reste "
        f"affiché («\u00a0{deleted_account_label(account.full_name or account.email)}\u00a0») pour savoir qui a fait "
        f"quoi. Le journal de sécurité est effacé au bout de {site.log_retention_months}\u00a0mois et celui des "
        f"consultations au bout de {site.access_log_retention_months}\u00a0mois, comme d'habitude."
    )
    return removed, kept


def reuse_text(account):
    """Ce qui permet de redonner un accès à la personne plus tard (page de confirmation de user_delete)."""
    if account.auth_source == Source.OIDC:
        also = " et son compte Microsoft pourront"
    elif account.auth_source == Source.LDAP:
        also = " et son entrée de l'annuaire pourront"
    else:
        also = " pourra"
    return f"Si la personne revient, créez-lui un nouveau compte\u00a0: son adresse e-mail{also} resservir."


@administrator_required
@require_http_methods(["GET", "POST"])
def user_delete(request, pk):
    """Suppression définitive d'un compte désactivé (accounts.services.delete_account).

    GET : ce qui part et ce qui reste, sans rien modifier. POST : suppression, avec une double authentification de
    moins de 5 minutes (code de l'application demandé sur la page sinon, comme pour la réinitialisation de la double
    authentification). Compte actif ou son propre compte : la page l'explique, sans formulaire."""
    account = get_object_or_404(StaffUser.objects.select_related("teacher"), pk=pk)
    edit_url = reverse("administration:user_edit", kwargs={"pk": pk})
    title = f"Supprimer définitivement le compte {de(account.full_name)} ?"
    refusal = deletion_refusal(account, request.user)
    if refusal:
        if request.method == "POST":
            messages.error(request, refusal)
            return redirect(edit_url)
        return page(
            request, "administration/admin_user_delete.html", "users", title, refusal=refusal, edit_url=edit_url
        )
    proven, code_error = (
        recent_proof.verify_posted_code(request, "delete_account")
        if request.method == "POST"
        else (recent_proof.is_recent(request), "")
    )
    if request.method == "POST" and proven:
        name, email, teacher = account.full_name, account.email, account.teacher
        try:
            removed_address = account_services.delete_account(account, by=request.user, request=request)
        except ValueError as error:
            messages.error(request, str(error))
            exists = StaffUser.objects.filter(pk=pk).exists()
            return redirect(edit_url if exists else reverse("administration:users"))
        text = (
            f"Le compte {de(name)} est supprimé. Son nom reste affiché dans l'historique et les journaux. "
            f"L'adresse {email} peut servir à créer un nouveau compte."
        )
        if removed_address:
            text += f" L'adresse de notification {de(teacher.display_name)} est retirée de sa fiche."
        messages.success(request, text)
        return redirect("administration:users")
    removed_address = account_services.notification_address_to_remove(account, account.teacher)
    removed, kept = deletion_points(
        account, account_services.deletion_counts(account), removed_address, SiteSettings.load()
    )
    return page(
        request,
        "administration/admin_user_delete.html",
        "users",
        title,
        lead=(
            f"Le compte {de(account.full_name)} ({account.email}) est désactivé. Le supprimer l'efface pour de bon : "
            "relisez ce qui part et ce qui reste avant de confirmer."
        ),
        removed=removed,
        kept=kept,
        reuse=reuse_text(account),
        edit_url=edit_url,
        # Double authentification de plus de 5 minutes : le code de l'application est demandé sur cette page.
        code_needed=not proven,
        code_error=code_error,
        code_field=recent_proof.CODE_FIELD,
        can_enter_code=recent_proof.can_enter_code(request.user),
    )


@administrator_required
@require_POST
def user_invite(request, pk):
    """Renvoie l'invitation à un compte qui n'a pas encore choisi son mot de passe, ou l'e-mail d'activation à un
    compte de l'annuaire qui n'a pas encore activé sa double authentification."""
    account = get_object_or_404(StaffUser, pk=pk)
    back = reverse("administration:user_edit", kwargs={"pk": pk})
    if not account_actions(account, request.user, timeutils.now())["can_invite"]:
        if account.is_local:
            messages.error(request, "Ce compte a déjà choisi son mot de passe, ou il est désactivé.")
        elif not account_services.activation_possible(account):
            disabled = account.auth_source == Source.OIDC
            messages.error(request, account_services.OIDC_DISABLED if disabled else account_services.DIRECTORY_DISABLED)
        else:
            messages.error(request, "Ce compte a déjà activé sa double authentification, ou il est désactivé.")
    elif not (proof := recent_proof.verify_posted_code(request, "invitation"))[0]:
        # Double authentification de plus de 5 minutes : code demandé, comme pour le lien de mot de passe.
        # L'invitation d'un compte local permet de choisir le mot de passe puis d'enregistrer un téléphone.
        local = account.is_local
        return recent_proof.step_up_page(
            request,
            title=f"Compte {de(account.full_name)}",
            lead=(
                f"Vous renvoyez l'invitation à {account.email}. La personne y choisira son mot de passe."
                if local
                else f"Vous renvoyez l'e-mail d'activation à {account.email}."
            ),
            submit_label="Confirmer et renvoyer l'invitation" if local else "Confirmer et renvoyer l'e-mail",
            cancel_url=back,
            error=proof[1],
        )
    elif not allow_mail_action(request):
        messages.error(request, TOO_MANY_MAILS)
    else:
        account_services.send_invitation(account, request)
        log_about(request, "admin_invitation_resent", account)
        if account.is_local:
            messages.success(request, f"Une nouvelle invitation est mise en file d'envoi à {account.email}.")
        else:
            messages.success(request, f"Un nouvel e-mail d'activation est mis en file d'envoi à {account.email}.")
    return redirect(return_url(request, back))


@administrator_required
@require_POST
def user_phone_activation(request, pk):
    """Envoie à un compte local sans téléphone enregistré le lien qui permet d'en enregistrer un (mot de passe exigé
    sur la page du lien). Remplace le lien envoyé avant."""
    account = get_object_or_404(StaffUser, pk=pk)
    back = reverse("administration:user_edit", kwargs={"pk": pk})
    if not account_actions(account, request.user, timeutils.now())["can_send_phone_activation"]:
        messages.error(
            request,
            "Ce compte a déjà un téléphone enregistré, n'a pas encore choisi son mot de passe (renvoyez-lui plutôt "
            "l'invitation), ou il est désactivé.",
        )
    elif not (proof := recent_proof.verify_posted_code(request, "phone_activation"))[0]:
        # Double authentification de plus de 5 minutes : code demandé. La page du lien permet aussi de choisir un
        # nouveau mot de passe (« Mot de passe oublié ? ») : ce lien vaut un lien de mot de passe.
        return recent_proof.step_up_page(
            request,
            title=f"Compte {de(account.full_name)}",
            lead=f"Vous envoyez à {account.email} le lien qui permet d'enregistrer un téléphone pour ce compte.",
            submit_label="Confirmer et envoyer le lien",
            cancel_url=back,
            error=proof[1],
        )
    elif not allow_mail_action(request):
        messages.error(request, TOO_MANY_MAILS)
    else:
        account_services.send_mfa_activation(account, request, origin="administrateur")
        log_about(request, "admin_phone_activation_sent", account)
        messages.success(
            request,
            f"Un lien d'activation du téléphone est mis en file d'envoi à {account.email}\u00a0: la personne y "
            "saisira son mot de passe, puis scannera le code QR. L'ancien lien ne fonctionne plus.",
        )
    return redirect(return_url(request, back))


@administrator_required
@require_POST
def user_links_cancel(request, pk):
    """Annule l'invitation ou le lien d'activation envoyé à un compte (e-mail perdu, transféré, envoyé à une mauvaise
    adresse) : les liens déjà envoyés cessent de fonctionner. On peut en renvoyer un à tout moment."""
    account = get_object_or_404(StaffUser, pk=pk)
    back = reverse("administration:user_edit", kwargs={"pk": pk})
    actions = account_actions(account, request.user, timeutils.now())
    if not (actions["can_invite"] or actions["can_send_phone_activation"]):
        messages.info(request, "Aucune invitation ni aucun lien d'activation n'est en attente pour ce compte.")
    else:
        account_services.revoke_links(account)
        log_about(request, "admin_links_cancelled", account)
        messages.success(
            request,
            "Les liens déjà envoyés à cette personne ne fonctionnent plus. Vous pourrez lui en renvoyer un nouveau à "
            "tout moment depuis cette page.",
        )
    return redirect(return_url(request, back))


@administrator_required
@require_POST
def user_password_link(request, pk):
    """Envoie à l'agent un lien pour choisir un nouveau mot de passe (l'administrateur ne le voit jamais)."""
    account = get_object_or_404(StaffUser, pk=pk)
    back = reverse("administration:user_edit", kwargs={"pk": pk})
    if not account.is_local:
        messages.error(request, account_services.NO_LOCAL_PASSWORD)
    elif not account_actions(account, request.user, timeutils.now())["can_password_link"]:
        messages.error(
            request,
            "Ce compte n'a pas encore de mot de passe (envoyez-lui plutôt l'invitation), ou il est désactivé.",
        )
    elif not (proof := recent_proof.verify_posted_code(request, "password_link"))[0]:
        # Double authentification de plus de 5 minutes : code demandé (un lien de mot de passe envoyé à une adresse
        # changée juste avant donnerait le compte).
        return recent_proof.step_up_page(
            request,
            title=f"Compte {de(account.full_name)}",
            lead=f"Vous envoyez à {account.email} un lien pour choisir un nouveau mot de passe.",
            submit_label="Confirmer et envoyer le lien",
            cancel_url=back,
            error=proof[1],
        )
    elif not allow_mail_action(request):
        messages.error(request, TOO_MANY_MAILS)
    else:
        account_services.send_password_reset(account, request)
        log_about(request, "admin_password_link_sent", account)
        messages.success(
            request,
            f"Un lien de réinitialisation du mot de passe est mis en file d'envoi à {account.email}.",
        )
    return redirect(return_url(request, back))


@administrator_required
@require_http_methods(["GET", "POST"])
def user_reset_mfa(request, pk):
    account = get_object_or_404(StaffUser, pk=pk)
    edit_url = reverse("administration:user_edit", kwargs={"pk": pk})
    if not account_actions(account, request.user, timeutils.now())["can_reset_mfa"]:
        messages.error(
            request,
            "La double authentification de ce compte ne peut pas être réinitialisée\u00a0: "
            "elle n'est pas configurée, "
            "le compte est désactivé, ou il s'agit de votre propre compte.",
        )
        return redirect(edit_url)
    proven, code_error = recent_proof.verify_posted_code(request, "reset_mfa") if request.method == "POST" else (
        recent_proof.is_recent(request),
        "",
    )
    if request.method == "POST" and proven:
        sent = account_services.reset_mfa(account, by=request.user, request=request)
        if sent and account.auth_source == Source.OIDC:
            messages.success(
                request,
                f"La double authentification {de(account.full_name)} est réinitialisée. Un e-mail d'activation a "
                f"été mis en file d'envoi à {account.email}\u00a0: la personne s'y connectera avec son compte "
                "Microsoft, puis enregistrera son nouveau téléphone.",
            )
        elif sent and not account.is_local:
            # Compte de l'annuaire : l'e-mail d'activation est parti aussitôt (section 10.2).
            messages.success(
                request,
                f"La double authentification {de(account.full_name)} est réinitialisée. Un e-mail d'activation a "
                f"été mis en file d'envoi à {account.email}\u00a0: la personne y saisira le mot de passe de sa "
                "session, puis enregistrera son nouveau téléphone.",
            )
        elif sent:
            # Compte local : lien d'activation par e-mail (le mot de passe seul ne suffit pas pour enregistrer un
            # téléphone).
            messages.success(
                request,
                f"La double authentification {de(account.full_name)} est réinitialisée. Un e-mail d'activation a "
                f"été mis en file d'envoi à {account.email}\u00a0: la personne y ouvrira le lien, saisira son mot "
                "de passe, puis enregistrera son nouveau téléphone.",
            )
        else:
            messages.success(
                request,
                f"La double authentification {de(account.full_name)} est réinitialisée. "
                "Elle devra la configurer de nouveau à sa prochaine connexion.",
            )
        return redirect(edit_url)
    first_point = (
        "À sa prochaine connexion, la personne devra configurer de nouveau son application d'authentification."
    )
    if account.is_local:
        first_point = (
            "Un e-mail d'activation lui est envoyé aussitôt\u00a0: elle y ouvrira le lien, saisira son mot de passe, "
            "puis enregistrera son nouveau téléphone. Son mot de passe seul ne suffit pas\u00a0: quelqu'un qui le "
            "connaîtrait ne peut pas enregistrer son propre téléphone à sa place."
        )
    if account.auth_source == Source.OIDC and account_services.oidc_enabled():
        first_point = (
            "Un e-mail d'activation lui est envoyé aussitôt\u00a0: elle s'y connectera avec son compte Microsoft, "
            "puis enregistrera son nouveau téléphone."
        )
    elif account.auth_source == Source.LDAP and account_services.directory_enabled():
        first_point = (
            "Un e-mail d'activation lui est envoyé aussitôt\u00a0: elle y saisira le mot de passe de sa session, "
            "puis enregistrera son nouveau téléphone."
        )
    return confirmation_page(
        request,
        f"Réinitialiser la double authentification {de(account.full_name)}\u00a0?",
        "À utiliser quand la personne a perdu ou changé de téléphone et ne peut plus se connecter.",
        "Réinitialiser la double authentification",
        edit_url,
        points=[
            first_point,
            "Vérifiez son identité avant de confirmer (par exemple en l'appelant).",
            "L'opération est inscrite au journal de sécurité.",
        ],
        danger=True,
        # Double authentification de plus de 5 minutes : le code de l'application est demandé sur cette page.
        code_error=None if proven else code_error,
    )


@administrator_required
@require_POST
def user_unlock(request, pk):
    account = get_object_or_404(StaffUser, pk=pk)
    if account_actions(account, request.user, timeutils.now())["can_unlock"]:
        account_services.unlock(account, by=request.user, request=request)
        text = f"Le compte {de(account.full_name)} est débloqué."
        if account.auth_source == Source.LDAP:
            # Le compteur d'échecs de l'annuaire, lui, n'est pas remis à zéro (section 8.4).
            text += (
                " Si l'accès par l'annuaire était suspendu, un seul nouvel essai de mot de passe lui est rendu\u00a0: "
                "en cas d'erreur, la suspension reviendra."
            )
        messages.success(request, text)
    else:
        messages.info(request, "Ce compte n'est pas verrouillé.")
    return redirect(return_url(request, reverse("administration:user_edit", kwargs={"pk": pk})))


# ---------------------------------------------------------------------------
# Connexion par l'annuaire de la collectivité : relier un compte, ou le repasser en local (section 9)
# ---------------------------------------------------------------------------


@administrator_required
@require_http_methods(["GET", "POST"])
def user_ldap_link(request, pk):
    """Passer un compte local à l'annuaire, ou relier de nouveau un compte de l'annuaire (section 9.3).

    La page demande l'adresse de l'entrée ; l'enregistrement la cherche dans l'annuaire, puis la bascule est faite
    par accounts.services.switch_auth_source (qui ferme les sessions, écrit le journal et envoie l'e-mail).
    """
    account = get_object_or_404(StaffUser, pk=pk)
    edit_url = reverse("administration:user_edit", kwargs={"pk": pk})
    relink = account.auth_source == Source.LDAP
    title = f"Relier {'de nouveau ' if relink else ''}le compte {de(account.full_name)} à l'annuaire"
    refusal = ldap_link_refusal(account)
    if refusal:
        if request.method == "POST":
            messages.error(request, refusal)
            return redirect(edit_url)
        # Page d'explication plutôt qu'une redirection : l'adresse a pu être ouverte directement.
        return page(
            request, "administration/admin_user_ldap_link.html", "users", title, refusal=refusal, edit_url=edit_url
        )
    form = DirectoryLinkForm(posted_data(request), account=account)
    if request.method == "POST" and form.is_valid():
        if not allow_mail_action(request):
            form.add_error(None, TOO_MANY_MAILS)
        else:
            try:
                sent = account_services.switch_auth_source(
                    account,
                    Source.LDAP,
                    external_id=form.entry.external_id,
                    reset_mfa=form.cleaned_data["reset_mfa"],
                    by=request.user,
                    request=request,
                )
            except ValueError as error:
                form.add_error(None, str(error))  # message affichable (rôle relu en base, entrée reliée entre-temps…)
            except IntegrityError:
                # Deux administrateurs ont relié la même entrée au même instant : la base a refusé le second.
                form.add_error("address", account_services.ENTRY_ALREADY_LINKED)
            else:
                text = f"Le compte {de(account.full_name)} est relié à {entry_text(form.entry)}."
                if sent and account.has_mfa:
                    text += (
                        f" Un e-mail a été mis en file d'envoi à {account.email}\u00a0: il lui indique la page "
                        "«\u00a0Connexion avec l'annuaire\u00a0»."
                    )
                elif sent:
                    text += f" Un e-mail d'activation a été mis en file d'envoi à {account.email}."
                elif not account.is_active:
                    text += " Le compte est désactivé\u00a0: aucun e-mail n'a été envoyé."
                else:
                    text += " Sa double authentification est conservée\u00a0: aucun e-mail n'a été envoyé."
                messages.success(request, text)
                return redirect(edit_url)
    points = [
        "Les sessions ouvertes sont fermées et les compteurs d'échecs de connexion remis à zéro.",
        "Après l'enregistrement, le nom de l'entrée trouvée s'affiche\u00a0: s'il ne correspond pas à la personne, "
        "reliez de nouveau le compte.",
    ]
    if relink:
        # Re-liaison à la même entrée : services.switch_auth_source applique la règle du déblocage (section 8.4).
        # Le compteur de l'annuaire n'est pas remis à zéro : un seul essai rendu SI l'accès était suspendu (sinon
        # l'agent garde au plus ses essais restants), comme le dit le message de « Débloquer le compte ».
        points[0] = (
            "Les sessions ouvertes sont fermées et les compteurs d'échecs de connexion remis à zéro. Si l'entrée "
            "trouvée est celle déjà reliée, le compteur de l'annuaire n'est pas remis à zéro\u00a0: si l'accès par "
            "l'annuaire était suspendu, un seul nouvel essai de mot de passe est rendu, comme par «\u00a0Débloquer "
            "le compte\u00a0»."
        )
        points[:0] = [
            "Le compte est relié à l'entrée trouvée\u00a0: l'ancienne entrée ne permet plus de se connecter.",
            "Si la case est cochée, la double authentification est réinitialisée et un e-mail d'activation est "
            "envoyé\u00a0: la personne enregistrera de nouveau son téléphone.",
        ]
    else:
        points[:0] = [
            "Le mot de passe propre à cette application est désactivé\u00a0: les liens d'invitation ou de "
            "réinitialisation déjà envoyés ne fonctionnent plus."
            if account.is_local
            else "Le compte n'est plus relié à son compte Microsoft\u00a0: l'identifiant Microsoft est remplacé par "
            "celui de l'entrée de l'annuaire.",
            "La personne se connectera sur la page «\u00a0Connexion avec l'annuaire\u00a0», avec le mot de passe de "
            "sa session et le code de son application d'authentification.",
            "Si sa double authentification est déjà activée (et que la case n'est pas cochée), elle la garde. "
            "Sinon, un e-mail d'activation lui est envoyé.",
        ]
    return page(
        request,
        "administration/admin_user_ldap_link.html",
        "users",
        title,
        "Le mot de passe de l'agent sera vérifié par l'annuaire de la collectivité\u00a0; l'application ne le "
        "conserve jamais.",
        form=form,
        account=account,
        relink=relink,
        points=points,
        edit_url=edit_url,
    )


@administrator_required
@require_http_methods(["GET", "POST"])
def user_ldap_unlink(request, pk):
    """Repasser un compte de l'annuaire en compte local, avec une invitation (section 9.4).

    Possible même quand la connexion par l'annuaire est désactivée : c'est la sortie de secours (section 12.1).
    """
    account = get_object_or_404(StaffUser, pk=pk)
    edit_url = reverse("administration:user_edit", kwargs={"pk": pk})
    title = f"Repasser le compte {de(account.full_name)} en compte local\u00a0?"
    if account.auth_source != Source.LDAP:
        # Compte local, ou compte Microsoft (il a sa propre page : administration/views_oidc.py). Même règle que le
        # bouton de la fiche (can_ldap_unlink).
        refusal = account_services.ALREADY_LOCAL if account.is_local else "Ce compte n'est pas relié à l'annuaire."
        if request.method == "POST":
            messages.info(request, refusal)
            return redirect(edit_url)
        return page(
            request,
            "administration/admin_user_ldap_unlink.html",
            "users",
            title,
            refusal=refusal,
            edit_url=edit_url,
        )
    if request.method == "POST":
        if not allow_mail_action(request):
            messages.error(request, TOO_MANY_MAILS)
            return redirect(edit_url)
        try:
            sent = account_services.switch_auth_source(account, Source.LOCAL, by=request.user, request=request)
        except ValueError as error:
            messages.error(request, str(error))  # déjà repassé en local entre-temps
            return redirect(edit_url)
        text = (
            f"Le compte {de(account.full_name)} n'est plus relié à l'annuaire\u00a0: c'est de nouveau un compte local."
        )
        if sent:
            text += (
                f" Une invitation a été mise en file d'envoi à {account.email}\u00a0: la personne y choisira son "
                "mot de passe."
            )
        else:
            text += " Le compte est désactivé\u00a0: aucune invitation n'a été envoyée."
        messages.success(request, text)
        return redirect(edit_url)
    if account.is_active:
        invitation = (
            f"Une invitation est envoyée à {account.email}\u00a0: la personne y choisira son mot de passe. "
            "D'ici là, elle ne peut plus se connecter."
        )
    else:
        invitation = (
            "Le compte est désactivé\u00a0: aucune invitation n'est envoyée. Vous pourrez la renvoyer après "
            "l'avoir réactivé."
        )
    return page(
        request,
        "administration/admin_user_ldap_unlink.html",
        "users",
        title,
        lead=(
            "La personne se connectera de nouveau avec un mot de passe propre à cette application, et non plus avec "
            "le mot de passe de sa session. C'est la solution quand ce mot de passe a expiré, ou quand elle n'ouvre "
            "jamais de session sur un poste de la collectivité."
        ),
        points=[
            "Le compte n'est plus relié à l'annuaire\u00a0: l'identifiant de son entrée est effacé.",
            invitation,
            "Sa double authentification est conservée.",
            "Les sessions ouvertes sont fermées et les compteurs d'échecs de connexion remis à zéro.",
        ],
        edit_url=edit_url,
    )
