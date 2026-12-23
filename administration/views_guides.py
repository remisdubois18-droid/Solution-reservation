"""Administration : les guides d'utilisation dans « Que voulez-vous faire ? », groupe « Aide ».

Depuis le chantier 20 de l'audit du 21/12/2026 (constat UTI-01), les guides se lisent en page lisible dans l'aide de
l'espace agents (staff/aide.py, core/guides.py), ouverte à tous les agents depuis « Mon compte » → « Aide ».
L'ancienne adresse /gestion/administration/guides/<nom> (texte brut) renvoie vers cette page : favoris et liens déjà
transmis continuent de fonctionner. Rien n'est lu ici.
"""

from django.http import Http404
from django.shortcuts import redirect
from django.views.decorators.http import require_safe

# Libellés des tâches du groupe « Aide » (administration.views_admin.task_groups), dans cet ordre.
GUIDES = {
    "administrateur": ("guide-administrateur.md", "Lire le guide de l'administrateur"),
    "gestionnaire": ("guide-gestionnaire.md", "Lire le guide du gestionnaire"),
    "professeur": ("guide-professeur.md", "Lire le guide du professeur"),
    "famille": ("guide-famille.md", "Lire le guide des familles"),
}


@require_safe
def guide(request, name):
    """Ancienne adresse : renvoie vers le guide dans l'aide (qui revérifie qui peut le lire)."""
    if name not in GUIDES:
        raise Http404
    return redirect("staff:guide", name=name)
