"""Adresses de l'espace agents : agenda, réservations, actions sur un rendez-vous, notifications.

Montées sous /gestion/ (voir resco/urls.py). Les noms (home, agenda, bookings) sont utilisés par
les gabarits communs : ne pas les renommer.
"""

from django.urls import path

from staff import actions, views

app_name = "staff"
urlpatterns = [
    path("", views.home, name="home"),
    path("agenda", views.agenda, name="agenda"),
    path("reservations", views.bookings, name="bookings"),
    path("reservations/nouveau/", actions.booking_create, name="booking_create"),
    path("reservations/<int:pk>/", views.booking_detail, name="booking_detail"),
    path("reservations/<int:pk>/modifier/", actions.booking_edit, name="booking_edit"),
    path("reservations/<int:pk>/deplacer/", actions.booking_move, name="booking_move"),
    path("reservations/<int:pk>/annuler/", actions.booking_cancel, name="booking_cancel"),
    path("reservations/<int:pk>/presence/", actions.booking_attendance, name="booking_attendance"),
    path("reservations/<int:pk>/lien/", actions.booking_link, name="booking_link"),
    path("notifications", views.notifications, name="notifications"),
]
