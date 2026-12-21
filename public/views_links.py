"""« Recevoir de nouveau mes liens » : la famille qui a perdu son e-mail redemande ses liens personnels (audit UTI-05).

La famille saisit l'adresse e-mail donnée à la réservation. Pour chaque rendez-vous à venir enregistré à cette
adresse, le lien personnel lui est renvoyé, à cette adresse seulement (core/services/family_links.py).

Ce que la page ne révèle jamais : si l'adresse est connue. Après un formulaire valide, la réponse est TOUJOURS la même
redirection vers la même page neutre, que des e-mails partent ou non, et que la limite de l'adresse soit atteinte ou
non ; la réponse est aussi rendue dans le même temps (LINKS_RESPONSE_SECONDS, comme « Mot de passe oublié » des
agents). Seuls les refus qui ne dépendent pas de l'adresse ont leur propre message : trop de demandes depuis cette
adresse IP, vérification anti-robot échouée, adresse mal écrite.

Limites (docs/securite/mesures.md) :
- par adresse IP : LINKS_IP_LIMIT demandes par heure (toutes adresses confondues), comptées avant tout le reste ;
- par adresse e-mail : LINKS_ADDRESS_LIMIT demandes par 24 heures, connue ou non (compteur sur l'empreinte de la
  forme comparée de l'adresse, sans « +… » : jamais l'adresse en clair) ; au-delà, rien ne part, sans le dire ;
- la preuve anti-robot et le champ piège du formulaire de réservation.

Protection contre les envois forgés : contrôle CSRF standard en page autonome ; dans la version intégrable (pas de
cookie dans une iframe), contrôle de l'en-tête « Origin », comme le formulaire de réservation.
"""

import hashlib
import hmac
import logging
import time

from django.conf import settings
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_http_methods, require_safe

from core import antirobot, security
from core.services import blocklist, family_links

from . import protection
from .forms import LinksRequestForm
from .views import HONEYPOT_FIELD, NOTICE_VERIFICATION, is_embed, show_message, too_many_requests, url_for

logger = logging.getLogger(__name__)

LINKS_IP_LIMIT = 10  # demandes par heure et par adresse IP
LINKS_IP_WINDOW = 60 * 60
LINKS_ADDRESS_LIMIT = 3  # demandes par 24 heures pour une même adresse e-mail (connue ou non)
LINKS_ADDRESS_WINDOW = 24 * 60 * 60
# Durée minimale de la réponse à un formulaire valide : la même que l'adresse soit connue ou non. Nulle en test (la
# suite resterait sinon plusieurs secondes à attendre) ; les tests de durée la règlent eux-mêmes.
LINKS_RESPONSE_SECONDS = 0.0 if settings.RESCO_ENV == "test" else 0.5

NOTICE_TOO_MANY = (
    "Trop de demandes",
    "Beaucoup de demandes de liens sont parties de votre connexion en peu de temps. Patientez une heure avant de "
    "réessayer.",
)


def _fingerprint_key():
    return hashlib.sha256(("resco-mes-liens:" + settings.SECRET_KEY).encode("utf-8")).digest()


def address_fingerprint(address):
    """Empreinte courte de l'adresse, forme comparée (minuscules, sans « +… ») : clé du compteur et trace au journal.

    HMAC avec une clé tirée de SECRET_KEY : qui lit le journal (base ou journal du système) ne peut pas vérifier si une
    adresse donnée a fait une demande en calculant l'empreinte de chaque adresse candidate.
    """
    canonical = blocklist.canonical_address(address) or blocklist.normalize_email(address)
    return hmac.new(_fingerprint_key(), canonical.encode("utf-8"), hashlib.sha256).hexdigest()[:24]


def _render(request, form, *, notice=None, status=200):
    form.link_errors_to_fields()
    context = {
        "form": form,
        "error_list": form.error_list() if form.is_bound else [],
        "notice": notice,
        "honeypot_field": HONEYPOT_FIELD,
        "is_embed": is_embed(request),
    }
    return render(request, "public/links_request.html", context, status=status)


def _pad_response(started, seconds):
    """Attend que `seconds` secondes se soient écoulées depuis `started` (horloge monotone)."""
    remaining = seconds - (time.monotonic() - started)
    if remaining > 0:
        time.sleep(remaining)


def _submit(request):
    post = request.POST
    if is_embed(request) and not protection.same_origin_post(request):
        protection.log_throttled(request, "public_origin_refused")
        return show_message(request, 403, "Envoi refusé", "Cette demande ne provient pas de ce service.")
    # 1. Adresse IP : compté avant tout, pour freiner aussi les essais refusés.
    if not security.allow(f"public:links:ip:{protection._ip(request)}", LINKS_IP_LIMIT, LINKS_IP_WINDOW):
        protection.log_throttled(request, "public_rate_limited", scope="liens")
        return show_message(request, 429, *NOTICE_TOO_MANY, {"Retry-After": str(LINKS_IP_WINDOW)})
    # 2. Champ piège, puis preuve anti-robot (à usage unique) : même message que le formulaire de réservation.
    if post.get(HONEYPOT_FIELD):
        protection.log_throttled(request, "public_links_robot")
        return _render(request, LinksRequestForm(), notice=NOTICE_VERIFICATION, status=400)
    if not antirobot.verify(post.get("antirobot", "")):
        protection.log_throttled(request, "public_links_robot")
        return _render(request, LinksRequestForm(initial={"email": post.get("email", "")[:254]}),
                       notice=NOTICE_VERIFICATION, status=400)
    # 3. Adresse bien écrite (le message ne dépend que de ce qui est saisi).
    form = LinksRequestForm(post)
    if not form.is_valid():
        return _render(request, form)
    # 4. À partir d'ici, tout chemin finit par la même réponse, dans le même temps.
    started = time.monotonic()
    address = form.cleaned_data["email"]
    fingerprint = address_fingerprint(address)
    if security.allow(f"public:links:to:{fingerprint}", LINKS_ADDRESS_LIMIT, LINKS_ADDRESS_WINDOW):
        try:
            family_links.send_links(address)
        except Exception:
            # Une erreur n'arrive que pour une adresse qui a des rendez-vous : une page d'erreur le révélerait. La
            # demande finit comme les autres ; l'erreur est journalisée sans l'adresse.
            logger.exception("Recevoir de nouveau mes liens : envoi impossible (empreinte %s)", fingerprint)
        # Le journal ne dit pas si des e-mails sont partis : l'historique de chaque rendez-vous le garde.
        protection.log_throttled(request, "public_links_requested", email_fp=fingerprint)
    else:
        protection.log_throttled(request, "public_links_throttled", email_fp=fingerprint)
    _pad_response(started, LINKS_RESPONSE_SECONDS)
    return redirect(url_for(request, "links_sent"))


def _links(request):
    if request.method == "POST":
        return _submit(request)
    if not protection.consult_allowed(request):
        return too_many_requests(request)
    return _render(request, LinksRequestForm())


_links_with_csrf = csrf_protect(_links)


@csrf_exempt
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def links(request):
    """Formulaire « Recevoir de nouveau mes liens » (GET) et demande (POST). Contrôle CSRF : en-tête du module."""
    if is_embed(request):
        return _links(request)
    return _links_with_csrf(request)


@never_cache
@require_safe
def links_sent(request):
    """Réponse neutre affichée après toute demande valide, quel que soit le résultat."""
    return render(request, "public/links_sent.html", {"is_embed": is_embed(request)})
