"""Vues de la partie « administration » : comptes, professeurs, listes, paramètres, e-mails, journal.

Règles communes à toutes les vues de ce fichier :
- elles sont réservées aux administrateurs (décorateur `administrator_required`) ;
- une action qui modifie des données n'accepte QUE la méthode POST (jamais GET) et est protégée
  par le jeton CSRF de Django ; les actions graves passent d'abord par une page de confirmation ;
- après une action, on redirige vers une page (modèle « POST puis redirection ») ;
- tout changement important est écrit dans le journal de sécurité (`core.security.log_event`) ;
- la connexion par l'annuaire de la collectivité (docs/cadrage/05-connexion-annuaire.md, section 9) passe
  uniquement par accounts.services, qui écrit lui-même son journal (bascule, nouveau rattachement).
"""

import datetime as dt
import re
from collections import Counter
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, ProtectedError, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts import recent_proof
from accounts import services as account_services
from administration.decorators import administrator_required
from administration.forms_admin import (
    EMAIL_TAKEN,
    IDENTITY_FIELDS,
    RIGHTS_FIELDS,
    AccountFilterForm,
    AccountForm,
    DirectoryLinkForm,
    GuardError,
    ListItemForm,
    MailFilterForm,
    SecurityFilterForm,
    SiteSettingsForm,
    TeacherCreateForm,
    TeacherForm,
    account_snapshot,
    check_admin_guard,
    security_kinds,
    settings_snapshot,
    snapshot_changes,
    teacher_snapshot,
)
from administration.views_availability import has_schedule, schedule_annotations
from core import access_log, security, timeutils
from core.francais import de
from core.models import (
    Booking,
    Instrument,
    OutboundEmail,
    SchoolClass,
    SecurityEvent,
    SiteSettings,
    StaffUser,
    Teacher,
)
from core.services import mail as mail_service
from notifications import services as notification_services

Role = StaffUser.Role
Scope = StaffUser.ContactsScope
Source = StaffUser.AuthSource

NBSP = " "
PAGE_SIZE = 50
SECURITY_LOG_SIZE = 200

# Limitation de débit : au plus 30 demandes d'envoi d'e-mail par heure et par administrateur
# (invitations, liens de mot de passe, renvois). Évite d'inonder une boîte par erreur ou par malveillance.
MAIL_ACTIONS_PER_HOUR = 30

DEFAULT_COLOR = "#76546e"

TOO_MANY_MAILS = "Trop d'envois d'e-mails en peu de temps. Patientez quelques minutes avant de réessayer."


# ---------------------------------------------------------------------------
# Outils communs
# ---------------------------------------------------------------------------


def page(request, template, section, title, intro="", status=200, **context):
    """Affiche une page d'administration (rubrique `section` surlignée dans le menu)."""
    context.update(nav_section="admin", admin_section=section, page_title=title, page_intro=intro)
    return render(request, template, context, status=status)


def posted_data(request):
    """Données du formulaire si la page vient d'être envoyée (POST), sinon None."""
    return request.POST if request.method == "POST" else None


def log(request, kind, **detail):
    """Événement du journal de sécurité dont l'auteur est l'administrateur connecté."""
    security.log_event(kind, request, user=request.user, **detail)


def log_about(request, kind, target, **detail):
    """Événement concernant le compte `target` ; l'administrateur qui agit est noté dans « by »."""
    security.log_event(kind, request, user=target, by=request.user.pk, **detail)


def return_url(request, fallback, source=None):
    """Page où revenir après une action : le champ « next » du formulaire, s'il est sûr, sinon `fallback`.

    On n'accepte qu'une adresse de CE site et de l'administration, pour qu'un lien piégé ne puisse pas
    envoyer l'administrateur ailleurs (redirection ouverte). `source` : autre endroit où lire l'adresse (par
    exemple le paramètre « suite » d'une page de confirmation ouverte depuis une liste).
    """
    target = request.POST.get("next", "") if source is None else source
    allowed = url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    if target and allowed and target.startswith(reverse("administration:home")):
        return target
    return fallback


def allow_mail_action(request):
    """Vrai tant que l'administrateur n'a pas dépassé sa limite d'envois d'e-mails."""
    return security.allow(f"admin-mail:{request.user.pk}", MAIL_ACTIONS_PER_HOUR, 3600)


def paginate(request, queryset):
    """Page demandée d'une liste, et la chaîne des filtres à reprendre dans les liens de pagination."""
    page_obj = Paginator(queryset, PAGE_SIZE).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    return page_obj, params.urlencode()


def confirmation_page(
    request,
    title,
    lead,
    submit_label,
    cancel_url,
    points=(),
    danger=False,
    code_error=None,
    cancel_label="Annuler",
    next_url="",
):
    """Page « Êtes-vous sûr ? » : un formulaire POST (avec jeton CSRF) et un lien pour renoncer.

    `code_error` (chaîne, éventuellement vide) : l'opération demande une double authentification récente
    (accounts/recent_proof.py) ; la page ajoute le champ du code, avec ce message d'erreur s'il y en a un.
    `cancel_label` : texte du lien pour renoncer (« Annuler » prête à confusion quand l'action est elle-même une
    annulation). `next_url` : page où revenir après l'action, transmise dans le formulaire (champ « next »)."""
    return page(
        request,
        "administration/admin_confirm.html",
        "",
        title,
        lead=lead,
        points=points,
        submit_label=submit_label,
        cancel_url=cancel_url,
        cancel_label=cancel_label,
        next_url=next_url,
        danger=danger,
        code_needed=code_error is not None,
        code_error=code_error or "",
        code_field=recent_proof.CODE_FIELD,
        can_enter_code=recent_proof.can_enter_code(request.user),
    )


def grants_full_access(role, contacts_scope):
    """Rôle Administrateur ou accès à toutes les coordonnées : ces droits demandent un code récent (constat d'audit :
    une session restée ouverte suffisait pour se créer un compte administrateur durable)."""
    return role == Role.ADMIN or contacts_scope == Scope.ALL


FULL_ACCESS_LEAD = (
    "Vous donnez le rôle Administrateur ou l'accès à toutes les coordonnées des familles. Ces droits permettent de "
    "voir et d'exporter les données de tous les élèves."
)
# Changement d'adresse : les liens personnels (invitation, mot de passe, activation du téléphone, « mot de passe
# oublié ») partiront ensuite à la nouvelle adresse. Sans code récent, une session d'administrateur restée ouverte
# permettrait de détourner un compte (adresse changée, puis lien envoyé).
EMAIL_CHANGE_LEAD = (
    "Vous changez l'adresse e-mail de ce compte. Les liens personnels de la personne (invitation, choix du mot de "
    "passe, activation du téléphone) partiront désormais à {email}."
)


def safe_color(value):
    """Couleur « #rrggbb » sûre à poser dans un attribut style (sinon la couleur par défaut)."""
    return value if re.fullmatch(r"#[0-9a-fA-F]{6}", value or "") else DEFAULT_COLOR


def move_item(model, pk, direction):
    """Échange un élément avec son voisin (« up » ou « down »), puis renumérote 1, 2, 3…

    Renuméroter évite les égalités de position (plusieurs éléments à 0 au départ), qui rendraient
    l'ordre imprévisible. Fonctionne pour les professeurs, les instruments et les classes.
    """
    with transaction.atomic():
        items = list(model.objects.select_for_update())
        ids = [item.pk for item in items]
        if pk not in ids:
            raise Http404
        index = ids.index(pk)
        other = index - 1 if direction == "up" else index + 1
        if 0 <= other < len(items):
            items[index], items[other] = items[other], items[index]
        for position, item in enumerate(items, start=1):
            if item.position != position:
                item.position = position
                item.save(update_fields=["position"])


# ---------------------------------------------------------------------------
# Tableau de bord
# ---------------------------------------------------------------------------


