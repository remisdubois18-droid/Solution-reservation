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
- « Enregistrer » ramène toujours à l'agenda, où l'agent voit le résultat : celui d'où il venait (`next`), sinon son
  agenda (page ouverte depuis le menu « Mon compte »). Le guide du professeur le promet.
- Couleurs de statut changées alors que l'agent garde « La couleur de chaque professeur » : enregistrées, mais
  invisibles dans l'agenda ; un message le dit après l'enregistrement (le script de la page, lui, coche « Une couleur
  par statut du rendez-vous » dès qu'une couleur de statut change, et l'annonce aux lecteurs d'écran).
- Couleur choisie pour une autre case (créneau libre…) sans « Utiliser ma couleur » : non gardée (apparence
  d'origine) ; un message le dit après l'enregistrement (AgendaDisplayForm.unused_other_colors). Le script coche la
  case dès qu'une couleur est choisie : ce cas n'arrive que sans script, ou si l'agent l'a décochée ensuite.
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
from core.models import AgendaCategoryColor, AgendaDisplay
from core.services import categories
from staff import affichage
from staff.categories import tints_url
from staff.common import next_url_of, permissions_of, too_many_actions
from staff.forms import AgendaDisplayForm

SAVED_MESSAGE = "Votre affichage de l'agenda est enregistré."
RESET_MESSAGE = "Votre agenda a retrouvé son affichage d'origine."
ALREADY_ORIGIN_MESSAGE = "Votre agenda a déjà son affichage d'origine."
UNSEEN_STATUS_COLORS_MESSAGE = (
    "Les couleurs des statuts sont enregistrées, mais votre agenda garde la couleur de chaque professeur. Pour les "
    "voir, choisissez «\u00a0Une couleur par statut du rendez-vous\u00a0» dans «\u00a0Personnaliser mon agenda\u00a0»."
)


def unused_colors_message(labels):
    """Couleurs choisies pour d'autres cases sans «\u00a0Utiliser ma couleur\u00a0» : non gardées, et la page le dit."""
    names = [f"«\u00a0{label}\u00a0»" for label in labels]
    if len(names) == 1:
        start = f"La couleur choisie pour {names[0]} n'est pas utilisée"
        rest = "cette case garde son apparence d'origine"
    else:
        start = f"Les couleurs choisies pour {', '.join(names[:-1])} et {names[-1]} ne sont pas utilisées"
        rest = "ces cases gardent leur apparence d'origine"
    return (
        f"{start}, parce que «\u00a0Utiliser ma couleur\u00a0» n'était pas cochée\u00a0: {rest}. Pour utiliser une "
        "couleur, cochez «\u00a0Utiliser ma couleur\u00a0» dans «\u00a0Personnaliser mon agenda\u00a0», puis "
        "choisissez la couleur."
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
    # Catégories que l'agent peut rencontrer dans son agenda, et les couleurs qu'il leur a déjà données.
    category_list = categories.visible_to(request.user)
    category_colors = categories.agent_colors(request.user)
    # Son des rappels : seulement pour un agent qui peut en choisir (il gère un agenda).
    reminders = bool(permissions_of(request).organizes)
    form_options = {
        "several_agendas": several_agendas,
        "reminders": reminders,
        "category_list": category_list,
        "category_colors": category_colors,
    }
    if request.method == "POST":
        limited = too_many_actions(request)
        if limited:
            return limited
        form = AgendaDisplayForm(request.POST, **form_options)
        if form.is_valid():
            unseen = form.unseen_status_colors(settings)
            unused = form.unused_other_colors(settings)
            AgendaDisplay.objects.update_or_create(user=request.user, defaults=form.values())
            categories.save_agent_colors(
                request.user, form.category_colors(), [category.pk for category in category_list]
            )
            security.log_event("staff_agenda_display_saved", request, user=request.user)
            messages.success(request, SAVED_MESSAGE)
            if unseen:
                messages.info(request, UNSEEN_STATUS_COLORS_MESSAGE)
            if unused:
                messages.info(request, unused_colors_message(unused))
            # Retour à l'agenda, où l'agent voit tout de suite le résultat : celui d'où il venait (même semaine, même
            # professeur), sinon son agenda (page ouverte depuis le menu « Mon compte »).
            return redirect(next_url or reverse("staff:agenda"))
    else:
        form = AgendaDisplayForm(initial=AgendaDisplayForm.initial_from(settings or AgendaDisplay()), **form_options)
    context = {
        "nav_section": "agenda",
        "form": form,
        "error_list": form.error_list() if form.is_bound else [],
        "saved": settings is not None or bool(category_colors),
        "several_agendas": several_agendas,
        "reminders": reminders,
        "category_groups": form.category_groups(),
        "tints_url": tints_url(category.color for category in category_list),
        "hours_help_id": AgendaDisplayForm.HOURS_HELP_ID,
        "content_help_id": AgendaDisplayForm.CONTENT_HELP_ID,
        "status_colors_help_id": AgendaDisplayForm.STATUS_COLORS_HELP_ID,
        "other_colors_help_id": AgendaDisplayForm.OTHER_COLORS_HELP_ID,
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
            "saved": affichage.settings_of(request.user) is not None or bool(categories.agent_colors(request.user)),
            "next_url": next_url,
            "back_url": _with_next("staff:agenda_display", next_url),
        }
        return render(request, "staff/agenda_display_reset.html", context)
    limited = too_many_actions(request)
    if limited:
        return limited
    deleted, _ = AgendaDisplay.objects.filter(user=request.user).delete()
    # Couleurs des catégories choisies par l'agent pour lui seul : effacées aussi (couleurs communes).
    deleted += AgendaCategoryColor.objects.filter(user=request.user).delete()[0]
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
