"""Intergiciel (middleware) de la sécurité des comptes des agents.

Pose sur la réponse le cookie « appareil reconnu » (accounts/devices.py) après une connexion complète :
complete_login le signale par request.resco_completed_login, car elle n'a pas accès à la réponse.
"""

from accounts import devices


class AccountSecurityMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        user = getattr(request, "resco_completed_login", None)  # posé par complete_login
        if user is not None:
            devices.remember(request, user)
        return devices.set_cookie(request, response)
