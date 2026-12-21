"""Adresses de l'espace agents : agenda, réservations, actions sur un rendez-vous, notifications.

Montées sous /gestion/ (voir resco/urls.py). Les noms (home, agenda, bookings) sont utilisés par
les gabarits communs : ne pas les renommer.
"""

from django.urls import path

from staff import (
    actions,
    agenda_edit,
    agenda_moves,
    aide,
    bulk,
    categories,
    outlook,
    personnaliser,
    personnels,
    rappels,
    views,
)

app_name = "staff"
urlpatterns = [
    path("", views.home, name="home"),
    path("agenda", views.agenda, name="agenda"),
    # « Que voulez-vous faire ? » à un moment de l'agenda (clic sur une heure, un créneau libre, une fermeture) :
    # liens vers les pages qui agissent, pour un agent qui gère cet agenda (GET seulement, rien n'est modifié ici).
    path("agenda/actions/", agenda_edit.agenda_actions, name="agenda_actions"),
    # Créneaux personnels de l'agenda (vus seulement des agents) : ajouter, voir, modifier, supprimer.
    path("agenda/personnel/ajouter/", personnels.personal_slot_add, name="personal_slot_add"),
    path("agenda/personnel/<int:pk>/", personnels.personal_slot_detail, name="personal_slot_detail"),
    path("agenda/personnel/<int:pk>/modifier/", personnels.personal_slot_edit, name="personal_slot_edit"),
    path("agenda/personnel/<int:pk>/supprimer/", personnels.personal_slot_delete, name="personal_slot_delete"),
    # « Personnaliser mon agenda » : l'affichage de l'agenda choisi par chaque agent pour lui-même (couleurs, contenu
    # des cases, heures et jours), le retour à l'affichage d'origine, et la feuille de style de ses couleurs.
    path("agenda/personnaliser/", personnaliser.agenda_display, name="agenda_display"),
    path("agenda/personnaliser/origine/", personnaliser.agenda_display_reset, name="agenda_display_reset"),
    path("agenda/mes-couleurs.css", personnaliser.agenda_display_css, name="agenda_display_css"),
    # Catégories de l'agenda (communes ou propres à un agenda) : liste, ajout, modification, suppression.
    path("agenda/categories/", categories.category_list, name="category_list"),
    path("agenda/categories/ajouter/", categories.category_add, name="category_add"),
    path("agenda/categories/<int:pk>/modifier/", categories.category_edit, name="category_edit"),
    path("agenda/categories/<int:pk>/supprimer/", categories.category_delete, name="category_delete"),
    # Catégorie, couleur propre et rappel d'un élément (rendez-vous, personnel, ouverture, fermeture).
    path("agenda/apparence/<slug:kind_slug>/<int:pk>/", categories.item_look, name="item_look"),
    # Couleurs des cases (une règle par couleur demandée).
    path("agenda/teintes.css", categories.tints_css, name="agenda_tints_css"),
    # Rappels de l'agent (version 0.6.2) : liste lue par le script de la cloche et de la fenêtre de rappel, page
    # « Mes rappels » (la cloche sans script) et suite donnée à un rappel (ouvrir, rappeler plus tard, ignorer).
    path("agenda/rappels.json", rappels.agenda_reminders, name="agenda_reminders"),
    path("rappels/", rappels.my_reminders, name="my_reminders"),
    path("rappels/action/", rappels.reminder_action, name="reminder_action"),
    # Déplacer (glisser-déposer, ou bouton), étirer et dupliquer un élément de l'agenda : formulaire et confirmation
    # (GET), écriture (POST). Sortes : rendez-vous, personnel, ouverture, fermeture.
    path("agenda/deplacer/<slug:kind_slug>/<int:pk>/", agenda_moves.agenda_move, name="agenda_move"),
    path("agenda/dupliquer/<slug:kind_slug>/<int:pk>/", agenda_moves.agenda_copy, name="agenda_copy"),
    # Changer la durée d'un rendez-vous (poignée du bas de la case, ou bouton du détail) : confirmation, écriture.
    path("agenda/duree/<slug:kind_slug>/<int:pk>/", agenda_moves.agenda_duration, name="agenda_duration"),
    # Aide intégrée (chantier 20, UTI-01) : « Mon compte » → « Aide » mène au guide du profil de l'agent ; chaque guide
    # en page lisible, avec son sommaire (staff/aide.py, core/guides.py).
    path("aide/", aide.help_home, name="help"),
    path("aide/<slug:name>/", aide.guide, name="guide"),
    path("reservations", views.bookings, name="bookings"),
    path("reservations/nouveau/", actions.booking_create, name="booking_create"),
    path("reservations/<int:pk>/", views.booking_detail, name="booking_detail"),
    path("reservations/<int:pk>/modifier/", actions.booking_edit, name="booking_edit"),
    path("reservations/<int:pk>/deplacer/", actions.booking_move, name="booking_move"),
    path("reservations/<int:pk>/annuler/", actions.booking_cancel, name="booking_cancel"),
    path("reservations/<int:pk>/presence/", actions.booking_attendance, name="booking_attendance"),
    path("reservations/<int:pk>/lien/", actions.booking_link, name="booking_link"),
    # Annulation en masse (EF-23) : recherche, récapitulatif, confirmation, résultat.
    path("reservations/annulation-en-masse/", bulk.bulk_search, name="bulk_search"),
    path("reservations/annulation-en-masse/recapitulatif", bulk.bulk_review, name="bulk_review"),
    path("reservations/annulation-en-masse/confirmer", bulk.bulk_confirm, name="bulk_confirm"),
    path("reservations/annulation-en-masse/<int:pk>/", bulk.bulk_result, name="bulk_result"),
    path("notifications", views.notifications, name="notifications"),
    # Anciennes pages du lien avec Outlook (retiré) : elles mènent à l'agenda avec un message, sans rien écrire.
    path("outlook/", outlook.retired_page, name="outlook"),
    path("outlook/changer/", outlook.retired_page, name="outlook_renew"),
    path("outlook/desactiver/", outlook.retired_page, name="outlook_revoke"),
    path("outlook/aide/", outlook.retired_page, name="outlook_help"),
]
