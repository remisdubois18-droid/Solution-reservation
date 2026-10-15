"""Assemblage des adresses de l'application « administration ».

Deux fichiers distincts pour que deux personnes (ou deux sessions de
développement) puissent travailler en parallèle sans conflit.
"""

from administration import urls_admin, urls_availability

app_name = "administration"
urlpatterns = urls_admin.urlpatterns + urls_availability.urlpatterns
