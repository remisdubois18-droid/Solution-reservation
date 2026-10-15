"""Adresses du module « rapports », montées sous /gestion/rapports/ (voir resco/urls.py).

Les noms home, builder et export_all sont utilisés ailleurs : ne pas les renommer. Les adresses fixes sont
déclarées AVANT « <slug>/ » pour ne pas être prises pour le nom d'un rapport standard.
"""

from django.urls import path

from reports import views, views_builder, views_export

app_name = "reports"
urlpatterns = [
    path("", views.home, name="home"),
    # Générateur de rapports (administrateurs et gestionnaires).
    path("generateur/", views_builder.builder_page, name="builder"),
    path("generateur/csv", views_builder.builder_csv, name="builder_csv"),
    path("enregistres/", views_builder.saved_list, name="saved_list"),
    path("enregistres/nouveau", views_builder.saved_create, name="saved_create"),
    path("enregistres/<int:pk>/", views_builder.saved_open, name="saved_open"),
    path("enregistres/<int:pk>/csv", views_builder.saved_csv, name="saved_csv"),
    path("enregistres/<int:pk>/modifier", views_builder.saved_update, name="saved_update"),
    path("enregistres/<int:pk>/supprimer/", views_builder.saved_delete, name="saved_delete"),
    # Export complet des données (administrateurs).
    path("export-complet/", views_export.export_all, name="export_all"),
    # Rapports standard : /gestion/rapports/presence/ et /gestion/rapports/presence/csv
    path("<slug:slug>/", views.report_page, name="report"),
    path("<slug:slug>/csv", views.report_csv, name="report_csv"),
]
