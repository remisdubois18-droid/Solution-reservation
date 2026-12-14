"""Plan des adresses de Rendevo."""

from django.urls import include, path

from core import views as core_views
from core import views_outlook

urlpatterns = [
    # Parcours public : en page autonome et en version intégrable (iframe).
    path("", include(("public.urls", "public"), namespace="public")),
    path("integre/", include(("public.urls", "public"), namespace="embed")),
    # Lien personnel des familles.
    path("rendez-vous/", include(("personal.urls", "personal"), namespace="personal")),
    # Espace agents (tout est protégé par core.middleware.StaffAreaMiddleware).
    path("gestion/", include(("accounts.urls", "accounts"), namespace="accounts")),
    path("gestion/", include(("staff.urls", "staff"), namespace="staff")),
    path("gestion/administration/", include(("administration.urls", "administration"), namespace="administration")),
    path("gestion/rapports/", include(("reports.urls", "reports"), namespace="reports")),
    # Pages transverses.
    path("sante", core_views.health, name="health"),
    path("anti-robot/defi", core_views.antirobot_challenge, name="antirobot_challenge"),
    # Couleurs des professeurs en feuille de style (aucun attribut « style » dans les pages : CSP).
    path("couleurs-professeurs.css", core_views.teacher_colors_css, name="teacher_colors"),
    # Ancienne adresse d'abonnement d'agenda d'un professeur pour Outlook (lien retiré) : « introuvable » pour tout
    # jeton, gardée pour les agendas déjà abonnés (jeton toujours masqué dans les journaux).
    path("calendrier/<str:token>.ics", views_outlook.calendar_feed, name="calendar_feed"),
    path("confidentialite", core_views.privacy, name="privacy"),
    path("accessibilite", core_views.accessibility, name="accessibility"),
    path("a-propos", core_views.about, name="about"),
    path("a-propos/composants-tiers", core_views.third_party, name="third_party"),
]

handler400 = "core.views.bad_request"
handler403 = "core.views.permission_denied"
handler404 = "core.views.page_not_found"
handler500 = "core.views.server_error"
