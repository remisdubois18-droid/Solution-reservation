"""Page « Mes sessions » de l'agent connecté : sessions ouvertes (date, appareil approximatif, adresse masquée) et
fermeture des autres sessions. Règles et limite de sessions simultanées : accounts/sessions.py."""

from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from accounts import sessions
from accounts.views import PAGE_METHODS, agent_required

CLOSED_ONE_MESSAGE = "La session a été fermée : l'appareil concerné devra se reconnecter."
CLOSED_OTHERS_MESSAGE = "Vos autres sessions ont été fermées ({count})."
NOTHING_CLOSED_MESSAGE = "Cette session était déjà fermée."
NO_OTHER_MESSAGE = "Vous n'avez aucune autre session ouverte."


@never_cache
@require_http_methods(PAGE_METHODS)
@agent_required
def my_sessions(request):
    """GET : liste des sessions ouvertes de l'agent. POST : fermer une session (« session » = son numéro) ou toutes
    les autres (« toutes »). La session en cours n'est pas fermée ici : bouton « Se déconnecter »."""
    user = request.user
    if request.method == "POST":
        if request.POST.get("toutes"):
            count = sessions.close_other_sessions(request, user)
            if count:
                messages.success(request, CLOSED_OTHERS_MESSAGE.format(count=count))
            else:
                messages.info(request, NO_OTHER_MESSAGE)
        else:
            entry_id = request.POST.get("session", "")
            # Chiffres ASCII seulement (« ² » passe isdigit() mais pas int()), longueur bornée.
            valid = entry_id.isascii() and entry_id.isdigit() and len(entry_id) <= 18
            closed = valid and sessions.close_session(request, user, int(entry_id))
            if closed:
                messages.success(request, CLOSED_ONE_MESSAGE)
            else:
                messages.info(request, NOTHING_CLOSED_MESSAGE)
        return redirect("accounts:my_sessions")

    current_key = request.session.session_key
    entries = sessions.open_sessions(user)
    for entry in entries:
        entry.is_current = entry.session_key == current_key
    return render(
        request,
        "accounts/my_sessions.html",
        {
            "entries": entries,
            "limit": sessions.max_sessions(),
            "has_others": any(not entry.is_current for entry in entries),
        },
    )
