"""Compteurs de connexion par adresse IP (« login-ip », « mfa-ip ») : ils freinent les échecs, pas les agents.

Constat d'audit AUT-03 : ces compteurs comptaient toutes les tentatives, réussies comprises, et s'appliquaient même avec
le cookie « appareil reconnu ». Tous les agents qui sortent par la même adresse publique (réseau de la mairie ou du
conservatoire derrière un NAT, Wi-Fi partagé) partageaient donc un seul budget, qu'un attaquant pouvait aussi épuiser.

Règles depuis la correction :
- l'essai est compté D'AVANCE (incrément atomique en base, avant toute vérification : des requêtes simultanées ne
  dépassent pas la limite), puis RENDU s'il réussit (mot de passe ou code juste) : seuls les échecs restent comptés ;
- un essai fait avec un cookie « appareil reconnu » valable pour le compte saisi n'est pas compté du tout (il a ses
  propres plafonds, accounts/devices.py) ;
- la première fois qu'une adresse dépasse la limite dans une fenêtre, l'événement « ip_limit_reached » est inscrit au
  journal de sécurité ; /sante en donne le nombre des 15 dernières minutes (core/views.py, information sans changer
  l'état).
Il n'y a volontairement ni liste d'adresses de la mairie ni filtrage par réseau : les agents se connectent de partout.
Les limites par compte (verrouillage progressif, compteur par adresse e-mail, compteur des codes par compte) ne
changent pas.
"""

from accounts import devices
from core import security

# Attribut de la requête : clés réservées pendant la requête, rendues par refund() en cas de réussite.
REQUEST_ATTRIBUTE = "_resco_ip_reservations"
LIMIT_REACHED_EVENT = "ip_limit_reached"


def _ip(request):
    return request.client_ip or "inconnue"


def reserve(request, scope, limit, window_seconds, user=None, email=None):
    """Compte d'avance un essai pour l'adresse de la requête ; vrai tant que la limite n'est pas dépassée.

    `scope` : « login » ou « mfa » (clés « login-ip:… », « mfa-ip:… »). `user` (ou, faute de compte connu,
    l'`email` saisi) : un appareil reconnu pour ce compte n'est pas compté.
    """
    if user is None and email:
        if devices.bypasses_email_limit(request, email):
            return True
    elif user is not None and devices.trusted(request, user):
        return True
    key = f"{scope}-ip:{_ip(request)}"
    start = security.window_start(window_seconds)
    count = security.hit(key, window_seconds, start=start)
    reservations = getattr(request, REQUEST_ATTRIBUTE, None)
    if reservations is None:
        reservations = {}
        setattr(request, REQUEST_ATTRIBUTE, reservations)
    # Fenêtre gardée : l'essai est rendu dans la fenêtre où il a été compté (pas dans la suivante, qui porte peut-être
    # les échecs de quelqu'un d'autre).
    reservations[key] = (window_seconds, start)
    if count == limit + 1:
        security.log_event(LIMIT_REACHED_EVENT, request, scope=scope, limit=limit, window=window_seconds)
    return count <= limit


def refund(request, scope):
    """L'essai réservé par reserve() a réussi : il est rendu (seuls les échecs restent comptés)."""
    reservations = getattr(request, REQUEST_ATTRIBUTE, None) or {}
    key = f"{scope}-ip:{_ip(request)}"
    reserved = reservations.pop(key, None)
    if reserved is not None:
        window_seconds, start = reserved
        security.unhit(key, window_seconds, start)


def login_email(request):
    """Adresse e-mail saisie sur la page de connexion, telle que find_user la lira (avant la validation du
    formulaire : le compteur s'applique aussi à un formulaire incomplet)."""
    value = request.POST.get("email", "")
    return value if isinstance(value, str) and len(value) <= 254 else ""
