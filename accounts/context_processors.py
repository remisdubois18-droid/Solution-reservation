"""Variables des gabarits propres aux comptes des agents."""

from accounts import recovery


def pending_recovery_codes(request):
    """Codes de secours tout juste générés à l'activation de la double authentification, à montrer UNE fois.

    `pending_recovery_codes` est une fonction : le gabarit ne l'appelle (et ne retire les codes de la session)
    que s'il l'affiche vraiment (resco/staff_base.html, accounts/_pending_recovery_codes.html). Une page qui ne
    l'utilise pas (fragment chargé par un script, page publique) ne les consomme donc pas.
    """
    if not hasattr(request, "session"):
        return {}

    def codes():
        return recovery.pop_pending(request) if recovery.has_pending(request) else None

    return {"pending_recovery_codes": codes}
