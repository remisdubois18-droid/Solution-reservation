from django.urls import path
from django.http import HttpResponse

app_name = "personal"
urlpatterns = [path("<str:token>/", lambda request, token: HttpResponse("lien"), name="open")]
