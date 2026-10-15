from django.urls import path
from django.http import HttpResponse

app_name = "public"
urlpatterns = [path("", lambda request: HttpResponse("accueil"), name="home")]
