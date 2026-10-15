from django.http import HttpResponse
from django.urls import path

app_name = "accounts"
_stub = lambda request, **kwargs: HttpResponse("stub")  # noqa: E731 — remplacé par le module accounts
urlpatterns = [
    path("connexion", _stub, name="login"),
    path("deconnexion", _stub, name="logout"),
    path("mot-de-passe", _stub, name="password_change"),
    path("double-authentification", _stub, name="mfa_verify"),
    path("double-authentification/activation", _stub, name="mfa_setup"),
    path("mot-de-passe-oublie", _stub, name="password_reset_request"),
    path("reinitialisation/<str:uidb64>/<str:token>/", _stub, name="password_reset_confirm"),
    path("invitation/<str:uidb64>/<str:token>/", _stub, name="invitation"),
]
