"""Anciennes adresses de la page « Lien avec Outlook » d'un professeur (menu « Mon compte ») et de son aide.

Le lien avec Outlook (abonnement d'agenda et invitations jointes aux e-mails des professeurs) est retiré par décision
du propriétaire (version 0.7.0-rc2). Les adresses /gestion/outlook/… restent déclarées pour les favoris et les onglets
restés ouverts : elles mènent à l'agenda avec un message court. Elles n'écrivent rien : un envoi (POST) venu d'une
ancienne page ne crée, ne change ni ne coupe aucune adresse d'abonnement, et rien n'est noté au journal de sécurité.
Le jeton CSRF reste vérifié avant (intergiciel), et la connexion exigée (core.middleware.StaffAreaMiddleware).
"""

from django.contrib import messages
from django.shortcuts import redirect
from django.views.decorators.http import require_http_methods

RETIRED = "Le lien avec Outlook n'existe plus. Les rendez-vous se consultent ici, dans l'agenda."


@require_http_methods(["GET", "HEAD", "POST"])
def retired_page(request):
    """« Lien avec Outlook », « Changer d'adresse », « Couper le lien avec Outlook », « Aide Outlook pas à pas »."""
    messages.info(request, RETIRED)
    return redirect("staff:agenda")
