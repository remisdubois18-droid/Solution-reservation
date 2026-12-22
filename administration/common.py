"""Outils communs aux vues de l'administration : page, journal, confirmation, limites d'envoi.

Tirés de views_admin.py (constat qualite-code-performance#9) : views_blocklist, views_rgpd, views_oidc et les vues par
sujet (views_accounts, views_teachers, views_lists, views_settings, views_mail, views_journal) les importent d'ici,
sans dépendre du gros fichier des vues. Les anciens chemins (« from administration.views_admin import page ») restent
valables.
"""

import re

from django import forms
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from accounts import recent_proof
from core import permissions, security
from core.models import StaffUser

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


# Onglet de chaque rubrique (gabarit admin_base.html). Les rubriques des deux espaces « Réglages » et « Données et
# sécurité » ont aussi leur entrée dans la sous-navigation de l'espace (même nom que la rubrique).
SETTINGS_SECTIONS = (
    "settings",
    "lists",
    "settings-reservation",
    "settings-etablissement",
    "embed",
    "settings-accessibilite",
    "texts",
)
DATA_SECTIONS = (
    "data",
    "rgpd",
    "blocklist",
    "access_log",
    "security",
    "data-conservation",
    "data-informations",
    "data-connexions",
)


def admin_tab(section):
    """Onglet surligné pour une rubrique : « todo » (À traiter, accueil), « tasks », « teachers », « users », « mail »,
    « settings » ou « data » ; "" pour une page qui n'appartient à aucun onglet."""
    if section == "home":
        return "todo"
    if section in SETTINGS_SECTIONS:
        return "settings"
    if section in DATA_SECTIONS:
        return "data"
    return section


def page(request, template, section, title, intro="", status=200, **context):
    """Affiche une page d'administration (rubrique `section` surlignée dans le menu).

    `todo_count` (nombre de l'onglet « À traiter ») n'est calculé que si le gabarit l'affiche : c'est une fonction,
    que le moteur de gabarits appelle à la lecture (administration/todo.py)."""
    readonly = (
        bool(getattr(request, "admin_readonly", False))
        or bool(context.pop("readonly", False))
        # « Voir comme » : toute page de l'administration est en consultation seule.
        or getattr(request, "preview_real_user", None) is not None
    )
    context.update(
        nav_section="admin",
        admin_section=section,
        admin_tab=admin_tab(section),
        page_title=title,
        page_intro=intro,
        # Version 1.4.0 : onglets et entrées proposés selon le profil (chaque vue revérifie : decorators.admin_access).
        access=permissions.admin_access_map(request.user),
        readonly=readonly,
    )
    if readonly:
        # Lecture seule : les champs des formulaires de la page sont grisés (les boutons d'envoi sont masqués par
        # admin_base.html) ; un envoi serait de toute façon refusé par le décorateur.
        for key, value in context.items():
            # Formulaires d'enregistrement seulement : les filtres d'une liste (filter_form…) restent utilisables.
            if isinstance(value, forms.BaseModelForm) or (key == "form" and isinstance(value, forms.BaseForm)):
                for field in value.fields.values():
                    field.disabled = True
    if "todo_count" not in context:
        from administration.todo import todo_count  # import ici : todo importe des vues qui importent ce module

        context["todo_count"] = lambda: todo_count(request)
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
    cancel_label="Revenir sans enregistrer",
    next_url="",
    section="",
):
    """Page « Êtes-vous sûr ? » : un formulaire POST (avec jeton CSRF) et un lien pour renoncer.

    `code_error` (chaîne, éventuellement vide) : l'opération demande une double authentification récente
    (accounts/recent_proof.py) ; la page ajoute le champ du code, avec ce message d'erreur s'il y en a un.
    `cancel_label` : texte du lien pour renoncer. Audit DES-05 : jamais « Annuler », réservé à l'annulation d'un
    rendez-vous ou d'un envoi ; par défaut « Revenir sans enregistrer », comme les autres formulaires.
    `next_url` : page où revenir après l'action, transmise dans le formulaire (champ « next »).
    `section` : rubrique de la page d'où vient l'action (onglet et sous-navigation surlignés)."""
    return page(
        request,
        "administration/admin_confirm.html",
        section,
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


def grants_full_access(role, contacts_scope, profile=None):
    """Rôle Administrateur ou accès à toutes les coordonnées : ces droits demandent un code récent (constat d'audit :
    une session restée ouverte suffisait pour se créer un compte administrateur durable). Version 1.4.0 : aussi un
    profil qui modifie les comptes des agents ou les données personnelles (gestionnaire, DPO)."""
    return role == Role.ADMIN or contacts_scope == Scope.ALL or sensitive_profile(profile)


def sensitive_profile(profile):
    """Profil qui donne la main sur des comptes ou sur les données personnelles des familles."""
    return profile is not None and (
        profile.is_admin
        or profile.accounts_admin == profile.Level.WRITE
        or profile.privacy_admin == profile.Level.WRITE
    )


FULL_ACCESS_LEAD = (
    "Vous donnez un profil d'administration ou l'accès à toutes les coordonnées des familles. Ces droits permettent de "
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


def move_item(model, pk, direction, queryset=None):
    """Échange un élément avec son voisin (« up » ou « down »), puis renumérote 1, 2, 3…

    Renuméroter évite les égalités de position (plusieurs éléments à 0 au départ), qui rendraient
    l'ordre imprévisible. Fonctionne pour les professeurs et les instruments. `queryset` : les éléments affichés,
    quand la page en cache certains (instruments retirés de la liste) ; sans lui, tous les éléments du modèle.
    """
    with transaction.atomic():
        items = list((queryset if queryset is not None else model.objects.all()).select_for_update())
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
