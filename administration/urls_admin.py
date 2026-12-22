"""Adresses de l'administration (comptes, professeurs, listes, paramètres, e-mails, journaux).

Toutes sont préfixées par /gestion/administration/ (voir resco/urls.py) et réservées aux
administrateurs. Les actions qui modifient des données n'acceptent que la méthode POST.
"""

from django.urls import path
from django.views.generic import RedirectView

from administration import views_admin as views
from administration import (
    views_blocklist,
    views_guides,
    views_oidc,
    views_preview,
    views_rgpd,
    views_roles,
    views_texts,
)

urlpatterns = [
    # « À traiter » (adresse de l'ancien accueil, inchangée) et « Que voulez-vous faire ? »
    path("", views.home, name="home"),
    path("que-voulez-vous-faire", views.tasks, name="tasks"),
    # Guides d'utilisation (docs/utilisateur), lus depuis « Que voulez-vous faire ? »
    path("guides/<slug:name>", views_guides.guide, name="guide"),
    # Comptes des agents
    path("comptes", views.users, name="users"),
    path("comptes/nouveau", views.user_create, name="user_create"),
    path("comptes/profils", views_roles.roles_page, name="roles"),
    path("comptes/droits-des-roles", RedirectView.as_view(pattern_name="administration:roles", permanent=False)),
    path("comptes/profils/nouveau", views_roles.profile_create, name="profile_create"),
    path("comptes/profils/<slug:code>", views_roles.profile_edit, name="profile_edit"),
    path("comptes/profils/<slug:code>/supprimer", views_roles.profile_delete, name="profile_delete"),
    # « Voir comme » un compte ou un profil, en lecture seule (core/preview.py, version 1.2.0)
    path("voir-comme", views_preview.preview_start, name="preview_start"),
    path("voir-comme/fin", views_preview.preview_end, name="preview_end"),
    path("comptes/<int:pk>", views.user_edit, name="user_edit"),
    path("comptes/<int:pk>/desactiver", views.user_deactivate, name="user_deactivate"),
    path("comptes/<int:pk>/reactiver", views.user_reactivate, name="user_reactivate"),
    path("comptes/<int:pk>/supprimer", views.user_delete, name="user_delete"),
    path("comptes/<int:pk>/invitation", views.user_invite, name="user_invite"),
    path("comptes/<int:pk>/invitation/annuler", views.user_links_cancel, name="user_links_cancel"),
    path("comptes/<int:pk>/activation-telephone", views.user_phone_activation, name="user_phone_activation"),
    path("comptes/<int:pk>/mot-de-passe", views.user_password_link, name="user_password_link"),
    path("comptes/<int:pk>/double-authentification", views.user_reset_mfa, name="user_reset_mfa"),
    path("comptes/<int:pk>/debloquer", views.user_unlock, name="user_unlock"),
    # Connexion par l'annuaire de la collectivité (docs/cadrage/05-connexion-annuaire.md, sections 9.3 et 9.4)
    path("comptes/<int:pk>/relier-annuaire", views.user_ldap_link, name="user_ldap_link"),
    path("comptes/<int:pk>/repasser-en-local", views.user_ldap_unlink, name="user_ldap_unlink"),
    # Connexion par le compte Microsoft de la collectivité (docs/cadrage/06-connexion-oidc.md, O8)
    path("comptes/<int:pk>/microsoft/relier", views_oidc.user_oidc_link, name="user_oidc_link"),
    path("comptes/<int:pk>/microsoft/repasser-en-local", views_oidc.user_oidc_unlink, name="user_oidc_unlink"),
    # Professeurs
    path("professeurs", views.teachers, name="teachers"),
    path("professeurs/nouveau", views.teacher_create, name="teacher_create"),
    path("professeurs/ordre", views.teacher_order, name="teacher_order"),
    path("professeurs/<int:pk>", views.teacher_edit, name="teacher_edit"),
    path("professeurs/<int:pk>/activation", views.teacher_toggle, name="teacher_toggle"),
    path("professeurs/<int:pk>/ordre", views.teacher_move, name="teacher_move"),
    path("professeurs/<int:pk>/supprimer", views.teacher_delete, name="teacher_delete"),
    # Anciennes adresses du lien avec Outlook (retiré) : retour à la fiche du professeur, sans rien écrire.
    path("professeurs/<int:pk>/outlook", views.teacher_outlook, name="teacher_outlook"),
    path("professeurs/<int:pk>/outlook/changer", views.teacher_outlook, name="teacher_outlook_renew"),
    path("professeurs/<int:pk>/outlook/desactiver", views.teacher_outlook, name="teacher_outlook_revoke"),
    # « Formulaire de réservation » : listes que les familles remplissent (kind = « instruments » ; « classes » :
    # ancienne liste, ses adresses ramènent à la page)
    path("listes", views.lists, name="lists"),
    path("listes/<slug:kind>/ordre", views.list_order, name="list_order"),
    path("listes/<slug:kind>/<int:pk>", views.list_item_edit, name="list_item_edit"),
    path("listes/<slug:kind>/<int:pk>/activation", views.list_item_toggle, name="list_item_toggle"),
    path("listes/<slug:kind>/<int:pk>/ordre", views.list_item_move, name="list_item_move"),
    path("listes/<slug:kind>/<int:pk>/supprimer", views.list_item_delete, name="list_item_delete"),
    # Réglages : la liste des sujets (adresse inchangée), une page par sujet, l'intégration (code et sites autorisés)
    path("parametres", views.site_settings, name="settings"),
    path("parametres/<slug:subject>", views.settings_subject, name="settings_subject"),
    path("integration", views.embed, name="embed"),
    # Textes du site : administrateurs qui ont le droit « Modifier les textes du site » (fiche de leur compte)
    path("textes-du-site", views_texts.site_texts_page, name="site_texts"),
    path("textes-du-site/<str:key>", views_texts.site_text_edit, name="site_text_edit"),
    path("textes-du-site/<str:key>/texte-d-origine", views_texts.site_text_reset, name="site_text_reset"),
    # Données et sécurité : la liste des pages, et ses trois sujets de réglages
    path("donnees-et-securite", views.data_security, name="data_security"),
    path("donnees-et-securite/<slug:subject>", views.data_settings, name="data_settings"),
    # File des e-mails
    path("courriels", views.mail_queue, name="mail"),
    path("courriels/tout-renvoyer", views.mail_retry_all, name="mail_retry_all"),
    path("courriels/<int:pk>", views.mail_detail, name="mail_detail"),
    path("courriels/<int:pk>/renvoyer", views.mail_retry, name="mail_retry"),
    path("courriels/<int:pk>/annuler", views.mail_cancel, name="mail_cancel"),
    # Liste de blocage des adresses e-mail (EF-24)
    path("liste-de-blocage", views_blocklist.blocklist_page, name="blocklist"),
    path("liste-de-blocage/<int:pk>/supprimer", views_blocklist.blocklist_delete, name="blocklist_delete"),
    path("liste-de-blocage/importer", views_blocklist.blocklist_import, name="blocklist_import"),
    path(
        "liste-de-blocage/importer/mis-de-cote",
        views_blocklist.blocklist_import_held,
        name="blocklist_import_held",
    ),
    path(
        "liste-de-blocage/import/<str:key>/retirer",
        views_blocklist.blocklist_import_delete,
        name="blocklist_import_delete",
    ),
    path(
        "liste-de-blocage/annulation/<int:pk>",
        views_blocklist.blocklist_from_operation,
        name="blocklist_from_operation",
    ),
    # Journal de sécurité
    path("securite", views.security_log, name="security"),
    path("securite/export", views.security_log_export, name="security_export"),
    # Alerte « échecs de connexion inhabituels » de « À traiter » (constat d'audit EXP-10) : « Marquer comme vu »
    path("securite/alertes/<int:pk>/vue", views.login_alert_seen, name="login_alert_seen"),
    # Données personnelles (RGPD) : effacement, extrait, reçus ; journal des consultations (views_rgpd.py)
    path("donnees-personnelles", views_rgpd.privacy_home, name="rgpd"),
    path("donnees-personnelles/effacer", views_rgpd.privacy_erase, name="rgpd_erase"),
    path("donnees-personnelles/extrait", views_rgpd.privacy_extract, name="rgpd_extract"),
    path("donnees-personnelles/recus/<int:pk>", views_rgpd.privacy_receipt, name="rgpd_receipt"),
    # Fiche d'un inscrit (une famille), désignée par le numéro d'un de ses rendez-vous (jamais par l'adresse e-mail)
    path("donnees-personnelles/fiches/<int:pk>", views_rgpd.family_card, name="rgpd_family"),
    path("donnees-personnelles/fiches/<int:pk>/exporter", views_rgpd.family_export, name="rgpd_family_export"),
    path("donnees-personnelles/fiches/<int:pk>/anonymiser", views_rgpd.family_erase, name="rgpd_family_erase"),
    path(
        "donnees-personnelles/fiches/<int:pk>/demandes/<int:request_pk>/traitee",
        views_rgpd.family_request_done,
        name="rgpd_family_request_done",
    ),
    path("consultations", views_rgpd.access_log_page, name="access_log"),
    path("consultations/export", views_rgpd.access_log_export, name="access_log_export"),
]
