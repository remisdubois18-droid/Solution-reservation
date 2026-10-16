"""Adresses de la connexion des agents (montées sous /gestion/).

Les noms (login, logout, password_change…) sont utilisés par les gabarits communs
et par les autres modules : ne pas les renommer. Les préfixes des pages ouvertes aux
visiteurs non connectés sont déclarés dans core.middleware.STAFF_PUBLIC_PREFIXES ;
« mot-de-passe » (changement du mot de passe) n'en fait volontairement pas partie.

Les deux pages de l'annuaire (ldap_login, ldap_activation) commencent par « connexion » :
elles sont donc publiques et soumises aux limites de nginx sans rien changer ailleurs. Elles
répondent 404 tant que la connexion par l'annuaire est désactivée (RESCO_LDAP_URI vide).
"""

from django.urls import path

from accounts import views

app_name = "accounts"
urlpatterns = [
    path("connexion", views.login_view, name="login"),
    path("deconnexion", views.logout_view, name="logout"),
    path("mot-de-passe", views.password_change, name="password_change"),
    path("double-authentification", views.mfa_verify, name="mfa_verify"),
    path("double-authentification/activation", views.mfa_setup, name="mfa_setup"),
    path("mot-de-passe-oublie", views.password_reset_request, name="password_reset_request"),
    path("mot-de-passe-oublie/envoye", views.password_reset_sent, name="password_reset_sent"),
    path("reinitialisation/<str:uidb64>/<str:token>/", views.password_reset_confirm, name="password_reset_confirm"),
    path("invitation/<str:uidb64>/<str:token>/", views.invitation, name="invitation"),
    # Connexion avec l'annuaire de la collectivité (docs/cadrage/05-connexion-annuaire.md, section 4).
    path("connexion-annuaire", views.ldap_login_view, name="ldap_login"),
    path("connexion-annuaire/activation/<str:uidb64>/<str:token>/", views.ldap_activation, name="ldap_activation"),
]
