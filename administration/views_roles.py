"""Administration → Comptes → « Profils » (version 1.2.0) : les profils de droits, en un tableau (une colonne par
profil, une ligne par réglage), puis leur création, leur modification et leur suppression.

Chaque compte a un profil (core.models.Profile) ; core/permissions.py lit le profil à chaque requête. Modifier un
profil change donc aussitôt les droits de tous ses comptes (le rôle et le droit aux coordonnées recopiés dans les
comptes suivent : Profile.save). Les textes des réglages viennent de administration/roles.py.
"""

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, ProtectedError
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts import recent_proof
from accounts import services as account_services
from administration import roles
from administration.common import log, page, posted_data
from administration.decorators import admin_access, administrator_required
from administration.forms_admin import snapshot_changes
from administration.forms_profiles import ProfileForm, profile_snapshot
from core.models import ADMIN_ELEMENTS, ContactsScope, Profile

# Donner l'accès à toutes les coordonnées des familles à des comptes existants : code de double authentification
# récent, comme dans la fiche d'un compte (administration.views_accounts.user_edit).
PROFILE_WIDENING_LEAD = (
    "Vous donnez plus de droits aux {accounts} compte(s) qui ont ce profil\u00a0: {gains}. Ils s'appliquent dès "
    "l'enregistrement."
)
PROFILE_FULL_ACCESS_LEAD = (
    "Vous donnez à ce profil l'accès à toutes les coordonnées des familles. Tous ses comptes pourront voir les e-mails "
    "et les téléphones des familles de leurs agendas."
)


def external_login():
    """Connexions sans mot de passe local activées sur ce serveur (texte des garde-fous), ou "" s'il n'y en a pas :
    la page ne parle alors ni de l'annuaire ni de Microsoft (même règle que les autres pages)."""
    ways = []
    if account_services.directory_enabled():
        ways.append("l'annuaire")
    if account_services.oidc_enabled():
        ways.append("son compte Microsoft")
    return " ou ".join(ways)


@admin_access("accounts_admin")
@require_safe
def roles_page(request):
    profiles = list(Profile.objects.annotate(count=Count("accounts")).order_by("order", "name"))
    rows = [
        {
            "title": element.title,
            "meanings": element.meanings,
            "cells": [element.label(getattr(profile, element.field)) for profile in profiles],
        }
        for element in roles.ELEMENTS
    ]
    return page(
        request,
        "administration/admin_roles.html",
        "users",
        "Profils",
        "Ce que chaque profil peut lire ou modifier. Chaque compte a un profil, choisi dans sa fiche. Modifier un "
        "profil change aussitôt les droits de tous ses comptes.",
        profiles=profiles,
        rows=rows,
        elements=roles.ELEMENTS,
        always=roles.ALWAYS,
        external_login=external_login(),
        rescue_reason=account_services.rescue_reason(),
        preview_enabled=True,
    )


LEVELS = {"none": 0, "read": 1, "write": 2}
SCOPES = {ContactsScope.NONE: 0, ContactsScope.OWN: 1, ContactsScope.ALL: 2}


def widened_rights(form, profile):
    """Réglages du profil enregistré qui donneraient PLUS de droits aux comptes qui l'ont déjà : [titre du réglage].
    Vide pour un profil sans compte (il ne donne encore de droits à personne)."""
    if not form.accounts:
        return []
    data = form.cleaned_data
    gains = []
    for field in ("bookings", "availability", "reports", *ADMIN_ELEMENTS):
        if LEVELS.get(data.get(field), 0) > LEVELS.get(getattr(profile, field), 0):
            gains.append(field)
    if data.get("bulk_cancel") and not profile.bulk_cancel:
        gains.append("bulk_cancel")
    if data.get("can_book") and not profile.can_book:
        gains.append("can_book")
    if data.get("agendas") == Profile.Agendas.SEEN and profile.agendas == Profile.Agendas.OWN:
        gains.append("agendas")  # « Le sien » → « Tous ceux qu'il voit » : il modifie tous les agendas qu'il voit
    if SCOPES.get(data.get("contacts_scope"), 0) > SCOPES.get(profile.contacts_scope, 0):
        gains.append("contacts_scope")
    return [roles.ELEMENTS_BY_FIELD[field].title for field in gains]


