"""Administration : les guides d'utilisation, lisibles depuis l'application (« Que voulez-vous faire ? », groupe
« Aide »).

Les guides sont les fichiers docs/utilisateur/guide-*.md, livrés avec l'application (archive d'installation) : la page
les sert tels quels, en texte, pour qu'un nouvel administrateur trouve le mode d'emploi dans l'outil lui-même, sans
accès au serveur. Rien n'est lu en dehors de cette liste fermée.
"""

from django.conf import settings
from django.http import Http404, HttpResponse
from django.views.decorators.http import require_safe

from administration.decorators import administrator_required

GUIDES = {
    "administrateur": ("guide-administrateur.md", "Lire le guide de l'administrateur"),
    "gestionnaire": ("guide-gestionnaire.md", "Lire le guide du gestionnaire"),
    "professeur": ("guide-professeur.md", "Lire le guide du professeur"),
    "famille": ("guide-famille.md", "Lire le guide des familles"),
}


def guide_path(name):
    return settings.BASE_DIR / "docs" / "utilisateur" / GUIDES[name][0]


@administrator_required
@require_safe
def guide(request, name):
    if name not in GUIDES:
        raise Http404
    try:
        content = guide_path(name).read_bytes()
    except FileNotFoundError as exc:
        raise Http404 from exc
    response = HttpResponse(content, content_type="text/plain; charset=utf-8")
    response["Content-Disposition"] = f'inline; filename="{GUIDES[name][0]}"'
    return response
