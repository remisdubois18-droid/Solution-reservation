"""Adresses de l'espace agents : agenda, réservations, actions sur un rendez-vous, notifications.

Montées sous /gestion/ (voir resco/urls.py). Les noms (home, agenda, bookings) sont utilisés par
les gabarits communs : ne pas les renommer.
"""

from django.urls import path

from staff import actions, bulk, personnels, views

app_name = "staff"
urlpatterns = [
    path("", views.home, name="home"),
    path("agenda", views.agenda, name="agenda"),
    # Créneaux personnels de l'agenda (vus seulement des agents) : ajouter, voir, modifier, supprimer.
    path("agenda/personnel/ajouter/", personnels.personal_slot_add, name="personal_slot_add"),
    path("agenda/personnel/<int:pk>/", personnels.personal_slot_detail, name="personal_slot_detail"),
    path("agenda/personnel/<int:pk>/modifier/", personnels.personal_slot_edit, name="personal_slot_edit"),
    path("agenda/personnel/<int:pk>/supprimer/", personnels.personal_slot_delete, name="personal_slot_delete"),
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
]
