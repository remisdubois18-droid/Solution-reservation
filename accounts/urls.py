from django.urls import path
from django.http import HttpResponse

app_name = "accounts"
_stub = lambda request: HttpResponse("stub")
urlpatterns = [
    path("connexion", _stub, name="login"),
    path("deconnexion", _stub, name="logout"),
    path("mot-de-passe", _stub, name="password_change"),
]
