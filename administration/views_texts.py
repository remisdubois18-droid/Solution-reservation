"""Administration, Réglages → « Textes du site » : les textes des pages des familles et des e-mails, modifiables sans
toucher au code (liste des textes, texte d'origine et règles : core/site_texts.py).

Qui : un administrateur AUTORISÉ SUR LE SERVEUR (core.permissions.can_edit_texts ; commande « resco-manage textes
--autoriser ADRESSE », administration/management/commands/textes.py). Un administrateur sans ce droit voit une page
qui explique comment l'obtenir (code 403) ; un agent qui n'est pas administrateur est refusé comme partout dans
l'administration (administrator_required).

- liste : les textes rangés par page ou par e-mail, avec leur état (texte d'origine, ou modifié le … par …) ;
- modifier : un texte à la fois, avec son texte d'origine sous les yeux ; « Enregistrer » le met en ligne aussitôt ;
  un texte enregistré identique à l'origine revient à « texte d'origine » (aucune ligne gardée en base) ;
- remettre le texte d'origine : supprime le texte modifié.
Chaque changement est noté au journal de sécurité, avec l'ancien et le nouveau texte (événements
`admin_site_text_updated` et `admin_site_text_reset`).
"""

import functools

from django.contrib import messages
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from administration.common import log, page, posted_data
from administration.decorators import administrator_required
from administration.forms_texts import SiteTextForm
from core import permissions, site_texts
from core.models import SiteText

GRANT_COMMAND = "resco-manage textes --autoriser"


def texts_editor_required(view):
    """Administrateur autorisé sur le serveur ; un autre administrateur lit comment obtenir le droit (403)."""

    @administrator_required
    @functools.wraps(view)
    def wrapper(request, *args, **kwargs):
        if not permissions.can_edit_texts(request.user):
            return page(
                request,
                "administration/admin_texts_forbidden.html",
                "texts",
                "Textes du site",
                status=403,
                grant_command=f"{GRANT_COMMAND} {request.user.email}",
            )
        return view(request, *args, **kwargs)

    return wrapper


def definition_of(key):
    definition = site_texts.TEXTS.get(key)
    if definition is None:
        raise Http404
    return definition


def list_url(definition=None):
    url = reverse("administration:site_texts")
    return f"{url}#textes-{definition.place}" if definition else url


def label_of(definition):
    """« Page d'accueil (choix du professeur) · Titre de la page » : ce qui est noté au journal."""
    return f"{definition.place_title} · {definition.label}"


def changed_by(row):
    """Auteur de la modification ; son nom gardé si le compte a été supprimé depuis ; "" s'il n'est pas connu."""
    if row.updated_by is not None:
        return row.updated_by.full_name or row.updated_by.email
    return row.updated_by_name


@texts_editor_required
@require_safe
def site_texts_page(request):
    changed = {row.key: row for row in SiteText.objects.select_related("updated_by")}
    groups = []
    for place, title, texts in site_texts.by_place():
        rows = []
        for definition in texts:
            row = changed.get(definition.key)
            rows.append(
                {
                    "definition": definition,
                    "current": row.text if row is not None else definition.default,
                    "row": row,
                    "changed_by": changed_by(row) if row is not None else "",
                    "url": reverse("administration:site_text_edit", kwargs={"key": definition.key}),
                }
            )
        url_name = site_texts.PLACES[place]["url"]
        groups.append({"key": place, "title": title, "rows": rows, "page_url": reverse(url_name) if url_name else ""})
    return page(
        request,
        "administration/admin_texts.html",
        "texts",
        "Textes du site",
        "Les titres et les phrases des pages des familles, et les e-mails qu'elles reçoivent. Un texte enregistré "
        "s'affiche aussitôt\u00a0; «\u00a0Remettre le texte d'origine\u00a0» annule toujours vos changements.",
        groups=groups,
        changed_count=sum(1 for key in changed if key in site_texts.TEXTS),
    )


@texts_editor_required
@require_http_methods(["GET", "POST"])
def site_text_edit(request, key):
    definition = definition_of(key)
    row = SiteText.objects.select_related("updated_by").filter(key=key).first()
    current = row.text if row is not None else definition.default
    form = SiteTextForm(posted_data(request), definition=definition, initial={"text": current})
    if request.method == "POST" and form.is_valid():
        new = form.cleaned_data["text"]
        if new == current:
            messages.info(request, "Aucun changement\u00a0: le texte est le même.")
            return redirect(list_url(definition))
        with transaction.atomic():
            if new == definition.default:
                SiteText.objects.filter(key=key).delete()
            else:
                SiteText.objects.update_or_create(
                    key=key,
                    defaults={
                        "text": new,
                        "updated_by": request.user,
                        "updated_by_name": request.user.full_name or request.user.email,
                    },
                )
            log(
                request,
                "admin_site_text_updated",
                site_text=label_of(definition),
                changes={"text": {"old": current, "new": new}},
            )
        messages.success(request, f"{label_of(definition)}\u00a0: texte enregistré, il s'affiche aussitôt.")
        return redirect(list_url(definition))
    place_url = site_texts.PLACES[definition.place]["url"]
    return page(
        request,
        "administration/admin_text_form.html",
        "texts",
        f"Modifier\u00a0: {definition.label}",
        definition.place_title,
        form=form,
        definition=definition,
        row=row,
        changed_by=changed_by(row) if row is not None else "",
        back_url=list_url(definition),
        page_url=reverse(place_url) if place_url else "",
    )


@texts_editor_required
@require_POST
def site_text_reset(request, key):
    definition = definition_of(key)
    with transaction.atomic():
        row = SiteText.objects.select_for_update().filter(key=key).first()
        if row is not None:
            row.delete()
            log(
                request,
                "admin_site_text_reset",
                site_text=label_of(definition),
                changes={"text": {"old": row.text, "new": definition.default}},
            )
    if row is None:
        messages.info(request, f"{label_of(definition)}\u00a0: c'était déjà le texte d'origine.")
    else:
        messages.success(request, f"{label_of(definition)}\u00a0: texte d'origine remis, il s'affiche aussitôt.")
    return redirect(list_url(definition))
