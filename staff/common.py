"""Outils communs aux vues de l'espace agents (droits, rendez-vous visibles, limitation de débit, retour).

Principes (à lire avant de modifier) :

1. Les pages sous /gestion/ ne sont accessibles qu'aux agents connectés avec la
   double authentification : c'est core.middleware.StaffAreaMiddleware qui le garantit.
2. Chaque vue vérifie ENSUITE les droits de l'agent avec core.permissions (jamais
   avec du JavaScript ni un simple masquage dans le gabarit) :
   - un rendez-vous hors du périmètre de l'agent est « introuvable » (404) ;
   - un rendez-vous visible mais en lecture seule refuse toute action (403).
3. Les requêtes sont toujours restreintes aux professeurs visibles de l'agent.
4. Toute modification passe par core.services.booking : transaction, contrôle de
   version (pas d'écrasement silencieux), historique et e-mails y sont déjà gérés.
5. Les gabarits ne reçoivent pas les objets Booking mais des BookingRow
   (staff/display.py) qui ne contiennent les coordonnées que si l'agent y a droit.
6. Une action ne s'exécute qu'en POST (avec le jeton CSRF de Django). Un GET ne
   fait qu'afficher la page de confirmation ou le formulaire.
"""

from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse

from core import security
from core.models import Booking, Teacher
from core.permissions import PermissionSnapshot
from staff.links import safe_next_url, url_with_query

# Limitation de débit des actions, par agent et par fenêtre de 10 minutes : un compte détourné
# ne peut ni annuler en masse ni utiliser l'application pour envoyer des milliers d'e-mails.
RATE_WINDOW_SECONDS = 600
# « bulk » : annulations en masse (chacune peut porter sur des centaines de rendez-vous ; plafonds horaires de
# rendez-vous annulés et d'e-mails aux familles en plus, voir staff/bulk.py).
LIMITS = {"write": 120, "create": 30, "bulk": 10}

VERSION_MESSAGE = (
    "Ce rendez-vous a été modifié entre-temps (par un collègue ou par la famille). "
    "Voici sa version à jour\u00a0: vérifiez-la avant de recommencer. Rien n'a été écrasé."
)
STALE_PAGE_MESSAGE = (
    "Cette page n'est plus à jour. Voici la version actuelle du rendez-vous\u00a0: rien n'a été modifié."
)
ANONYMIZED_MESSAGE = (
    "Les données de ce rendez-vous ont été effacées (durée de conservation)\u00a0: il n'est plus modifiable."
)

# ---------------------------------------------------------------------------
# Outils communs
# ---------------------------------------------------------------------------


def permissions_of(request):
    """Droits de l'agent, calculés UNE SEULE FOIS par requête (évite des requêtes répétées)."""
    if not hasattr(request, "staff_permissions"):
        request.staff_permissions = PermissionSnapshot(request.user)
    return request.staff_permissions


def visible_teachers(request):
    """Professeurs que l'agent peut consulter (jamais les autres, même dans un filtre)."""
    return list(Teacher.objects.filter(pk__in=permissions_of(request).visible))


def managed_teachers(request, kind="booking"):
    """Professeurs dont l'agent gère les rendez-vous (`kind` « booking »), ou, pour un autre élément de l'agenda
    (créneau, fermeture, créneau personnel), ceux dont il modifie les disponibilités (version 1.2.0)."""
    return list(Teacher.objects.filter(pk__in=permissions_of(request).kind_teachers(kind)))


def message_page(request, status, title, text, nav_section="agenda"):
    """Page d'explication avec un code d'erreur HTTP (403 : droits insuffisants, 429 : trop d'actions)."""
    context = {"title": title, "text": text, "nav_section": nav_section}
    return render(request, "staff/message.html", context, status=status)


def get_visible_booking(request, pk):
    """Rendez-vous demandé, s'il est dans le périmètre de l'agent ; sinon 404.

    On répond 404 (et non 403) pour ne pas révéler l'existence d'un rendez-vous
    que l'agent n'a pas le droit de voir.
    """
    snapshot = permissions_of(request)
    booking = (
        Booking.objects.select_related("teacher", "category").filter(pk=pk, teacher_id__in=snapshot.visible).first()
    )
    if booking is None:
        if Booking.objects.filter(pk=pk).exists():
            security.log_event("staff_booking_refused", request, user=request.user, booking=pk)
        raise Http404("Rendez-vous introuvable.")
    return booking


def refuse_unless_manager(request, booking, action):
    """Renvoie la page 403 si l'agent ne gère pas ce rendez-vous ; sinon None."""
    if permissions_of(request).can_manage(booking):
        return None
    security.log_event("staff_action_refused", request, user=request.user, booking=booking.pk, action=action)
    return message_page(
        request,
        403,
        "Lecture seule",
        f"Ce rendez-vous est géré par {booking.teacher.display_name}. "
        "Vous pouvez le consulter, mais vous n'avez pas le droit de le modifier.",
    )


def too_many_actions(request, scope="write"):
    """Page 429 si l'agent a fait trop d'actions en peu de temps ; sinon None.

    `scope` : "write" pour toutes les actions, "create" pour la saisie de rendez-vous (limite plus basse).
    """
    if security.allow(f"staff-{scope}:{request.user.pk}", LIMITS[scope], RATE_WINDOW_SECONDS):
        return None
    security.log_event("staff_rate_limited", request, user=request.user, scope=scope)
    response = message_page(
        request,
        429,
        "Trop d'actions en peu de temps",
        "Par sécurité, le nombre d'actions est limité. Patientez quelques minutes avant de recommencer.",
    )
    response["Retry-After"] = str(RATE_WINDOW_SECONDS)
    return response


def next_url_of(request):
    """Adresse de retour validée, lue dans l'adresse (GET) ou dans le formulaire (POST)."""
    value = request.POST.get("next") if request.method == "POST" else request.GET.get("next")
    return safe_next_url(request, value)


def nav_section_for(next_url):
    """Rubrique du menu à surligner : « Réservations » si l'agent vient de la liste, sinon « Agenda »."""
    return "bookings" if next_url.startswith(reverse("staff:bookings")) else "agenda"


def finish(request, booking_id, next_url):
    """Redirection après une action : retour à l'endroit d'où l'agent venait, sinon le détail."""
    return redirect(next_url or reverse("staff:booking_detail", args=[booking_id]))


def detail_url(booking_id, next_url=""):
    return url_with_query("staff:booking_detail", booking_id, next=next_url)


def log_action(request, kind, booking_id, **detail):
    security.log_event(kind, request, user=request.user, booking=booking_id, **detail)


def booking_header(booking, now):
    """Résumé du rendez-vous, sans coordonnées, pour l'en-tête des pages d'action."""
    return {
        "student_name": booking.student_name,
        "teacher_name": booking.teacher.display_name,
        "starts_at": booking.starts_at,
        "ends_at": booking.ends_at,
        "duration": booking.duration,
        "status_label": booking.display_status(now),
        "status_key": booking.status_key(now),
    }
