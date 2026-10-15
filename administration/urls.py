from django.urls import path
from django.http import HttpResponse

app_name = "administration"
_stub = lambda request: HttpResponse("stub")
urlpatterns = [
    path("", _stub, name="home"),
    path("disponibilites", _stub, name="availability"),
]
