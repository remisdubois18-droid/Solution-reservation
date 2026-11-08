"""Page « Personnaliser mon agenda » : chaque agent règle l'affichage de SON agenda (staff/affichage.py).

- Ouverte à tous les agents (lecteur, professeur, gestionnaire, administrateur) : chacun voit l'agenda, chacun peut
  régler son affichage. Les réglages sont toujours ceux de request.user : aucune adresse ne désigne un autre compte,
  rien ne permet donc de lire ni de modifier les réglages d'un collègue.
- Modifications en POST seulement (jeton CSRF), limitées comme les autres actions des agents (too_many_actions),
  notées au journal de sécurité (« staff_agenda_display_saved », « staff_agenda_display_reset ») sans le détail des
  réglages (de simples préférences d'affichage).
- « Revenir à l'affichage d'origine » supprime la ligne de l'agent : l'agenda retrouve exactement son affichage
  d'origine. Un clic par erreur effacerait jusqu'à dix couleurs et tous les choix, sans retour possible : l'adresse
  montre d'abord une page de confirmation (GET), qui marche sans script ; seul son POST efface.
- Un agent qui ne voit qu'un agenda (professeur limité au sien…) ne se voit pas proposer « Nom du professeur, quand
  plusieurs agendas sont affichés ensemble » : ce cas ne se produit jamais pour lui. Sa valeur enregistrée est gardée.
- Couleurs de statut changées alors que l'agent garde « La couleur de chaque professeur » : enregistrées, mais
  invisibles dans l'agenda ; un message le dit après l'enregistrement (le script de la page, lui, coche « Une couleur
  par statut du rendez-vous » dès qu'une couleur de statut change).
- Feuille de style du compte (agenda_display_css) : les couleurs choisies, en variables CSS calculées à partir de
  couleurs revérifiées ; servie à l'agent connecté seulement (sous /gestion/), jamais gardée en cache.
"""

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import urlencode
from django.views.decorators.http import require_http_methods, require_safe

from core import security
from core.models import AgendaDisplay
from staff import affichage
from staff.common import next_url_of, permissions_of, too_many_actions
from staff.forms import AgendaDisplayForm

SAVED_MESSAGE = "Votre affichage de l'agenda est enregistré."
RESET_MESSAGE = "Votre agenda a retrouvé son affichage d'origine."
ALREADY_ORIGIN_MESSAGE = "Votre agenda a déjà son affichage d'origine."
UNSEEN_STATUS_COLORS_MESSAGE = (
    "Les couleurs des statuts sont enregistrées, mais votre agenda garde la couleur de chaque professeur. Pour les "
    "voir, choisissez «\u00a0Une couleur par statut du rendez-vous\u00a0» dans «\u00a0Personnaliser mon agenda\u00a0»."
)


def _with_next(name, next_url):
    """Adresse d'une page de « Personnaliser mon agenda », avec l'adresse de retour à l'agenda s'il y en a une."""
    url = reverse(name)
    return f"{url}?{urlencode({'next': next_url})}" if next_url else url


@require_http_methods(["GET", "HEAD", "POST"])
def agenda_display(request):
    """GET : le formulaire, rempli avec les réglages de l'agent (ou ceux d'origine). POST : enregistrement."""
    settings = affichage.settings_of(request.user)
    next_url = next_url_of(request)
    # Plusieurs agendas possibles (« Tous les professeurs ») : sinon, pas de case « Nom du professeur ».
    several_agendas = len(permissions_of(request).visible) > 1
    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        form = AgendaDisplayForm(request.POST, several_agendas=several_agendas)
        if form.is_valid():
            unseen = form.unseen_status_colors(settings)
            AgendaDisplay.objects.update_or_create(user=request.user, defaults=form.values())
            security.log_event("staff_agenda_display_saved", request, user=request.user)
            messages.success(request, SAVED_MESSAGE)
            if unseen:
                messages.info(request, UNSEEN_STATUS_COLORS_MESSAGE)
            # Retour à l'agenda d'où l'agent venait (il y voit tout de suite le résultat), sinon à cette page.
            return redirect(next_url or reverse("staff:agenda_display"))
    else:
        form = AgendaDisplayForm(
            initial=AgendaDisplayForm.initial_from(settings or AgendaDisplay()), several_agendas=several_agendas
        )
    context = {
        "nav_section": "agenda",
        "form": form,
        "error_list": form.error_list() if form.is_bound else [],
        "saved": settings is not None,
        "several_agendas": several_agendas,
        "hours_help_id": AgendaDisplayForm.HOURS_HELP_ID,
        "content_help_id": AgendaDisplayForm.CONTENT_HELP_ID,
        "status_colors_help_id": AgendaDisplayForm.STATUS_COLORS_HELP_ID,
        "reset_url": _with_next("staff:agenda_display_reset", next_url),
        "next_url": next_url,
        "back_url": next_url or reverse("staff:agenda"),
        "status_fields": form.color_fields(affichage.AGENDA_STATUS_KINDS),
        "other_kinds": [
            (form[f"own_{kind}"], form[f"color_{kind}"], affichage.OTHER_LABELS[kind])
            for kind in affichage.AGENDA_OTHER_KINDS
        ],
    }
    return render(request, "staff/agenda_display.html", context)


@require_http_methods(["GET", "HEAD", "POST"])
def agenda_display_reset(request):
    """« Revenir à l'affichage d'origine » : page de confirmation (GET), puis suppression des réglages (POST)."""
    next_url = next_url_of(request)
    if request.method != "POST":
        context = {
            "nav_section": "agenda",
            "saved": affichage.settings_of(request.user) is not None,
            "next_url": next_url,
            "back_url": _with_next("staff:agenda_display", next_url),
        }
        return render(request, "staff/agenda_display_reset.html", context)
    limited = too_many_actions(request)
    if limited:
        return limited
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
