"""« Voir comme » (version 1.2.0) : début et fin d'un aperçu de l'espace agents vu par un collègue ou par un profil.

Les règles sont dans core/preview.py. On lance l'aperçu depuis la fiche d'un compte (champ « compte ») ou depuis la
page Profils (champ « profil ») ; on y met fin par le bouton « Revenir à mon compte » du bandeau.
"""

from django.contrib import messages
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_POST

from administration.common import return_url
from administration.decorators import administrator_required
from core import preview
from core.models import Profile, StaffUser


@administrator_required
@require_POST
def preview_start(request):
    back = return_url(request, reverse("administration:roles"))
    if preview.active(request):
        preview.end(request, "manual")  # un seul aperçu à la fois
    account = profile = None
    if request.POST.get("compte"):
        account = StaffUser.objects.select_related("profile").filter(pk=_number(request.POST["compte"])).first()
        if account is None:
            messages.error(request, "Ce compte n'existe plus\u00a0: l'aperçu n'est pas possible.")
            return redirect(back)
    else:
        profile = Profile.objects.filter(code=request.POST.get("profil", "")).first()
        if profile is None:
            messages.error(request, "Ce profil n'existe plus\u00a0: l'aperçu n'est pas possible.")
            return redirect(back)
    try:
        preview.start(request, account=account, profile=profile, back=back)
    except preview.TargetRefused as refusal:
        messages.error(request, refusal.message)
        return redirect(back)
    return redirect("staff:home")


@require_POST
def preview_end(request):
    """« Revenir à mon compte » : toujours au nom de l'administrateur (l'intergiciel ne remplace pas le compte ici).
    Ouverte à tout agent connecté : sans aperçu en cours, elle ne fait que renvoyer à l'accueil."""
    state = preview.end(request, "manual")
    if state is None:
        return redirect("staff:home")
    messages.success(request, "Aperçu terminé\u00a0: vous voyez de nouveau l'outil avec votre compte.")
    back = state.get("back", "") if isinstance(state, dict) else ""
    return redirect(return_url(request, reverse("administration:roles"), source=back))


def _number(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0
