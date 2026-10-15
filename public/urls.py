"""Adresses du parcours public.

Ce fichier est inclus deux fois par resco/urls.py : sous l'espace de noms
« public » (page autonome, à la racine) et sous « embed » (version
intégrable, /integre/). Les noms ci-dessous sont donc valables dans les deux.
"""

from django.urls import path

from . import views

app_name = "public"
urlpatterns = [
    path("", views.home, name="home"),
    path("professeur/<int:teacher_id>/", views.availability, name="availability"),
    path("professeur/<int:teacher_id>/reserver/", views.booking_form, name="booking_form"),
    path("merci/", views.success, name="success"),
]
