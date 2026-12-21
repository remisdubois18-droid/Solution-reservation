"""Aide intégrée de l'espace agents (audit du 21/12/2026, chantier 20, constat UTI-01) : les guides d'utilisation en
page lisible, ouverts à tous les agents depuis le menu « Mon compte » → « Aide ».

Qui lit quel guide, conversion et nettoyage du Markdown : core.guides. Rien n'est écrit ici (GET seulement).
"""

from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_safe

from core import guides


def guide_url(name):
    return reverse("staff:guide", kwargs={"name": name})


@require_safe
def help_home(request):
    """« Aide » : le guide du profil de l'agent."""
    return redirect("staff:guide", name=guides.own_guide(request.user))


def _toc_tree(entries):
    """Sommaire à deux niveaux : [(identifiant, texte, [(identifiant, texte), …]), …]."""
    tree = []
    for level, anchor, text in entries:
        if level == 2 or not tree:
            tree.append((anchor, text, []))
        else:
            tree[-1][2].append((anchor, text))
    return tree


@require_safe
def guide(request, name):
    readable = guides.guides_for(request.user)
    if name not in readable:
        # Nom inconnu, ou guide de l'administrateur pour qui n'entre pas dans l'administration : même réponse.
        raise Http404
    try:
        rendered = guides.render(name, {other: guide_url(other) for other in readable})
    except FileNotFoundError as exc:
        raise Http404 from exc
    own = guides.own_guide(request.user)
    return render(
        request,
        "staff/guide.html",
        {
            "nav_section": "help",
            "guide_name": name,
            "guide_title": rendered.title,
            "essential_title": rendered.essential_title,
            # HTML produit par core.guides (HTML des guides échappé, liens filtrés) : seul contenu marqué sûr ici.
            "intro_html": mark_safe(rendered.intro_html),  # noqa: S308
            "essential_html": mark_safe(rendered.essential_html),  # noqa: S308
            "body_html": mark_safe(rendered.body_html),  # noqa: S308
            "toc": _toc_tree(rendered.toc),
            "other_guides": [
                {"name": other, "title": guides.GUIDES[other][1], "url": guide_url(other), "own": other == own}
                for other in readable
            ],
        },
    )