@administrator_required
@require_safe
def home(request):
    now = timeutils.now()
    active_accounts = StaffUser.objects.filter(is_active=True)
    mails = OutboundEmail.objects
    context = {
        "accounts_active": active_accounts.count(),
        # Invitation (compte local) ou activation (compte de l'annuaire) en attente : la règle du modèle.
        "accounts_invited": StaffUser.objects.invited().filter(is_active=True).count(),
        "accounts_locked": active_accounts.filter(locked_filter(now)).count(),
        "teachers_active": Teacher.objects.filter(active=True).count(),
        "teachers_total": Teacher.objects.count(),
        # Audit ux-agents#13 : professeurs proposés aux familles sans aucun horaire (aucun créneau à réserver).
        "teachers_without_schedule": Teacher.objects.filter(active=True)
        .annotate(**schedule_annotations(now))
        .filter(has_weekly=False, has_opening=False)
        .count(),
        "mail_pending": mails.filter(status=OutboundEmail.Status.PENDING).count(),
        "mail_late": mails.filter(
            status=OutboundEmail.Status.PENDING, next_attempt_at__lt=now - dt.timedelta(minutes=15)
        ).count(),
        "mail_failed": mails.filter(status=OutboundEmail.Status.FAILED).count(),
    }
    return page(
        request,
        "administration/admin_home.html",
        "home",
        "Administration",
        "Comptes des agents, professeurs, listes de saisie, paramètres du site et suivi technique.",
        **context,
    )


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
    }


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
                saved = form.save()
        except GuardError as error:
            form.add_error("role", str(error))
        except IntegrityError:
            # Un autre administrateur vient de prendre cette adresse, ou de relier ce compte à l'annuaire.
            if not form.explain_conflict():
                raise
        else:
            if record_account_changes(request, saved, form.before, account_snapshot(saved)):
                messages.success(request, f"Les modifications du compte {de(saved.full_name)} sont enregistrées.")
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
    points = ["Vous pourrez le réactiver à tout moment.", "Les sessions déjà ouvertes sont refusées aussitôt."]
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
    account = get_object_or_404(StaffUser, pk=pk)
    if account.is_active:
        messages.info(request, "Ce compte est déjà actif.")
    else:
        account.is_active = True
        account.save(update_fields=["is_active"])
        log_about(request, "admin_user_reactivated", account)
        messages.success(request, f"Le compte {de(account.full_name)} est réactivé.")
    return redirect(return_url(request, reverse("administration:user_edit", kwargs={"pk": pk})))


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
        account_services.send_mfa_activation(account, request)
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
            "is_first": index == 0,
            "is_last": index == len(teachers_list) - 1,
        }
        for index, teacher in enumerate(teachers_list)
    ]
    return page(
        request,
        "administration/admin_teachers.html",
        "teachers",
        "Professeurs",
        "Pour proposer un nouveau professeur, ajoutez-le ici avec son adresse e-mail (son compte de l'espace agents "
        "est créé en même temps), définissez ses disponibilités, puis proposez-le aux familles.",
        rows=rows,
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
                    "Il reste à définir ses disponibilités avec le bouton «\u00a0Gérer ses disponibilités\u00a0», "
                    "pour que des créneaux soient proposés aux familles."
                    if teacher.active
                    else "Il reste à définir ses disponibilités avec le bouton «\u00a0Gérer ses disponibilités\u00a0», "
                    "puis à le proposer aux familles (bouton en haut de la page de ses disponibilités)."
                )
                messages.success(
                    request,
                    f"{teacher.display_name} est ajouté, avec son compte\u00a0: une invitation est envoyée à "
                    f"{account.email} pour choisir son mot de passe. {next_step}",
                )
                if not teacher.notification_email:
                    messages.info(
                        request,
                        "Son adresse de notification est vide\u00a0: l'adresse du compte n'est pas dans les domaines "
                        "autorisés (Paramètres). Indiquez-en une ci-dessous, ou laissez le professeur la choisir "
                        "depuis «\u00a0Mes notifications\u00a0».",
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
        **teacher_usage(teacher),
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
            "«\u00a0Voir le compte\u00a0»)."
        )
    return ""


def account_never_used(account):
    """Compte Professeur créé avec le professeur et jamais utilisé : invitation (ou activation) en attente, aucune
    connexion, aucun téléphone. Seul ce cas permet de supprimer le compte avec le professeur (audit ux-agents#12 :
    professeur ajouté par erreur, faute de frappe, doublon). Un compte qui a servi se désactive, il ne se supprime
    jamais (traçabilité)."""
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
        "bookings_upcoming": bookings.filter(starts_at__gte=now).exclude(status=Booking.Status.CANCELLED).count(),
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
    """Désactive (ne plus proposer aux familles) ou réactive un professeur.

    Le champ « active » (« 1 » ou « 0 »), envoyé par les boutons, dit l'état voulu : un double clic ou un second
    onglet ne défait pas l'action. Sans ce champ (ancien formulaire), l'état est inversé, comme avant."""
    wanted = request.POST.get("active")
    with transaction.atomic():
        teacher = get_object_or_404(Teacher.objects.select_for_update(), pk=pk)
        teacher.active = (wanted == "1") if wanted in ("0", "1") else not teacher.active
        teacher.save(update_fields=["active"])
    log(request, "admin_teacher_activation", teacher=teacher.pk, name=teacher.display_name, active=teacher.active)
    if teacher.active:
        text = f"{teacher.display_name} est proposé aux familles."
        if not has_schedule(teacher):
            text += " Il n'a encore aucun horaire\u00a0: ajoutez-en depuis «\u00a0Gérer ses disponibilités\u00a0»."
        messages.success(request, text)
    else:
        usage = teacher_usage(teacher)
        text = f"{teacher.display_name} n'est plus proposé aux familles."
        if usage["bookings_upcoming"]:
            text += f" Ses {usage['bookings_upcoming']} rendez-vous à venir sont conservés."
        if not Teacher.objects.filter(active=True).exists():
            text += " Attention\u00a0: plus aucun professeur n'est proposé aux familles."
        messages.success(request, text)
    return redirect(return_url(request, reverse("administration:teachers")))


