"""Adresses de la gestion des disponibilités (horaires, ouvertures ponctuelles, fermetures).

Montées sous /gestion/administration/ (voir administration/urls.py). Le nom « availability » est utilisé par
les gabarits communs (menu de l'espace agents) : ne pas le renommer.

Les adresses qui créent quelque chose portent l'identifiant du professeur (…/<teacher_id>/…) ; celles qui
modifient ou suppriment portent l'identifiant de l'objet (…/<pk>/…), dont on déduit le professeur. Dans les
deux cas la vue vérifie les droits de l'agent sur ce professeur (voir views_availability.py).
"""

from django.urls import path

from administration import views_availability as views
from administration import views_school_closure as school

urlpatterns = [
    path("disponibilites", views.index, name="availability"),
    path("disponibilites/<int:teacher_id>/duree", views.duration_update, name="availability_duration"),
    # Horaires hebdomadaires récurrents
    path("disponibilites/<int:teacher_id>/horaires/nouveau", views.weekly_add, name="availability_weekly_add"),
    path("disponibilites/horaires/<int:pk>", views.weekly_edit, name="availability_weekly_edit"),
    path("disponibilites/horaires/<int:pk>/supprimer", views.weekly_delete, name="availability_weekly_delete"),
    # Ouvertures ponctuelles
    path("disponibilites/<int:teacher_id>/ouvertures/nouvelle", views.open_add, name="availability_open_add"),
    # Depuis l'agenda en vue « Tous les professeurs » : choisir d'abord le professeur (formulaire GET).
    path("disponibilites/ouvertures/nouvelle", views.open_add_choose, name="availability_open_add_choose"),
    path("disponibilites/ouvertures/<int:pk>", views.open_edit, name="availability_open_edit"),
    path("disponibilites/ouvertures/<int:pk>/supprimer", views.open_delete, name="availability_open_delete"),
    # Fermetures (aperçu des rendez-vous concernés, puis confirmation)
    path("disponibilites/<int:teacher_id>/fermetures/nouvelle", views.closure_add, name="availability_closure_add"),
    path("disponibilites/fermetures/<int:pk>/supprimer", views.closure_delete, name="availability_closure_delete"),
    # Rouvrir une partie d'une fermeture (un créneau, depuis l'agenda) : le reste de la fermeture est gardé.
    path("disponibilites/fermetures/<int:pk>/rouvrir", views.closure_reopen, name="availability_closure_reopen"),
    # Fermetures de l'établissement : tous les professeurs à la fois (MET-02).
    path("disponibilites/etablissement", school.school_closures, name="availability_school"),
    path("disponibilites/etablissement/fermer", school.school_closure_add, name="availability_school_add"),
    path("disponibilites/etablissement/jours-feries", school.school_holidays, name="availability_school_holidays"),
    path(
        "disponibilites/etablissement/<uuid:key>/rouvrir",
        school.school_closure_reopen,
        name="availability_school_reopen",
    ),
]
