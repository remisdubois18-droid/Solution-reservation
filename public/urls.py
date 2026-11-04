"""Adresses du parcours public.

Ce fichier est inclus deux fois par resco/urls.py : sous l'espace de noms
« public » (page autonome, à la racine) et sous « embed » (version
intégrable, /integre/). Les noms ci-dessous sont donc valables dans les deux.
"""

from django.urls import path

from . import views, views_confirmation, views_correction

app_name = "public"
urlpatterns = [
    path("", views.home, name="home"),
    path("professeur/<int:teacher_id>/", views.availability, name="availability"),
    path("professeur/<int:teacher_id>/reserver/", views.booking_form, name="booking_form"),
    path("merci/", views.success, name="success"),
    # Nouvel envoi de la demande de confirmation par e-mail (POST depuis la page « Vérifiez votre boîte e-mail »).
    path("merci/renvoyer/", views_confirmation.resend, name="resend_confirmation"),
    # Correction de l'adresse e-mail mal tapée (POST depuis la page « merci » ou « Vérifiez votre boîte e-mail »).
    path("merci/corriger-adresse/", views_correction.correct_email, name="correct_email"),
]
