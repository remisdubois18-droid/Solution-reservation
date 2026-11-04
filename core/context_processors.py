from django.conf import settings

from core import retention
from core.models import SiteSettings


def site(request):
    """Variables disponibles dans tous les gabarits."""
    if not hasattr(request, "_resco_site"):
        request._resco_site = SiteSettings.load()
    match = getattr(request, "resolver_match", None)
    return {
        "site": request._resco_site,
        "resco_env": settings.RESCO_ENV,
        "is_embed": bool(match and match.namespace == "embed"),
        # Connexion par l'annuaire LDAP activée (adresse de l'annuaire renseignée). Calculé depuis le
        # réglage, comme accounts.directory.is_enabled() : core n'importe jamais un module fonctionnel.
        "ldap_enabled": bool(settings.RESCO_LDAP_URI),
        # Connexion par le fournisseur d'identité (OIDC) activée : même règle, depuis le réglage.
        "oidc_enabled": bool(settings.RESCO_OIDC_ISSUER),
        # Âge maximal des sauvegardes (réglage de l'installation) : annoncé aux familles et dans les pages RGPD.
        "backup_days": retention.backup_days(),
    }
