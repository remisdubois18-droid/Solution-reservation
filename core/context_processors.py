from django.conf import settings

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
    }