@administrator_required
@require_POST
def teacher_move(request, pk):
    direction = request.POST.get("direction")
    if direction not in ("up", "down"):
        raise Http404
    move_item(Teacher, pk, direction)
    log(request, "admin_teacher_reordered", teacher=pk, direction=direction)
    messages.success(request, "L'ordre d'affichage est modifié.")
    return redirect(return_url(request, reverse("administration:teachers")))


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
            "supprimé. Désactivez-le plutôt\u00a0: il ne sera plus proposé aux familles "
            "et son historique reste intact.",
        )
        return redirect(edit_url)
    accounts = usage["unused_accounts"]
    if usage["accounts_total"] and not accounts:
        messages.error(
            request,
            f"{teacher.display_name} ne peut pas être supprimé parce qu'"
            f"{ACCOUNT_BLOCKER_TEXTS.get(usage['account_blocker'], ACCOUNT_BLOCKER_TEXTS['used'])}. Pour ne "
            "plus proposer ce professeur, décochez «\u00a0Proposé aux familles\u00a0»\u00a0; pour arrêter le "
            "compte, désactivez-le. Si le compte doit servir à autre chose, changez son rôle ou retirez-lui ce "
            "professeur associé\u00a0: vous pourrez alors supprimer le professeur.",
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
                    account.delete()
                locked.delete()
        except ProtectedError:
            # Un rendez-vous vient d'être pris, ou le compte vient d'être activé, entre la confirmation et le clic.
            messages.error(
                request,
                f"{name} vient de recevoir un rendez-vous, ou son compte vient d'être activé\u00a0: il ne peut plus "
                "être supprimé. Désactivez-le plutôt.",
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
    points = ["Ses horaires, ouvertures et fermetures sont supprimés avec lui."]
    if accounts:
        emails = ", ".join(item.email for item in accounts)
        points.append(
            f"Son compte de l'espace agents ({emails}), jamais utilisé, est supprimé aussi\u00a0: le lien de "
            "l'invitation déjà envoyée ne fonctionnera plus. Pour un professeur à garder sous un autre nom ou une "
            "autre adresse, corrigez plutôt sa fiche et son compte."
        )
    points.append("Cette action est irréversible. Pour simplement ne plus le proposer, désactivez-le.")
    return confirmation_page(
        request,
        f"Supprimer {teacher.display_name}{' et son compte' if accounts else ''}\u00a0?",
        "Ce professeur n'a aucun rendez-vous\u00a0: il peut être supprimé définitivement.",
        "Supprimer définitivement",
        edit_url,
        points=points,
        danger=True,
    )


# ---------------------------------------------------------------------------
# Listes : instruments et classes
# ---------------------------------------------------------------------------

# Chaque liste : le modèle, la colonne des rendez-vous où la valeur est recopiée en texte, et ses libellés.
LIST_KINDS = {
    "instruments": {
        "model": Instrument,
        "booking_field": "instrument",
        "title": "Instruments",
        "singular": "instrument",
        "new_label": "Nouvel instrument",
        "intro": (
            "Valeurs proposées dans le champ «\u00a0Instrument\u00a0» du formulaire de réservation. Dès qu'une valeur "
            "active existe, les familles et les agents choisissent dans une liste déroulante, sans saisie libre. "
            "Sans aucune valeur active, le champ reste une zone de texte libre."
        ),
    },
    "classes": {
        "model": SchoolClass,
        "booking_field": "class_name",
        "title": "Classes",
        "singular": "classe",
        "new_label": "Nouvelle classe",
        "intro": (
            "Valeurs proposées dans le champ «\u00a0Classe\u00a0» du formulaire de réservation. Dès qu'une valeur "
            "active existe, les familles et les agents choisissent dans une liste déroulante, sans saisie libre. "
            "Sans aucune valeur active, le champ reste une zone de texte libre."
        ),
    },
}


def list_config(kind):
    config = LIST_KINDS.get(kind)
    if config is None:
        raise Http404
    return config


def usage_counts(config):
    """{libellé en minuscules: nombre de rendez-vous} pour une liste (le rendez-vous garde le libellé en texte)."""
    field = config["booking_field"]
    counts = {}
    for row in Booking.objects.exclude(**{field: ""}).values(field).annotate(total=Count("id")):
        key = row[field].lower()
        counts[key] = counts.get(key, 0) + row["total"]
    return counts


def lists_url(kind):
    return f"{reverse('administration:lists')}#liste-{kind}"


@administrator_required
@require_http_methods(["GET", "POST"])
def lists(request):
    """Les deux listes sur une seule page, avec un formulaire d'ajout pour chacune."""
    posted_kind = request.POST.get("kind") if request.method == "POST" else None
    if request.method == "POST":
        list_config(posted_kind)  # 404 si le type de liste est inconnu
    add_forms = {}
    for kind, config in LIST_KINDS.items():
        data = posted_data(request) if kind == posted_kind else None
        add_forms[kind] = ListItemForm(data, model=config["model"], prefix=kind)
        add_forms[kind].fields["name"].label = config["new_label"]  # un libellé distinct par liste
    if posted_kind and add_forms[posted_kind].is_valid():
        config = list_config(posted_kind)
        model = config["model"]
        last = model.objects.order_by("-position").values_list("position", flat=True).first()
        item = model.objects.create(name=add_forms[posted_kind].cleaned_data["name"], position=(last or 0) + 1)
        log(request, "admin_list_item_created", list=posted_kind, item=item.name)
        messages.success(request, f"«\u00a0{item.name}\u00a0» est ajouté à la liste des {config['title'].lower()}.")
        return redirect(lists_url(posted_kind))

    sections = []
    for kind, config in LIST_KINDS.items():
        counts = usage_counts(config)
        items = list(config["model"].objects.all())
        sections.append(
            {
                "kind": kind,
                "title": config["title"],
                "singular": config["singular"],
                "intro": config["intro"],
                "form": add_forms[kind],
                "rows": [
                    {
                        "item": item,
                        "used": counts.get(item.name.lower(), 0),
                        "is_first": index == 0,
                        "is_last": index == len(items) - 1,
                    }
                    for index, item in enumerate(items)
                ],
            }
        )
    return page(
        request,
        "administration/admin_lists.html",
        "lists",
        "Instruments et classes",
        "Ces listes alimentent le formulaire de réservation. Une valeur déjà utilisée par un rendez-vous "
        "ne se supprime pas\u00a0: on la désactive, et elle disparaît du formulaire.",
        sections=sections,
        error_form=next((f for f in add_forms.values() if f.errors), None),
    )


@administrator_required
@require_http_methods(["GET", "POST"])
def list_item_edit(request, kind, pk):
    config = list_config(kind)
    item = get_object_or_404(config["model"], pk=pk)  # affichage
    editable = config["model"].objects.get(pk=pk)
    form = ListItemForm(posted_data(request), model=config["model"], instance=editable)
    used = usage_counts(config).get(item.name.lower(), 0)
    if request.method == "POST" and form.is_valid():
        new_name, new_active = form.cleaned_data["name"], form.cleaned_data["active"]
        changes = {}
        if new_name != item.name:
            changes["name"] = {"old": item.name, "new": new_name}
        if new_active != item.active:
            changes["active"] = {"old": item.active, "new": new_active}
        if changes:
            editable.name, editable.active = new_name, new_active
            editable.save(update_fields=["name", "active"])
            log(request, "admin_list_item_updated", list=kind, item=item.pk, changes=changes)
            text = f"«\u00a0{new_name}\u00a0» est enregistré."
            if "name" in changes and used:
                text += (
                    f" Les {used} rendez-vous déjà pris gardent l'ancien libellé «\u00a0{item.name}\u00a0»\u00a0: "
                    "ils restent tels que la famille les a saisis."
                )
            messages.success(request, text)
        else:
            messages.info(request, "Aucune modification à enregistrer.")
        return redirect(lists_url(kind))
    return page(
        request,
        "administration/admin_list_item_form.html",
        "lists",
        f"Modifier {config['singular']} «\u00a0{item.name}\u00a0»",
        form=form,
        item=item,
        config=config,
        kind=kind,
        used=used,
    )


@administrator_required
@require_POST
def list_item_toggle(request, kind, pk):
    config = list_config(kind)
    with transaction.atomic():
        item = get_object_or_404(config["model"].objects.select_for_update(), pk=pk)
        item.active = not item.active
        item.save(update_fields=["active"])
    log(request, "admin_list_item_activation", list=kind, item=item.name, active=item.active)
    if item.active:
        messages.success(request, f"«\u00a0{item.name}\u00a0» est de nouveau proposé dans le formulaire.")
    else:
        messages.success(request, f"«\u00a0{item.name}\u00a0» n'est plus proposé dans le formulaire.")
    return redirect(return_url(request, lists_url(kind)))


@administrator_required
@require_POST
def list_item_move(request, kind, pk):
    config = list_config(kind)
    direction = request.POST.get("direction")
    if direction not in ("up", "down"):
        raise Http404
    move_item(config["model"], pk, direction)
    log(request, "admin_list_item_reordered", list=kind, item=pk, direction=direction)
    return redirect(return_url(request, lists_url(kind)))


@administrator_required
@require_http_methods(["GET", "POST"])
def list_item_delete(request, kind, pk):
    """Suppression d'une valeur jamais utilisée. Sinon : désactivation seulement."""
    config = list_config(kind)
    item = get_object_or_404(config["model"], pk=pk)
    used = usage_counts(config).get(item.name.lower(), 0)
    if used:
        messages.error(
            request,
            f"«\u00a0{item.name}\u00a0» est utilisé par {used} rendez-vous\u00a0: il ne peut pas être supprimé. "
            "Désactivez-le pour ne plus le proposer.",
        )
        return redirect(lists_url(kind))
    if request.method == "POST":
        name = item.name
        item.delete()
        log(request, "admin_list_item_deleted", list=kind, item=name)
        messages.success(request, f"«\u00a0{name}\u00a0» est supprimé de la liste.")
        return redirect(lists_url(kind))
    return confirmation_page(
        request,
        f"Supprimer «\u00a0{item.name}\u00a0»\u00a0?",
        f"Aucun rendez-vous n'utilise cette valeur de la liste des {config['title'].lower()}.",
        "Supprimer cette valeur",
        lists_url(kind),
        points=["Cette action est irréversible."],
        danger=True,
    )


# ---------------------------------------------------------------------------
# Paramètres du site
# ---------------------------------------------------------------------------


@administrator_required
@require_http_methods(["GET", "POST"])
def site_settings(request):
    form = SiteSettingsForm(posted_data(request), instance=SiteSettings.load())
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        changes = snapshot_changes(form.before, settings_snapshot(saved), form.before.keys())
        if changes:
            log(request, "admin_settings_updated", changes=changes)
            messages.success(request, "Les paramètres sont enregistrés.")
        else:
            messages.info(request, "Aucune modification à enregistrer.")
        return redirect("administration:settings")
    return page(
        request,
        "administration/admin_settings.html",
        "settings",
        "Paramètres du site",
        "Ces réglages s'appliquent aussitôt à tout le site\u00a0: réservation, e-mails, conservation des données.",
        form=form,
        refused_teachers=teachers_with_refused_address(),
        domains_in_use=notification_domains_in_use(),
    )


def notification_domains_in_use():
    """Domaines des adresses de notification des professeurs et leur nombre, tant que le réglage des domaines est vide.

    Relecture de rgpd-donnees#1 : le réglage reste vide par défaut (comportement gardé) ; l'administrateur voit vers
    quelles messageries partent aujourd'hui les noms des élèves pour décider, avec le délégué à la protection des
    données, du domaine à autoriser. Liste vide quand le réglage est rempli (la page liste alors les adresses refusées).
    """
    if mail_service.notification_domains():
        return []
    counts = Counter(
        address.strip().rpartition("@")[2].lower()
        for address in Teacher.objects.exclude(notification_email="").values_list("notification_email", flat=True)
    )
    return [{"domain": domain, "count": count} for domain, count in sorted(counts.items(), key=lambda i: (-i[1], i[0]))]


def teachers_with_refused_address():
    """Professeurs dont l'adresse de notification n'est pas dans les domaines autorisés : rien ne leur est envoyé."""
    domains = mail_service.notification_domains()
    if not domains:
        return []
    teachers = Teacher.objects.exclude(notification_email="").order_by("position", "display_name")
    return [
        {"teacher": teacher, "url": reverse("administration:teacher_edit", kwargs={"pk": teacher.pk})}
        for teacher in teachers
        if not mail_service.domain_allowed(teacher.notification_email, domains)
    ]


# ---------------------------------------------------------------------------
# Intégration dans un autre site
# ---------------------------------------------------------------------------


@administrator_required
@require_safe
def embed(request):
    """Bloc HTML à coller sur n'importe quel site (WordPress, Drupal, Joomla, site statique…)."""
    site_url = settings.RESCO_SITE_URL
    embed_url = site_url + reverse("embed:home")
    script_url = static("public/embed-host.js")
    if not script_url.startswith(("http://", "https://")):
        script_url = site_url + script_url
    snippet = (
        f'<iframe src="{embed_url}" data-resco-embed\n'
        '        title="Réserver un rendez-vous d\'accompagnement musical"\n'
        '        width="100%" height="700" style="border:0"></iframe>\n'
        f'<script src="{script_url}" defer></script>'
    )
    return page(
        request,
        "administration/admin_embed.html",
        "embed",
        "Intégration dans un autre site",
        "Affichez la réservation dans une page de votre site, sans rien installer\u00a0: "
        "il suffit de coller un bloc de code.",
        snippet=snippet,
        embed_url=embed_url,
        standalone_url=site_url + reverse("public:home"),
        origins=SiteSettings.load().allowed_origins(),
    )


# ---------------------------------------------------------------------------
# File des e-mails
# ---------------------------------------------------------------------------

MAIL_KIND_LABELS = {
    "family_confirmation": "Confirmation à la famille",
    "family_moved": "Déplacement (famille)",
    "family_cancelled": "Annulation (famille)",
    "family_reminder": "Rappel à la famille",
    "family_new_link": "Nouveau lien personnel (famille)",
    "family_erasure": "Effacement des données (famille)",
    "teacher_event": "Notification à un professeur",
    "teacher_digest": "Récapitulatif quotidien d'un professeur",
    "staff_invitation": "Invitation d'un agent",
    "staff_password_reset": "Réinitialisation de mot de passe",
    "staff_password_changed": "Mot de passe modifié (information de l'agent)",
    "staff_mfa_activation": "Enregistrement du téléphone d'un agent",
    "staff_ldap_welcome": "Activation d'un compte de l'annuaire",
    "staff_recovery_code_used": "Code de secours utilisé (information de l'agent)",
    "staff_mfa_phone_changed": "Téléphone de double authentification changé (information de l'agent)",
    "staff_oidc_welcome": "Activation d'un compte Microsoft",
    "teacher_bulk_cancelled": "Annulation en masse (professeur)",
    "family_confirm_request": "Demande de confirmation (famille)",
    "family_email_changed": "Adresse corrigée par la famille (avis à l'ancienne adresse)",
    "teacher_erasure_cancelled": "Annulation après effacement des données (professeur)",
}


def mail_kind_label(kind):
    return MAIL_KIND_LABELS.get(kind, kind)


def mail_row(email, can_see_families, now=None):
    """Un message prêt à afficher.

    L'adresse d'une famille (et toute trace de cette adresse dans le message d'erreur du serveur de
    messagerie) n'est montrée qu'à l'administrateur qui a l'habilitation «\u00a0toutes les coordonnées\u00a0».
    `stale` : pour un message pas encore parti, la raison pour laquelle il ne partira plus (rendez-vous annulé ou
    passé, message plus récent, adresse corrigée…), ou "" s'il peut partir.
    """
    # Par défaut (type inconnu compris), l'adresse est masquée : seules celles des agents et des
    # professeurs, que l'administrateur gère lui-même, sont toujours visibles.
    hidden = not (can_see_families or email.kind.startswith(("staff_", "teacher_")))
    error = email.last_error
    if hidden and error:
        error = re.sub(re.escape(email.to_address), "[adresse masquée]", error, flags=re.IGNORECASE)
    stale = ""
    if email.status in (OutboundEmail.Status.PENDING, OutboundEmail.Status.FAILED):
        stale = notification_services.skip_reason(email, now or timeutils.now()) or ""
    return {
        "mail": email,
        "kind_label": mail_kind_label(email.kind),
        "recipient": None if hidden else email.to_address,
        "error": error,
        "stale": stale,
    }


def record_family_addresses(request, rows):
    """Journal des consultations (core/access_log.py) : adresses de familles affichées dans la file des e-mails.

    On garde le nombre de messages concernés et les références de leurs rendez-vous (une seule requête)."""
    staff_kinds = ("staff_", "teacher_")
    shown = [row["mail"] for row in rows if row["recipient"] and not row["mail"].kind.startswith(staff_kinds)]
    if not shown:
        return
    booking_ids = {mail.booking_id for mail in shown if mail.booking_id}
    references = []
    if booking_ids:
        references = list(Booking.objects.filter(pk__in=booking_ids).values_list("reference", flat=True))
    access_log.record(request, access_log.Kind.MAIL, references, count=len(shown))


@administrator_required
@require_safe
def mail_queue(request):
    form = MailFilterForm(request.GET)
    state = form.cleaned_data["state"] if form.is_valid() else ""
    emails = OutboundEmail.objects.select_related("booking")
    if state:
        emails = emails.filter(status=state)
    page_obj, query = paginate(request, emails.order_by("-created_at", "-pk"))
    counts = dict(OutboundEmail.objects.order_by().values_list("status").annotate(total=Count("id")))
    can_see_families = request.user.contacts_scope == Scope.ALL
    tabs = [
        {"value": value, "label": label, "count": sum(counts.values()) if not value else counts.get(value, 0)}
        for value, label in MailFilterForm.STATES
    ]
    now = timeutils.now()
    rows = [mail_row(email, can_see_families, now) for email in page_obj]
    record_family_addresses(request, rows)
    return page(
        request,
        "administration/admin_mail.html",
        "mail",
        "File des e-mails",
        "Tous les e-mails (confirmations, rappels, invitations) passent par cette file\u00a0: une panne de messagerie "
        "retarde l'envoi sans rien perdre.",
        rows=rows,
        page_obj=page_obj,
        query=query,
        tabs=tabs,
        state=state,
        can_see_families=can_see_families,
        requeuable_count=OutboundEmail.objects.filter(requeuable(timeutils.now())).count(),
    )


@administrator_required
@require_safe
def mail_detail(request, pk):
    email = get_object_or_404(OutboundEmail.objects.select_related("booking", "booking__teacher"), pk=pk)
    can_see_families = request.user.contacts_scope == Scope.ALL
    now = timeutils.now()
    row = mail_row(email, can_see_families, now)
    record_family_addresses(request, [row])
    return page(
        request,
        "administration/admin_mail_detail.html",
        "mail",
        "Détail d'un e-mail",
        row=row,
        can_see_families=can_see_families,
        booking_state=booking_state(email.booking, now),
        stale_hint=stale_hint(email, now),
        teacher_url=teacher_fix_url(email, row),
    )


def teacher_fix_url(email, row):
    """Fiche du professeur, quand un message à ce professeur ne partira pas à cause de son adresse ou de son départ
    (adresse hors des domaines autorisés, changée depuis, compte Professeur désactivé) : c'est là que l'on corrige."""
    if not row["stale"] or not notification_services.teacher_recipient_reason(email):
        return ""
    teacher_id = mail_service.teacher_recipient(email)
    if teacher_id is None or not Teacher.objects.filter(pk=teacher_id).exists():
        return ""
    return reverse("administration:teacher_edit", args=[teacher_id])


def booking_state(booking, now):
    """État actuel du rendez-vous d'un message, à lire avant de le renvoyer (sans nom d'élève ni coordonnée)."""
    if booking is None:
        return None
    return {
        "reference": booking.reference,
        "status": booking.display_status(now),
        "status_key": booking.status_key(now),
        "starts_at": booking.starts_at,
        "ends_at": booking.ends_at,
        "teacher": booking.teacher.display_name,
        "anonymized": booking.anonymized_at is not None,
        "url": reverse("staff:booking_detail", args=[booking.pk]),
    }


def stale_hint(email, now):
    """Que faire quand un message à la famille n'est plus à jour : lui envoyer un nouveau lien (e-mail complet et à
    jour), si le rendez-vous est encore à venir. Texte vide sinon."""
    booking = email.booking
    if (
        booking is None
        or not email.kind.startswith("family_")
        or booking.anonymized_at
        or booking.status != Booking.Status.CONFIRMED
        or booking.starts_at <= now
    ):
        return ""
    return (
        "Pour envoyer à la famille un e-mail à jour (horaire, professeur et lien personnel), ouvrez le rendez-vous "
        "et choisissez «\u00a0Envoyer un nouveau lien\u00a0» (ou «\u00a0Révoquer le lien personnel\u00a0» en cochant "
        "l'envoi d'un nouveau lien)."
    )


def requeuable(now):
    """Messages qu'un administrateur peut faire repartir tout de suite : en échec définitif, ou en attente d'un
    nouvel essai programmé plus tard. Un message en attente dont l'envoi est dû (ou EN COURS : _claim_batch le
    réserve pour CLAIM_DELAY) part déjà au prochain passage ; le remettre à zéro risquerait un double envoi."""
    return (
        Q(status=OutboundEmail.Status.FAILED)
        | Q(status=OutboundEmail.Status.PENDING, next_attempt_at__gt=now + notification_services.CLAIM_DELAY)
    ) & ~Q(body_text__in=mail_service.ERASED_BODIES)


def requeue(queryset, now):
    """Remet les messages dans la file pour un envoi au prochain passage (minuteur : chaque minute), avec un
    compteur d'essais remis à zéro. Les messages devenus inutiles ou faux (rappel, confirmation, déplacement ou
    nouveau lien d'un rendez-vous passé ou annulé, annonce au professeur d'un rendez-vous passé, annulé ou repris
    par un collègue, message remplacé par un plus récent sur le même rendez-vous, adresse corrigée depuis, demande
    de confirmation périmée, adresse anonymisée, message à un professeur parti, dont l'adresse n'est pas dans les
    domaines autorisés ou a changé depuis) seront annulés à ce moment-là (notifications.services.skip_reason)."""
    return queryset.filter(requeuable(now)).update(status=OutboundEmail.Status.PENDING, attempts=0, next_attempt_at=now)


@administrator_required
@require_POST
def mail_retry(request, pk):
    """Renvoie un message en échec, ou envoie tout de suite un message en attente d'un nouvel essai.

    Un message devenu faux (audit bugs-fonctionnels#1 : confirmation d'un rendez-vous annulé depuis, ancien horaire…)
    n'est pas renvoyé : il est annulé tout de suite, comme le ferait l'envoi, et la page dit pourquoi et quoi faire.
    """
    email = get_object_or_404(OutboundEmail.objects.select_related("booking"), pk=pk)
    now = timeutils.now()
    reason = ""
    if email.status in (OutboundEmail.Status.PENDING, OutboundEmail.Status.FAILED):
        reason = notification_services.skip_reason(email, now)
    if reason:
        if mail_service.cancel_unsent(OutboundEmail.objects.filter(pk=pk), reason):
            log(request, "admin_mail_cancelled", mail=pk, mail_kind=email.kind)
        hint = stale_hint(email, now)
        messages.warning(
            request,
            f"Ce message n'est plus à jour\u00a0: il n'est pas renvoyé et passe à l'état «\u00a0Annulé\u00a0». {reason}"
            + (f" {hint}" if hint else ""),
        )
    elif requeue(OutboundEmail.objects.filter(pk=pk), now):
        log(request, "admin_mail_requeued", mail=pk, mail_kind=email.kind)
        messages.success(request, "Le message est remis dans la file\u00a0: il sera envoyé dans la minute qui suit.")
    elif email.status == OutboundEmail.Status.PENDING:
        messages.info(request, "Ce message part déjà dans la minute qui suit\u00a0: rien à faire.")
    else:
        messages.error(request, "Seul un message en attente ou en échec peut être renvoyé.")
    return redirect(return_url(request, reverse("administration:mail_detail", kwargs={"pk": pk})))


@administrator_required
@require_http_methods(["GET", "POST"])
def mail_retry_all(request):
    """Renvoie d'un coup tous les messages en échec ou en attente d'un nouvel essai (après confirmation)."""
    now = timeutils.now()
    if request.method == "POST":
        count = requeue(OutboundEmail.objects.all(), now)
        log(request, "admin_mail_requeued_all", count=count)
        if count:
            messages.success(
                request, f"E-mails remis dans la file\u00a0: {count}. Ils partent dans la minute qui suit."
            )
        else:
            messages.info(request, "Aucun e-mail à renvoyer.")
        return redirect("administration:mail")
    count = OutboundEmail.objects.filter(requeuable(now)).count()
    return confirmation_page(
        request,
        f"Renvoyer les e-mails en attente et en échec ({count})\u00a0?",
        # Audit ux-agents#9 : plus de commande du serveur à l'écran (l'administrateur ne peut pas la lancer). Pour la
        # DSI, l'essai se fait avec « sudo resco-manage sendtestemail <adresse> ».
        "Ils partiront dans la minute qui suit, si l'envoi des e-mails fonctionne. Si des e-mails sont en échec "
        "depuis plusieurs heures, demandez d'abord à la DSI de vérifier que l'envoi fonctionne de nouveau.",
        "Tout renvoyer",
        reverse("administration:mail"),
        points=[
            "Les messages devenus inutiles ou faux ne partiront pas\u00a0: rappel, confirmation, déplacement ou "
            "nouveau lien d'un rendez-vous passé ou annulé, avis «\u00a0nouveau rendez-vous\u00a0» ou "
            "«\u00a0déplacé\u00a0» à un professeur pour un rendez-vous passé, annulé ou repris par un collègue, "
            "message remplacé par un plus récent sur le même rendez-vous, message pour une adresse de famille "
            "corrigée depuis, demande de confirmation périmée, message à un professeur dont le compte Professeur "
            "est désactivé, dont l'adresse n'est pas dans les domaines autorisés des paramètres ou a changé depuis. "
            "Ils sont annulés automatiquement.",
            "Les autres partiront même s'ils sont anciens (par exemple un lien de mot de passe expiré)\u00a0: annulez "
            "d'abord ceux qui ne servent plus, depuis la liste.",
        ],
    )


def cancel_hint(email):
    """Que faire si l'on a besoin plus tard du message annulé (il ne peut plus être renvoyé)."""
    if email.kind.startswith("family_") and email.booking_id:
        return (
            "Si la famille a besoin plus tard de son lien personnel, ouvrez le rendez-vous et choisissez "
            "«\u00a0Envoyer un nouveau lien\u00a0»\u00a0: elle recevra un e-mail complet et à jour."
        )
    if email.kind in ("staff_invitation", "staff_ldap_welcome", "staff_oidc_welcome", "staff_mfa_activation"):
        return (
            "Si la personne a besoin plus tard de ce lien, ouvrez son compte dans «\u00a0Comptes\u00a0» et "
            "renvoyez-le depuis «\u00a0Actions sur ce compte\u00a0»."
        )
    if email.kind == "staff_password_reset":
        return "La personne pourra demander un nouveau lien avec «\u00a0Mot de passe oublié\u00a0»."
    return ""


@administrator_required
@require_http_methods(["GET", "POST"])
def mail_cancel(request, pk):
    """Annule un message qui n'est pas parti (en attente ou en échec) : il ne sera jamais envoyé.

    GET : page de confirmation (audit ux-agents#4 : un clic à côté de « Renvoyer » suffisait, sans retour possible,
    car un message annulé ne peut plus être renvoyé). POST : annulation, comme avant.
    Son texte (données personnelles, lien personnel encore valable) est effacé aussitôt (audit rgpd-donnees#2).
    """
    email = get_object_or_404(OutboundEmail, pk=pk)
    detail_url = reverse("administration:mail_detail", kwargs={"pk": pk})
    if request.method == "POST":
        updated = mail_service.cancel_unsent(OutboundEmail.objects.filter(pk=pk))
        if updated:
            log(request, "admin_mail_cancelled", mail=pk, mail_kind=email.kind)
            messages.success(request, "Le message est annulé\u00a0: il ne sera pas envoyé.")
        else:
            messages.error(request, "Seul un message en attente ou en échec peut être annulé.")
        return redirect(return_url(request, detail_url))
    back = return_url(request, detail_url, source=request.GET.get("suite", ""))
    if email.status not in (OutboundEmail.Status.PENDING, OutboundEmail.Status.FAILED):
        messages.info(request, "Ce message n'est plus en attente\u00a0: il ne peut plus être annulé.")
        return redirect(detail_url)
    hint = cancel_hint(email)
    return confirmation_page(
        request,
        "Annuler l'envoi de ce message\u00a0?",
        f"«\u00a0{mail_kind_label(email.kind)}\u00a0» ({email.subject}) ne sera jamais envoyé.",
        "Annuler l'envoi",
        back,
        points=[
            "Cette action est définitive\u00a0: un message annulé ne peut plus être renvoyé.",
            *([hint] if hint else []),
            "Pour essayer de l'envoyer de nouveau, choisissez plutôt «\u00a0Garder le message\u00a0», puis "
            "«\u00a0Renvoyer\u00a0».",
        ],
        danger=True,
        cancel_label="Garder le message",
        next_url=back,
    )


# ---------------------------------------------------------------------------
# Journal de sécurité
# ---------------------------------------------------------------------------

EVENT_LABELS = {
    "login_success": "Connexion réussie",
    "login_password_ok": "Mot de passe validé",
    "login_failed": "Échec de connexion",
    "mfa_failed": "Code de double authentification refusé",
    "mfa_replay": "Code de double authentification déjà utilisé",
    "mfa_enrolled": "Double authentification activée",
    "mfa_setup_failed": "Échec de l'activation de la double authentification",
    "mfa_reset": "Double authentification réinitialisée",
    "mfa_setup_started": "Code QR d'activation affiché",
    "mfa_activation_sent": "Lien d'enregistrement du téléphone envoyé",
    "logout": "Déconnexion",
    "password_changed": "Mot de passe modifié",
    "password_reset_requested": "Réinitialisation du mot de passe demandée",
    "password_reset_throttled": "Réinitialisation du mot de passe bloquée (trop de demandes)",
    "password_reset_sent": "Lien de réinitialisation envoyé",
    "password_reset_done": "Mot de passe réinitialisé",
    "invitation_sent": "Invitation envoyée",
    "invitation_accepted": "Invitation acceptée",
    "link_invalid": "Lien de compte invalide ou expiré",
    "account_locked": "Compte verrouillé (trop d'échecs)",
    "account_unlocked": "Compte débloqué",
    "rate_limited": "Limite de débit atteinte",
    "admin_created": "Premier administrateur créé",
    "public_booking_created": "Réservation en ligne",
    "personal_move": "Rendez-vous déplacé par la famille",
    "personal_cancel": "Rendez-vous annulé par la famille",
    "personal_token_invalid": "Lien personnel inconnu",
    "personal_rate_limited": "Lien personnel\u00a0: limite de débit atteinte",
    "personal_session_refused": "Lien personnel\u00a0: session refusée",
    "admin_access_denied": "Accès refusé à l'administration",
    "admin_user_created": "Compte créé",
    "admin_user_updated": "Compte modifié",
    "admin_rights_changed": "Droits d'un compte modifiés",
    "admin_user_deactivated": "Compte désactivé",
    "admin_user_reactivated": "Compte réactivé",
    "admin_invitation_resent": "Invitation renvoyée",
    "admin_phone_activation_sent": "Lien d'activation du téléphone envoyé par un administrateur",
    "admin_links_cancelled": "Invitation ou lien d'activation annulé par un administrateur",
    "admin_password_link_sent": "Lien de mot de passe envoyé par un administrateur",
    "admin_teacher_created": "Professeur ajouté",
    "admin_teacher_updated": "Professeur modifié",
    "admin_teacher_activation": "Professeur activé ou désactivé",
    "admin_teacher_reordered": "Ordre des professeurs modifié",
    "admin_teacher_deleted": "Professeur supprimé",
    "admin_list_item_created": "Valeur de liste ajoutée",
    "admin_list_item_updated": "Valeur de liste modifiée",
    "admin_list_item_activation": "Valeur de liste activée ou désactivée",
    "admin_list_item_reordered": "Ordre d'une liste modifié",
    "admin_list_item_deleted": "Valeur de liste supprimée",
    "admin_settings_updated": "Paramètres modifiés",
    "admin_mail_requeued": "E-mail remis dans la file",
    "admin_mail_cancelled": "E-mail annulé",
    # Connexion par l'annuaire de la collectivité (section 13.1)
    "admin_auth_source_changed": "Mode de connexion modifié",
    "admin_ldap_relinked": "Compte relié de nouveau à l'annuaire",
    "ldap_unavailable": "Annuaire injoignable",
    "ldap_service_rejected": "Compte de service refusé par l'annuaire",
    "ldap_config_error": "Configuration de l'annuaire fautive",
    "ldap_identity_mismatch": "Identité relue dans l'annuaire différente",
    "ldap_check_bind": "Essai d'un mot de passe d'annuaire (diagnostic)",
    # Connexion par le compte Microsoft de la collectivité (docs/cadrage/06-connexion-oidc.md, section 5)
    "admin_oidc_relinked": "Compte relié à un autre compte Microsoft",
    "oidc_unavailable": "Service de connexion Microsoft injoignable",
    "oidc_config_error": "Configuration de la connexion Microsoft fautive",
    "oidc_token_invalid": "Jeton de connexion Microsoft refusé",
    "oidc_identity_mismatch": "Activation avec un autre compte Microsoft",
    "admin_blocklist_added": "Adresse ou domaine bloqué",
    "admin_blocklist_removed": "Adresse ou domaine débloqué",
    "password_reset_cancelled": "Lien de réinitialisation annulé par l'agent (« pas à l'origine de la demande »)",
    "admin_mail_requeued_all": "Tous les e-mails en attente et en échec renvoyés",
    "admin_blocklist_imported": "Domaines bloqués par import d'un fichier",
    "admin_blocklist_import_removed": "Import de domaines retiré de la liste de blocage",
    "admin_blocklist_held_added": "Domaines mis de côté lors d'un import, bloqués après vérification",
    "public_booking_blocked": "Réservation en ligne refusée (liste de blocage)",
    "personal_move_blocked": "Déplacement par la famille refusé (liste de blocage)",
    "staff_bulk_cancel": "Annulation en masse",
    "staff_bulk_cancel_failed": "Annulation en masse interrompue",
    # Données personnelles (RGPD) : administration/views_rgpd.py et commande erase_personal_data
    "erase_personal_data": "Effacement de données personnelles à la demande",
    "privacy_access_extract": "Extrait des données d'une personne (droit d'accès)",
    "privacy_mfa_failed": "Code refusé avant une opération sensible (données personnelles, export, droits, comptes)",
    "access_log_exported": "Export du journal des consultations",
    "privacy_erasure_conflict": "Effacement refusé (situation changée depuis l'aperçu)",
    # Sécurité des comptes : codes de secours, inactivité, appareil reconnu, clé TOTP
    "recovery_code_used": "Code de secours utilisé",
    "recovery_codes_generated": "Codes de secours générés",
    "recovery_codes_shown": "Codes de secours affichés à l'agent",
    "session_expired": "Session terminée automatiquement",
    "session_limit_closed": "Session la plus ancienne fermée (limite de sessions simultanées)",
    "session_closed": "Session fermée par l'agent (page « Mes sessions »)",
    "trusted_device_bypass": "Connexion depuis un appareil reconnu malgré le verrouillage du compte",
    "device_locked": "Appareil reconnu suspendu (trop d'essais)",
    "totp_key_rotated": "Secrets de double authentification rechiffrés (nouvelle clé)",
    # Confirmation par e-mail des réservations en ligne (core/services/confirmation.py)
    "personal_confirm": "Réservation confirmée par la famille",
    "public_confirmation_resent": "Demande de confirmation renvoyée",
    "booking_confirmation_expired": "Réservations non confirmées annulées",
    "booking_confirmation_extended": "Réservations en attente : nouvelle échéance après une restauration",
    # Parcours des familles : page « merci » et lien personnel
    "public_email_corrected": "Adresse e-mail corrigée par la famille (page de réservation)",
    "personal_rebook": "Réservation refaite par la famille après le délai de confirmation",
    "personal_other_booking": "Page d'un autre rendez-vous envoyée (lien personnel) : rien n'a été modifié",
    # Audit ux-agents#2 : tous les autres événements écrits par le code. Sans libellé, le journal montrait le code
    # informatique (« export_all », « staff_action_refused »…). Le test test_admin_journal_libelles relève dans le
    # code chaque type passé au journal et exige un libellé ici.
    "export_all": "Export complet des données téléchargé",
    "export_all_refused": "Export complet des données refusé (habilitation manquante)",
    "reports_access_denied": "Accès refusé aux rapports",
    "report_saved": "Rapport enregistré",
    "report_updated": "Rapport modifié",
    "report_deleted": "Rapport supprimé",
    "purge_data": "Purge automatique des anciennes données",
    "email_failed": "Échec d'envoi d'un e-mail (abandonné après plusieurs essais)",
    "mail_queue_neutralized": "File d'e-mails neutralisée après une restauration",
    "staff_action_refused": "Action refusée à un agent (droits insuffisants)",
    "staff_booking_refused": "Accès refusé à un rendez-vous (hors de ses agendas)",
    "staff_rate_limited": "Espace agents : trop d'actions en peu de temps",
    "staff_booking_created": "Rendez-vous saisi par un agent",
    "staff_booking_updated": "Rendez-vous modifié par un agent",
    "staff_booking_moved": "Rendez-vous déplacé par un agent",
    "staff_booking_cancelled": "Rendez-vous annulé par un agent",
    "staff_booking_attendance": "Présence notée par un agent",
    "staff_link_revoked": "Lien personnel d'une famille révoqué par un agent",
    "staff_notifications_updated": "Notifications d'un professeur modifiées (par lui-même)",
    "availability_refused": "Accès refusé aux disponibilités",
    "availability_rate_limited": "Disponibilités : trop de modifications en peu de temps",
    "availability_duration_changed": "Durée des rendez-vous d'un professeur modifiée",
    "availability_weekly_added": "Horaire hebdomadaire ajouté",
    "availability_weekly_updated": "Horaire hebdomadaire modifié",
    "availability_weekly_deleted": "Horaire hebdomadaire supprimé",
    "availability_open_added": "Ouverture ponctuelle ajoutée",
    "availability_open_deleted": "Ouverture ponctuelle supprimée",
    "availability_closure_created": "Fermeture ajoutée",
    "availability_closure_deleted": "Fermeture supprimée",
    "public_rate_limited": "Réservation en ligne : limite de débit atteinte",
    "public_honeypot": "Réservation en ligne refusée (envoi automatique d'un robot)",
    "public_antirobot_failed": "Réservation en ligne refusée (vérification anti-robot non faite)",
    "public_origin_refused": "Réservation en ligne refusée (formulaire envoyé depuis un autre site)",
    "admin_user_deleted": "Compte supprimé (jamais utilisé)",
    "mfa_phone_changed": "Téléphone de double authentification changé par l'agent",
}

# Libellés propres à un événement, quand la même clé n'a pas le même sens ailleurs (« bookings » vaut « rendez-vous
# anonymisés » pour la purge, « rendez-vous » pour un effacement à la demande).
EVENT_DETAIL_LABELS = {
    "purge_data": {
        "bookings": "Rendez-vous anonymisés",
        "events": "Lignes d'historique effacées",
        "links": "Liens personnels supprimés",
        "family_emails": "E-mails aux familles supprimés",
        "security_events": "Entrées du journal de sécurité supprimées",
        "rate_limits": "Compteurs de limitation supprimés",
        "challenges": "Défis anti-robot expirés supprimés",
        "old_emails": "Anciens e-mails de la file supprimés",
        "access_logs": "Entrées du journal des consultations supprimées",
        "blocked_addresses": "Adresses retirées de la liste de blocage",
    },
    "mail_queue_neutralized": {"count": "E-mails annulés"},
}

DETAIL_LABELS = {
    "by": "Par",
    "changes": "Changements",
    "path": "Adresse demandée",
    "role": "Rôle",
    "teacher": "Professeur",
    "name": "Nom",
    "item": "Valeur",
    "list": "Liste",
    "active": "Actif",
    "mail": "E-mail n°",
    "mail_kind": "Type d'e-mail",
    "direction": "Sens",
    "reason": "Raison",
    "scope": "Zone",
    "booking": "Rendez-vous n°",
    "all_teachers": "Agendas de tous les professeurs",
    "perimeter": "Périmètre",
    "extra_managed": "Professeurs gérés en plus",
    "contacts_scope": "Accès aux coordonnées",
    "minutes": "Durée (minutes)",
    "failures": "Échecs",
    # Connexion par l'annuaire de la collectivité (section 13.1)
    "source": "Mode de connexion",
    "sessions_closed": "Sessions fermées",
    # Limite de sessions simultanées (accounts/sessions.py)
    "limit": "Limite de sessions",
    "closed": "Sessions fermées",
    "cause": "Cause",
    "step": "Étape",
    "problem": "Problème",
    "detail": "Précision",
    # Liste de blocage et annulation en masse (EF-23, EF-24)
    "entry": "Entrée de la liste de blocage n°",
    "rule": "Règle de la liste de blocage n°",
    "rule_kind": "Type de règle",
    "domain": "Domaine",
    "operation": "Annulation en masse n°",
    "cancelled": "Rendez-vous annulés",
    "skipped": "Rendez-vous non annulés",
    "family_notified": "Familles prévenues",
    "fraud": "Réservations frauduleuses",
    # Données personnelles (RGPD)
    "bookings": "Rendez-vous",
    "cancelled_future": "Rendez-vous à venir annulés",
    "request_number": "Numéro de la demande",
    "notified": "E-mails envoyés à la famille",
    "teachers_notified": "E-mails envoyés aux professeurs",
    "notification_domain": "Domaine de la nouvelle adresse de notification",
    "unblocked": "Entrées retirées de la liste de blocage",
    "search_by": "Recherche par",
    "receipt": "Reçu n°",
    "rows": "Lignes",
    "count": "Nombre",
    # Sécurité des comptes
    "remaining": "Codes de secours restants",
    "method": "Méthode",
    "context": "Page",
    "idle_minutes": "Délai d'inactivité (minutes)",
    "recovery_codes_deleted": "Codes de secours supprimés",
    "accounts": "Comptes",
    # Appareil reconnu (accounts/devices.py), clé de la double authentification (commande totp_key), connexion par le
    # compte Microsoft (accounts/views_oidc.py). Les valeurs restent des codes courts (« activation », « aud »…).
    "window": "Essais de l'appareil (quart d'heure)",
    "day": "Essais de l'appareil (jour)",
    "key": "Identifiant de la clé",
    "mfa_trusted": "Code de l'application dispensé (double authentification de Microsoft)",
    "purpose": "Objet",
    "expected": "Compte Microsoft attendu",
    "received": "Compte Microsoft reçu",
    "check": "Contrôle du jeton refusé",
    # Audit ux-agents#2 : détails des événements qui n'avaient pas de libellé.
    "action": "Action",
    "format": "Format",
    "via": "Depuis",
    "email_fp": "Empreinte de l'adresse saisie",
    "email_id": "E-mail n°",
    "attempts": "Tentatives",
    "error": "Erreur",
    "status": "Présence",
    "requested": "Rendez-vous demandés",
    "report": "Rapport n°",
    "shared": "Partagé",
    "fields": "Champs modifiés",
    "before": "Avant",
    "after": "Après",
    "closure": "Fermeture n°",
    "opening": "Ouverture ponctuelle n°",
    "starts_at": "Début",
    "ends_at": "Fin",
    "cancel_bookings": "Rendez-vous annulés avec",
    "new_link_sent": "Nouveau lien envoyé",
    "previous": "Ancien rendez-vous n°",
    "reminders": "Rappels marqués comme traités",
    "digests": "Récapitulatifs marqués comme traités",
    "added": "Domaines ajoutés",
    "removed": "Entrées retirées",
    "skipped_existing": "Déjà présents",
    "skipped_public": "Messageries grand public écartées",
    "skipped_invalid": "Lignes qui ne sont pas un domaine",
    "fingerprint": "Empreinte",
    "email": "Adresse e-mail",
    "sensitive": "Domaines mis de côté pour vérification",
    "left": "Domaines mis de côté laissés autorisés",
}

# Valeurs codées de certains détails, écrites en clair (audit ux-agents#2 : « action : bulk_cancel » devient
# « Action : annulation en masse »). Une valeur absente de ces tables s'affiche telle quelle : un nom, un domaine ou
# une valeur nouvelle ne disparaissent jamais du journal.
DETAIL_VALUE_LABELS = {
    "action": {
        "bulk_cancel": "annulation en masse",
        "create": "saisie d'un rendez-vous",
        "edit": "modification d'un rendez-vous",
        "move": "déplacement d'un rendez-vous",
        "move_target": "déplacement vers l'agenda d'un professeur qu'il ne gère pas",
        "cancel": "annulation d'un rendez-vous",
        "attendance": "présence",
        "link": "lien personnel de la famille",
        "notifications": "réglage des notifications d'un professeur",
    },
    "reason": {
        "unknown_account": "aucun compte avec cette adresse",
        "inactive_account": "compte désactivé",
        "locked_account": "compte verrouillé",
        "no_password_yet": "mot de passe pas encore choisi (invitation en attente)",
        "bad_password": "mot de passe incorrect",
        "not_ldap_account": "compte qui n'est pas relié à l'annuaire",
        "ldap_not_activated": "compte de l'annuaire pas encore activé",
        "ldap_bad_code": "code de double authentification incorrect",
        "ldap_replay": "code de double authentification déjà utilisé",
        "ldap_bad_recovery_code": "code de secours incorrect",
        "ldap_recovery_replay": "code de secours déjà utilisé",
        "ldap_bad_password": "mot de passe refusé par l'annuaire",
        "ldap_locked": "accès par l'annuaire suspendu (trop de mots de passe refusés)",
        "ldap_unavailable": "annuaire injoignable",
        "ldap_not_found": "compte introuvable dans l'annuaire",
        "ldap_misconfigured": "configuration de l'annuaire fautive",
        "ldap_identity_mismatch": "identité différente dans l'annuaire",
        "ldap_service_rejected": "compte de service refusé par l'annuaire",
        "oidc_no_flow": "connexion Microsoft expirée (page restée ouverte trop longtemps)",
        "oidc_state": "connexion Microsoft expirée ou déjà utilisée",
        "oidc_provider_error": "erreur signalée par Microsoft",
        "oidc_provider_refused": "connexion refusée par Microsoft",
        "oidc_unknown_account": "compte Microsoft relié à aucun agent",
        "oidc_not_activated": "compte Microsoft pas encore activé",
        "oidc_identity_mismatch": "autre compte Microsoft que celui attendu",
        "oidc_unavailable": "service de connexion Microsoft injoignable",
        "oidc_misconfigured": "configuration de la connexion Microsoft fautive",
        "oidc_token_invalid": "jeton de connexion Microsoft refusé",
        "invalid": "code incorrect ou déjà utilisé",
        "replay": "code déjà utilisé",
        "limited": "trop de codes saisis",
        "enrollment": "activation de la double authentification",
        "regenerated": "nouveaux codes demandés par l'agent",
    },
    "scope": {
        "login": "connexion",
        "login-email": "connexion (même adresse)",
        "password-change": "changement de mot de passe",
        "reset": "mot de passe oublié",
        "link": "lien de compte non valable",
        "mfa": "code de double authentification",
        "phone-activation": "activation du téléphone",
        "activation-mail": "e-mail d'activation",
        "ldap-activation": "activation d'un compte de l'annuaire",
        "oidc": "connexion Microsoft",
        "oidc-activation": "activation d'un compte Microsoft",
        "write": "modifications de rendez-vous",
        "create": "saisie de rendez-vous",
        "bulk": "annulation en masse",
        "bulk_hourly": "annulation en masse (limite par heure)",
        "consultation": "consultation des créneaux",
        "reservation": "réservation",
        "nouvel_envoi": "nouvel envoi de la demande de confirmation",
        "correction_adresse": "correction de l'adresse e-mail",
    },
    "context": {
        "recovery_codes": "codes de secours",
        "export_all": "export complet des données",
        "erasure": "effacement de données personnelles",
        "access_extract": "extrait des données d'une personne",
        "admin_account": "droits d'administrateur ou toutes les coordonnées",
        "account_email": "changement d'adresse d'un compte",
        "invitation": "invitation",
        "phone_activation": "activation du téléphone",
        "password_link": "lien de mot de passe",
        "reset_mfa": "réinitialisation de la double authentification",
        "phone_change": "changement de téléphone",
    },
    "purpose": {
        "invitation": "invitation",
        "reset": "mot de passe oublié",
        "reset_cancel": "annulation d'une demande de mot de passe oublié",
        "mfa_activation": "activation du téléphone",
        "ldap_activation": "activation d'un compte de l'annuaire",
        "oidc_activation": "activation d'un compte Microsoft",
    },
    "method": {"recovery_code": "code de secours"},
    "format": {"json": "JSON", "csv": "CSV (tableur)"},
    "via": {"export_data": "commande lancée sur le serveur"},
    "direction": {"up": "vers le haut", "down": "vers le bas"},
    "list": {"instruments": "instruments", "classes": "classes"},
    "status": {value: str(label) for value, label in Booking.Status.choices},
    "mail_kind": MAIL_KIND_LABELS,
    "rule_kind": {"address": "adresse e-mail", "domain": "domaine"},
    "search_by": {"reference": "numéro de rendez-vous", "email": "adresse e-mail"},
}

FIELD_LABELS = {
    "email": "Adresse e-mail",
    "full_name": "Nom",
    "role": "Rôle",
    "teacher": "Professeur associé",
    "all_teachers": "Agendas de tous les professeurs",
    "perimeter": "Périmètre",
    "extra_managed": "Professeurs gérés en plus",
    "contacts_scope": "Accès aux coordonnées",
    "display_name": "Nom affiché",
    "discipline": "Discipline",
    "default_duration": "Durée par défaut",
    "color": "Couleur",
    "active": "Actif",
    "position": "Ordre",
    "notification_email": "E-mail de notification",
    "notify_each_event": "E-mail à chaque événement",
    "notify_daily_digest": "Récapitulatif quotidien",
    "digest_hour": "Heure du récapitulatif",
    "name": "Libellé",
    "organization_name": "Nom de l'établissement",
    "service_name": "Nom du service",
    "contact_email": "E-mail de contact",
    "contact_phone": "Téléphone de contact",
    "booking_horizon_days": "Horizon de réservation (jours)",
    "max_active_bookings_per_email": "Rendez-vous à venir par e-mail",
    "family_cutoff_hours": "Délai limite famille (heures)",
    "reminder_hours": "Rappel (heures)",
    "retention_months": "Conservation des données (mois)",
    "log_retention_months": "Conservation des journaux (mois)",
    "access_log_retention_months": "Conservation du journal des consultations (mois)",
    "privacy_notice": "Mentions RGPD",
    "embed_allowed_origins": "Sites autorisés à intégrer",
    "notification_domains": "Domaines autorisés pour les notifications des professeurs",
    "staff_idle_minutes": "Déconnexion après inactivité (minutes)",
    "staff_max_sessions": "Sessions simultanées par agent",
    "require_email_confirmation": "Confirmation par e-mail des réservations",
    "confirmation_minutes": "Délai de confirmation (minutes)",
    "dpo_contact": "Contact du délégué à la protection des données",
    "blocklist_retention_months": "Conservation des adresses bloquées (mois)",
    "accessibility_status": "État de conformité (accessibilité)",
    "accessibility_date": "Date de la déclaration d'accessibilité",
    "accessibility_results": "Résultats de l'audit d'accessibilité",
    "accessibility_schema_url": "Schéma pluriannuel d'accessibilité",
    "accessibility_plan_url": "Plan d'action d'accessibilité",
    "auth_source": "Mode de connexion",
    "external_id": "Identifiant dans l'annuaire",
}

# Valeurs du mode de connexion (« local », « ldap »), écrites en clair dans le journal.
SOURCE_LABELS = dict(Source.choices)

MAX_VALUE_LENGTH = 200


def event_label(kind):
    return EVENT_LABELS.get(kind, kind)


def format_value(value):
    """Valeur d'un détail du journal, en texte court et lisible (le gabarit l'échappe)."""
    if value is None or value == "" or value == []:
        return "aucun"
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, (list, tuple)):
        text = ", ".join(format_value(item) for item in value)
    elif isinstance(value, dict):
        text = ", ".join(f"{key}\u00a0: {format_value(item)}" for key, item in value.items())
    else:
        text = str(value)
    return text if len(text) <= MAX_VALUE_LENGTH else text[: MAX_VALUE_LENGTH - 1] + "…"


def detail_value(key, value):
    """Valeur d'un détail, écrite en clair si c'est un code connu (DETAIL_VALUE_LABELS), sinon telle quelle."""
    if isinstance(value, str):
        value = DETAIL_VALUE_LABELS.get(key, {}).get(value, value)
    return format_value(value)


def detail_lines(detail, agent_names, kind=""):
    """Détail d'un événement sous forme de lignes « Libellé : valeur ».

    `kind` : type de l'événement, pour les libellés qui lui sont propres (EVENT_DETAIL_LABELS)."""
    if not isinstance(detail, dict):
        return [format_value(detail)]
    labels = {**DETAIL_LABELS, **EVENT_DETAIL_LABELS.get(kind, {})}
    lines = []
    for key, value in detail.items():
        if key == "changes" and isinstance(value, dict):
            for field, change in value.items():
                old = change.get("old") if isinstance(change, dict) else None
                new = change.get("new") if isinstance(change, dict) else change
                if field == "auth_source":
                    old, new = SOURCE_LABELS.get(old, old), SOURCE_LABELS.get(new, new)
                label = FIELD_LABELS.get(field, field)
                if field == "external_id" and any(str(value).startswith(("oid:", "sub:")) for value in (old, new)):
                    label = "Identifiant du compte Microsoft"  # source « oidc » (docs/cadrage/06-connexion-oidc.md)
                lines.append(f"{label}{NBSP}: {format_value(old)} → {format_value(new)}")
        elif key == "by" and isinstance(value, int):
            lines.append(f"Par{NBSP}: {agent_names.get(value, f'agent n°{value}')}")
        elif key == "source" and isinstance(value, str) and value in SOURCE_LABELS:
            # Mode de connexion (« local », « ldap ») : écrit en clair.
            lines.append(f"{DETAIL_LABELS['source']}{NBSP}: {SOURCE_LABELS[value]}")
        elif key == "source" and value == "manual":
            # Origine d'une entrée de la liste de blocage (EF-24) : saisie par un administrateur…
            lines.append(f"Origine{NBSP}: saisie dans la liste de blocage")
        elif key == "source" and isinstance(value, str) and value.startswith("operation:"):
            # … ou proposée après une annulation en masse (EF-23).
            lines.append(f"Origine{NBSP}: annulation en masse n°{value.removeprefix('operation:')}")
        elif key == "source" and value == "import":
            # Domaines bloqués par l'import d'un fichier (liste de blocage).
            lines.append(f"Origine{NBSP}: import d'un fichier")
        elif key == "source" and value == "createadmin":
            # Premier administrateur créé en ligne de commande sur le serveur.
            lines.append(f"Origine{NBSP}: commande lancée sur le serveur")
        elif key == "source":
            # Autre origine : ce n'est pas un mode de connexion, la valeur est affichée telle quelle.
            lines.append(f"Origine{NBSP}: {format_value(value)}")
        else:
            lines.append(f"{labels.get(key, key)}{NBSP}: {detail_value(key, value)}")
    return lines


@administrator_required
@require_safe
def security_log(request):
    choices = sorted(((kind, event_label(kind)) for kind in security_kinds()), key=lambda choice: choice[1].lower())
    form = SecurityFilterForm(request.GET, kind_choices=choices)
    kind = form.cleaned_data["kind"] if form.is_valid() else ""
    events = SecurityEvent.objects.select_related("user")
    if kind:
        events = events.filter(kind=kind)
    events = list(events.order_by("-at", "-pk")[:SECURITY_LOG_SIZE])

    # Les noms des agents cités dans « by » (un seul accès à la base pour toute la page).
    author_ids = {
        event.detail["by"]
        for event in events
        if isinstance(event.detail, dict) and isinstance(event.detail.get("by"), int)
    }
    agent_names = dict(StaffUser.objects.filter(pk__in=author_ids).values_list("pk", "full_name"))
    rows = [
        {
            "event": event,
            "label": event_label(event.kind),
            "lines": detail_lines(event.detail, agent_names, event.kind),
        }
        for event in events
    ]
    return page(
        request,
        "administration/admin_security.html",
        "security",
        "Journal de sécurité",
        f"Les {SECURITY_LOG_SIZE} derniers événements\u00a0: connexions, échecs, changements de droits et d'accès.",
        filter_form=form,
        rows=rows,
        limit=SECURITY_LOG_SIZE,
        filtered=bool(kind),
    )
