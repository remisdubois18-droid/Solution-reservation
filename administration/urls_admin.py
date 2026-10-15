"""Adresses de l'administration (comptes, professeurs, listes, paramètres, journaux)."""

from django.http import HttpResponse
from django.urls import path

_stub = lambda request: HttpResponse("stub")  # noqa: E731 — remplacé par le module administration

urlpatterns = [
    path("", _stub, name="home"),
]
