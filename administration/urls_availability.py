"""Adresses de la gestion des disponibilités (horaires, ouvertures, fermetures)."""

from django.http import HttpResponse
from django.urls import path

_stub = lambda request: HttpResponse("stub")  # noqa: E731 — remplacé par le module disponibilités

urlpatterns = [
    path("disponibilites", _stub, name="availability"),
]
