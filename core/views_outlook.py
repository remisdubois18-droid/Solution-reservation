"""Ancienne adresse d'abonnement d'agenda d'un professeur : /calendrier/<jeton>.ics.

Le lien avec Outlook (abonnement d'agenda et invitations jointes aux e-mails des professeurs, versions 0.6.0 à
0.7.0-rc1) est retiré par décision du propriétaire (version 0.7.0-rc2) : ce n'est pas un besoin exprimé aujourd'hui.
Des agendas abonnés avant la mise à jour relisent encore leur adresse : elle répond « introuvable » (404) pour tout
jeton, avec le même texte, sans lire la base ni rien noter. Rien ne dit si le jeton a existé.

L'adresse reste déclarée (resco/urls.py, nom `calendar_feed`) pour donner cette réponse propre plutôt qu'une page
d'erreur du site. Le jeton reste masqué dans les journaux (core/logging.py, table $resco_uri_masque de
deploy/nginx/resco-http.inc) : un retour à la version précédente le rendrait de nouveau valable.
"""

from django.http import HttpResponse
from django.views.decorators.http import require_safe

NOT_FOUND_TEXT = (
    "Adresse d'agenda introuvable. Ce site ne propose plus d'abonnement d'agenda : vous pouvez retirer ce "
    "calendrier de votre agenda. Vos rendez-vous se consultent dans l'espace agents.\n"
)


@require_safe
def calendar_feed(request, token):
    response = HttpResponse(NOT_FOUND_TEXT, status=404, content_type="text/plain; charset=utf-8")
    response["Cache-Control"] = "no-store"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response
