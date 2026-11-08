"""Page « Personnaliser mon agenda » : chaque agent règle l'affichage de SON agenda (staff/affichage.py).

- Ouverte à tous les agents (lecteur, professeur, gestionnaire, administrateur) : chacun voit l'agenda, chacun peut
  régler son affichage. Les réglages sont toujours ceux de request.user : aucune adresse ne désigne un autre compte,
  rien ne permet donc de lire ni de modifier les réglages d'un collègue.
- Modifications en POST seulement (jeton CSRF), limitées comme les autres actions des agents (too_many_actions),
  notées au journal de sécurité (« staff_agenda_display_saved », « staff_agenda_display_reset ») sans le détail des
  réglages (de simples préférences d'affichage).
- « Revenir à l'affichage d'origine » supprime la ligne de l'agent : l'agenda retrouve exactement son affichage
  d'origine.
- Feuille de style du compte (agenda_display_css) : les couleurs choisies, en variables CSS calculées à partir de
  couleurs revérifiées ; servie à l'agent connecté seulement (sous /gestion/), jamais gardée en cache.
"""

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from core import security
from core.models import AgendaDisplay
from staff import affichage
from staff.common import next_url_of, too_many_actions
from staff.forms import AgendaDisplayForm

SAVED_MESSAGE = "Votre affichage de l'agenda est enregistré."
RESET_MESSAGE = "Votre agenda a retrouvé son affichage d'origine."
ALREADY_ORIGIN_MESSAGE = "Votre agenda a déjà son affichage d'origine."


@require_http_methods(["GET", "HEAD", "POST"])
def agenda_display(request):
    """GET : le formulaire, rempli avec les réglages de l'agent (ou ceux d'origine). POST : enregistrement."""
    settings = affichage.settings_of(request.user)
    next_url = next_url_of(request)
    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        form = AgendaDisplayForm(request.POST)
        if form.is_valid():
            AgendaDisplay.objects.update_or_create(user=request.user, defaults=form.values())
            security.log_event("staff_agenda_display_saved", request, user=request.user)
            messages.success(request, SAVED_MESSAGE)
            # Retour à l'agenda d'où l'agent venait (il y voit tout de suite le résultat), sinon à cette page.
            return redirect(next_url or reverse("staff:agenda_display"))
    else:
        form = AgendaDisplayForm(initial=AgendaDisplayForm.initial_from(settings or AgendaDisplay()))
    context = {
        "nav_section": "agenda",
        "form": form,
        "error_list": form.error_list() if form.is_bound else [],
        "saved": settings is not None,
        "next_url": next_url,
        "back_url": next_url or reverse("staff:agenda"),
        "status_fields": form.color_fields(affichage.AGENDA_STATUS_KINDS),
        "other_kinds": [
            (form[f"own_{kind}"], form[f"color_{kind}"], affichage.OTHER_LABELS[kind])
            for kind in affichage.AGENDA_OTHER_KINDS
        ],
    }
    return render(request, "staff/agenda_display.html", context)


@require_POST
def agenda_display_reset(request):
    """« Revenir à l'affichage d'origine » : supprime les réglages de l'agent."""
    limited = too_many_actions(request)
    if limited:
        return limited
    next_url = next_url_of(request)
    deleted, _ = AgendaDisplay.objects.filter(user=request.user).delete()
    if deleted:
        security.log_event("staff_agenda_display_reset", request, user=request.user)
        messages.success(request, RESET_MESSAGE)
    else:
        messages.info(request, ALREADY_ORIGIN_MESSAGE)
    return redirect(next_url or reverse("staff:agenda_display"))


@require_safe
def agenda_display_css(request):
    """Feuille de style des couleurs choisies par l'agent connecté (staff.affichage.AgendaLook.stylesheet).

    Comme toute réponse de /gestion/, elle n'est gardée nulle part (« no-store », posé par
    core.middleware.StaffAreaMiddleware) : la même adresse sert un contenu différent à chaque agent. Elle ne pèse que
    quelques centaines d'octets. L'adresse posée par l'agenda porte quand même la version du contenu (« ?v=… »).
    """
    look = affichage.look_for(request.user)
    response = HttpResponse(look.stylesheet(), content_type="text/css; charset=utf-8")
    response["Vary"] = "Cookie"
    return response
