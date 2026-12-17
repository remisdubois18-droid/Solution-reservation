"""Contrôle d'accès du module « rapports » (EF-11, ENF-04).

Les droits sont vérifiés ICI, côté serveur, à chaque requête, avec les fonctions de core.permissions :
masquer un lien dans un menu ne protège rien. Les personnes non connectées n'arrivent jamais jusqu'aux
vues (core.middleware.StaffAreaMiddleware les renvoie vers la connexion) ; ces décorateurs refusent
quand même l'accès par prudence.

Usage :

    @builder_required
    def ma_vue(request):
        ...
"""

from functools import wraps

from django.shortcuts import render

from core import permissions, security
from core.models import StaffUser
from reports import standard


def can_export(user):
    """L'export complet contient les coordonnées des familles : rôle Administrateur ET habilitation « toutes »."""
    return permissions.is_admin(user) and user.contacts_scope == StaffUser.ContactsScope.ALL


def page(request, template, section, context=None, status=200):
    """Affiche un gabarit de l'espace agents.

    - `nav_section` surligne la rubrique « Rapports » du menu général ;
    - `section` surligne la page courante dans le menu des rapports (reports/_nav.html), dont les entrées
      réservées (générateur, export complet) ne sont proposées qu'aux agents autorisés.
    """
    base = {
        "nav_section": "reports",
        "section": section,
        "reports_list": standard.STANDARD_REPORTS,
        "can_build": permissions.can_build_reports(request.user),
        "is_admin": permissions.is_admin(request.user),
        # Lien « Export complet » : seulement pour qui peut s'en servir (administrateur ayant toutes les coordonnées).
        "can_export": can_export(request.user),
    }
    return render(request, template, {**base, **(context or {})}, status=status)


def too_many_requests(request, key, limit, window_seconds):
    """Réponse 429 si l'agent dépasse `limit` demandes en `window_seconds` secondes, sinon None.

    Les rapports les plus lourds (remplissage, générateur, export complet) sont ainsi protégés contre
    un script ou un rechargement en boucle.
    """
    if security.allow(f"reports:{key}:{request.user.pk}", limit, window_seconds):
        return None
    return page(request, "reports/too_many.html", "", status=429)


def _require(check, audience):
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not check(request.user):
                # Une tentative refusée est un événement de sécurité ; on limite les lignes écrites
                # (20 par quart d'heure et par personne) pour qu'un rechargement en boucle ne remplisse pas le journal.
                if security.allow(f"reports-denied:{request.user.pk}", 20, 900):
                    security.log_event("reports_access_denied", request, user=request.user, path=request.path[:200])
                return page(request, "reports/forbidden.html", "", {"audience": audience}, status=403)
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


# Tous les agents actifs (lecteur, professeur, gestionnaire, administrateur) :
# leurs chiffres sont limités à leur périmètre.
reports_required = _require(permissions.can_view_reports, "")
# Générateur de rapports et rapports enregistrés : administrateurs et gestionnaires.
builder_required = _require(
    permissions.can_build_reports, "aux profils qui ont «\u00a0Statistiques\u00a0» en Modification"
)
# Export complet des données : administrateurs.
export_required = _require(permissions.is_admin, "aux administrateurs")
