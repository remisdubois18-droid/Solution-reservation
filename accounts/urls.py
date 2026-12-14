"""Adresses de la connexion des agents (montées sous /gestion/).

Les noms (login, logout, password_change…) sont utilisés par les gabarits communs
et par les autres modules : ne pas les renommer. Les préfixes des pages ouvertes aux
visiteurs non connectés sont déclarés dans core.middleware.STAFF_PUBLIC_PREFIXES ;
« mot-de-passe » (changement du mot de passe) n'en fait volontairement pas partie.

Les adresses de l'annuaire (ldap_activation, et les anciennes ldap_login et ldap_recovery renvoyées vers la page
de connexion commune) commencent par « connexion » : elles sont donc publiques et soumises aux limites de nginx
sans rien changer ailleurs. Elles répondent 404 tant que la connexion par l'annuaire est désactivée.
Les trois pages du compte Microsoft (oidc_login, oidc_callback, oidc_activation, accounts/views_oidc.py) suivent
la même règle, avec RESCO_OIDC_ISSUER.
"""

from django.urls import path

from accounts import views, views_oidc, views_security, views_sessions

app_name = "accounts"
urlpatterns = [
    path("connexion", views.login_view, name="login"),
    path("deconnexion", views.logout_view, name="logout"),
    path("mot-de-passe", views.password_change, name="password_change"),
    path("double-authentification", views.mfa_verify, name="mfa_verify"),
    path("double-authentification/activation", views.mfa_setup, name="mfa_setup"),
    # Codes de secours (accounts/recovery.py). « double-authentification/… » est une page publique (étape 2 de la
    # connexion) ; « codes-de-secours » ne l'est pas : réservée aux agents connectés.
    path("double-authentification/secours", views_security.mfa_recovery, name="mfa_recovery"),
    path("codes-de-secours", views_security.recovery_codes, name="recovery_codes"),
    # Changer de téléphone (ou en ajouter un second) : agent connecté seulement, comme « codes-de-secours ».
    path("mon-telephone", views_security.mfa_change_phone, name="mfa_change_phone"),
    # Sessions ouvertes de l'agent connecté (accounts/sessions.py) : réservée aux agents connectés.
    path("mes-sessions", views_sessions.my_sessions, name="my_sessions"),
    # Avertissement avant la déconnexion pour inactivité (resco/js/session.js) : état (sans prolonger), prolongation.
    path("session/etat", views_sessions.session_status, name="session_status"),
    path("session/prolonger", views_sessions.session_extend, name="session_extend"),
    path("mot-de-passe-oublie", views.password_reset_request, name="password_reset_request"),
    path("mot-de-passe-oublie/envoye", views.password_reset_sent, name="password_reset_sent"),
    path("reinitialisation/<str:uidb64>/<str:token>/", views.password_reset_confirm, name="password_reset_confirm"),
    path(
        "reinitialisation/<str:uidb64>/<str:token>/annuler/",
        views.password_reset_cancel,
        name="password_reset_cancel",
    ),
    path("invitation/<str:uidb64>/<str:token>/", views.invitation, name="invitation"),
    # Enregistrement du téléphone d'un compte local par un lien reçu par e-mail (mot de passe exigé). Sous
    # « invitation/ » : page publique, jeton masqué dans les journaux (core/logging.py et nginx) sans autre réglage.
    path("invitation/<str:uidb64>/<str:token>/telephone/", views.mfa_activation, name="mfa_activation"),
    # Connexion avec l'annuaire de la collectivité (docs/cadrage/05-connexion-annuaire.md, section 4).
    path("connexion-annuaire", views.ldap_login_view, name="ldap_login"),
    path("connexion-annuaire/secours", views.ldap_recovery_login_view, name="ldap_recovery"),
    path("connexion-annuaire/activation/<str:uidb64>/<str:token>/", views.ldap_activation, name="ldap_activation"),
    # Connexion avec le compte Microsoft de la collectivité (OIDC, docs/cadrage/06-connexion-oidc.md). Mêmes règles :
    # préfixe « connexion » (pages publiques, limites nginx), 404 tant que RESCO_OIDC_ISSUER est vide.
    path("connexion-oidc", views_oidc.oidc_login, name="oidc_login"),
    path("connexion-oidc/retour", views_oidc.oidc_callback, name="oidc_callback"),
    path("connexion-oidc/activation/<str:uidb64>/<str:token>/", views_oidc.oidc_activation, name="oidc_activation"),
]
