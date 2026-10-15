from django.urls import path
from django.http import HttpResponse

app_name = "staff"
_stub = lambda request: HttpResponse("stub")
urlpatterns = [
    path("", _stub, name="home"),
    path("agenda", _stub, name="agenda"),
    path("reservations", _stub, name="bookings"),
]
