"""Adresses du lien personnel des familles (montées sous /rendez-vous/).

Attention à l'ordre : l'adresse « <jeton>/ » accepte n'importe quel texte, elle
doit donc rester la dernière pour ne pas masquer les autres pages.
"""

from django.urls import path

from personal import views, views_confirmation, views_links, views_priority, views_privacy

app_name = "personal"
urlpatterns = [
    path("", views.home, name="home"),
    path("deplacer/", views.move, name="move"),
    path("deplacer/confirmer/", views.move_confirm, name="move_confirm"),
    path("annuler/", views.cancel, name="cancel"),
    path("annule/", views.cancelled, name="cancelled"),
    # Confirmation par e-mail d'une réservation en ligne (formulaire POST de la page « Mon rendez-vous »).
    path("confirmer/", views_confirmation.confirm, name="confirm"),
    # Réserver de nouveau le même créneau après le délai de confirmation dépassé (formulaire POST, sans ressaisie).
    # Chemin court exprès : 20 caractères ou plus après /rendez-vous/ seraient pris pour un jeton (journaux, nginx).
    path("reserver/", views_confirmation.rebook, name="rebook"),
    # Rendez-vous remplacé par un élève prioritaire (ou demande prioritaire non aboutie) : autre créneau chez le même
    # professeur, sans rien ressaisir. Chemin court, comme « reserver/ ».
    path("autre-creneau/", views_priority.choose, name="choose"),
    # Demande de la famille sur ses données personnelles (copie, correction, effacement). Chemin court, comme
    # « reserver/ ».
    path("mes-donnees/", views_privacy.privacy_request, name="privacy_request"),
    # « Recevoir de nouveau mes liens » (audit UTI-05) : accessible sans lien ouvert. Chemins courts, comme
    # « reserver/ ».
    path("mes-liens/", views_links.resend_links, name="resend_links"),
    path("mes-liens/envoye/", views_links.links_sent, name="links_sent"),
    # Adresse envoyée par e-mail (core.services.tokens.link_url) : ne modifie rien, redirige vers « home ».
    path("<str:token>/", views.open_link, name="open"),
]