def _form_page(request, form, profile, title):
    return page(
        request,
        "administration/admin_profile_form.html",
        "users",
        title,
        "",
        form=form,
        profile=profile,
        accounts=profile.accounts.order_by("full_name") if profile is not None else [],
        can_delete=profile is not None and not form.accounts,
    )


@administrator_required
@require_http_methods(["GET", "POST"])
def profile_create(request):
    """Nouveau profil, à partir d'un profil existant (« ?depuis=<code> » : ses réglages sont repris) ou de rien."""
    source = Profile.objects.filter(code=request.GET.get("depuis", "")).first()
    initial = {}
    if source is not None:
        initial = {field: getattr(source, field) for field in ProfileForm._meta.fields if field != "name"}
        initial["name"] = f"Copie de {source.name}"[:60]
    form = ProfileForm(posted_data(request), initial=initial)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            profile = form.save()
        log(request, "admin_profile_created", profile=profile.name, changes=profile_snapshot(profile))
        messages.success(
            request, f"Profil «\u00a0{profile.name}\u00a0» créé. Il se choisit maintenant dans la fiche d'un compte."
        )
        return redirect("administration:roles")
    return _form_page(request, form, None, "Nouveau profil")


@administrator_required
@require_http_methods(["GET", "POST"])
def profile_edit(request, code):
    profile = get_object_or_404(Profile, code=code)
    before = profile_snapshot(profile)
    form = ProfileForm(posted_data(request), instance=Profile.objects.get(pk=profile.pk))
    if request.method == "POST" and form.is_valid():
        gains = widened_rights(form, profile)
        if gains:
            # Plus de droits pour des comptes existants : confirmation par la double authentification, avec la
            # liste de ce qui s'élargit et le nombre de comptes concernés.
            proven, error = recent_proof.verify_posted_code(request, "admin_profile")
            if not proven:
                lead = PROFILE_WIDENING_LEAD.format(
                    accounts=form.accounts, gains=", ".join(f"«\u00a0{title}\u00a0»" for title in gains)
                )
                if "Coordonnées des familles" in gains and form.cleaned_data.get("contacts_scope") == ContactsScope.ALL:
                    lead += " " + PROFILE_FULL_ACCESS_LEAD
                return recent_proof.step_up_page(
                    request,
                    title=f"Profil {profile.name}",
                    lead=lead,
                    submit_label="Confirmer et enregistrer",
                    cancel_url=reverse("administration:profile_edit", kwargs={"code": profile.code}),
                    error=error,
                )
        with transaction.atomic():
            saved = form.save()
        changes = snapshot_changes(before, profile_snapshot(saved), list(profile_snapshot(saved)))
        if changes:
            log(request, "admin_profile_changed", profile=saved.name, accounts=form.accounts, changes=changes)
            text = f"Profil «\u00a0{saved.name}\u00a0» enregistré."
            if form.accounts:
                text += f" Les droits de ses {form.accounts} compte(s) ont changé aussitôt."
            messages.success(request, text)
        else:
            messages.info(request, "Rien n'a changé.")
        return redirect("administration:roles")
    return _form_page(request, form, profile, f"Profil {profile.name}")


@administrator_required
@require_POST
def profile_delete(request, code):
    profile = get_object_or_404(Profile, code=code)
    count = profile.accounts.count()
    if count:
        messages.error(
            request,
            f"Le profil «\u00a0{profile.name}\u00a0» a encore {count} compte(s)\u00a0: donnez-leur d'abord un autre "
            "profil, dans la fiche de chaque compte.",
        )
        return redirect("administration:profile_edit", code=profile.code)
    name = profile.name
    try:
        profile.delete()
    except ProtectedError:  # un compte vient de recevoir ce profil
        messages.error(request, f"Le profil «\u00a0{name}\u00a0» vient d'être donné à un compte\u00a0: il est gardé.")
        return redirect("administration:profile_edit", code=profile.code)
    log(request, "admin_profile_deleted", profile=name)
    messages.success(request, f"Profil «\u00a0{name}\u00a0» supprimé.")
    return redirect("administration:roles")

