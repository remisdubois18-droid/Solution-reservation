"""Contrôle d'accès de l'administration (EF-11, ENF-04).

Toutes les pages et toutes les actions de la partie « administration » sont réservées au rôle
Administrateur. Le contrôle est fait ICI, côté serveur, à chaque requête : masquer un lien dans un
menu ne protège rien, c'est le décorateur qui refuse l'accès.

Pour protéger une nouvelle vue, il suffit de l'écrire ainsi :

    @administrator_required
    def ma_vue(request):
        ...
"""

from functools import wraps

from django.shortcuts import render

from core import permissions, security


def administrator_required(view):
    """Répond « 403 Interdit » à tout utilisateur qui n'est pas un administrateur actif.

    Les personnes non connectées n'arrivent jamais jusqu'ici : l'intergiciel
    core.middleware.StaffAreaMiddleware les renvoie vers la page de connexion avant la vue.
    Par prudence, ce décorateur refuse aussi l'accès si cet intergiciel venait à être retiré.
    """

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not permissions.is_admin(request.user):
            # Une tentative d'accès refusée est un événement de sécurité à garder en mémoire. On limite
            # le nombre de lignes écrites (20 par quart d'heure et par personne) : un agent qui actualise
            # la page en boucle ne doit pas remplir le journal.
            if security.allow(f"admin-denied:{request.user.pk}", 20, 900):
                security.log_event("admin_access_denied", request, user=request.user, path=request.path[:200])
            return render(request, "administration/admin_forbidden.html", status=403)
        return view(request, *args, **kwargs)

    return wrapper
