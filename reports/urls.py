from django.urls import path
from django.http import HttpResponse

app_name = "reports"
urlpatterns = [path("", lambda request: HttpResponse("stub"), name="home")]
