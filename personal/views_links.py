"""« Recevoir de nouveau mes liens » : une famille qui a perdu son e-mail reçoit de nouveau ses liens.

GET /rendez-vous/mes-liens/ affiche le formulaire (adresse e-mail, anti-robot invisible, champ piège). POST :
1. champ piège ou preuve anti-robot absente : formulaire réaffiché avec un message (rien ne dépend de l'adresse) ;
2. adresse mal écrite : message d'erreur (rien ne dépend non plus de l'adresse : seule sa forme est vérifiée) ;
3. limite par adresse IP dépassée : page « Trop de tentatives » ;
4. sinon, la demande est enregistrée (core/services/link_resend.request_links : une empreinte de l'adresse dans une
   file, ou rien si la limite par adresse est atteinte) et la famille est redirigée vers /rendez-vous/mes-liens/envoye/,
   page au texte TOUJOURS identique, qui ne dit pas si l'adresse est connue.

La vue ne lit aucun rendez-vous : le travail est le même pour une adresse connue ou inconnue, donc le temps de
réponse aussi. Les rendez-vous sont cherchés et les e-mails mis en file par la tâche planifiée (chaque minute).
L'adresse saisie n'est écrite nulle part (ni journal, ni session, ni adresse de la page suivante).
"""

from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_safe

from core import antirobot, security
from core.services import link_resend
from personal.forms import LinkRequestForm
from personal.views import private_page, too_many_attempts

# Nom du champ piège : invisible pour les familles, rempli par les robots (même nom que la réservation en ligne).
HONEYPOT_FIELD = "site_web"
# Lignes de journal de sécurité par adresse IP, par type et par fenêtre de 10 minutes (un robot ne remplit pas le
# journal).
LOG_LIMIT = 3
LOG_WINDOW = 10 * 60

VERIFICATION_NOTICE = (
    "La vérification automatique n'a pas abouti. Patientez quelques secondes, puis envoyez de nouveau le formulaire."
)


def _log_refusal(request, kind):
    """Trace d'un refus, au plus LOG_LIMIT lignes par adresse IP et par fenêtre (jamais l'adresse e-mail)."""
    if not security.allow(f"personal-links-log:{kind}:{request.client_ip}", LOG_LIMIT, LOG_WINDOW):
        return
    if kind == "robot":
        security.log_event("personal_links_robot", request)
    else:
        security.log_event("personal_links_address_limited", request)


def _render_form(request, form, notice="", status=200):
    context = {"form": form, "notice": notice, "honeypot_field": HONEYPOT_FIELD}
    return render(request, "personal/resend_links.html", context, status=status)


@private_page
@require_http_methods(["GET", "HEAD", "POST"])
def resend_links(request):
    """Formulaire « Recevoir de nouveau mes liens »."""
    if request.method != "POST":
        return _render_form(request, LinkRequestForm())
    post = request.POST
    form = LinkRequestForm(post)
    if post.get(HONEYPOT_FIELD):
        _log_refusal(request, "robot")
        unchecked = LinkRequestForm(initial={"email": post.get("email", "")})
        return _render_form(request, unchecked, VERIFICATION_NOTICE, 400)
    if not form.is_valid():
        return _render_form(request, form, status=400)
    if not antirobot.verify(post.get("antirobot", "")):
        _log_refusal(request, "robot")
        return _render_form(request, form, VERIFICATION_NOTICE, 400)
    if not link_resend.ip_allowed(request):
        return too_many_attempts(request)  # page « Trop de tentatives », une trace par fenêtre
    if not link_resend.request_links(form.cleaned_data["email"]):
        _log_refusal(request, "address")
    return redirect("personal:links_sent")


@private_page
@require_safe
def links_sent(request):
    """Réponse neutre, la même pour toute adresse (connue, inconnue, limite atteinte)."""
    return render(request, "personal/links_sent.html")
