"""Administration → Comptes → « Droits de chaque rôle » (version 1.0.0) : ce que chaque rôle peut voir, ajouter,
modifier ou supprimer, en un tableau (contenu : administration/roles.py, repris par le guide de l'administrateur).

La page décrit les règles ; elle n'en applique aucune (chaque page revérifie les droits : core/permissions.py).
"""

from django.views.decorators.http import require_safe

from accounts import services as account_services
from administration import roles
from administration.common import page
from administration.decorators import administrator_required


def external_login():
    """Connexions sans mot de passe local activées sur ce serveur (texte des garde-fous), ou "" s'il n'y en a pas :
    la page ne parle alors ni de l'annuaire ni de Microsoft (même règle que les autres pages)."""
    ways = []
    if account_services.directory_enabled():
        ways.append("l'annuaire")
    if account_services.oidc_enabled():
        ways.append("son compte Microsoft")
    return " ou ".join(ways)


@administrator_required
@require_safe
def roles_page(request):
    return page(
        request,
        "administration/admin_roles.html",
        "users",
        "Droits de chaque rôle",
        "Ce que chaque rôle peut voir, ajouter, modifier ou supprimer. Le rôle et les réglages se choisissent dans la "
        "fiche de chaque compte.",
        role_names=roles.ROLES,
        definitions=roles.DEFINITIONS,
        sections=roles.SECTIONS,
        external_login=external_login(),
        rescue_reason=account_services.rescue_reason(),
    )
