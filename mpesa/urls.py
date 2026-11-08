from django.urls import path

from . import views

app_name = "mpesa"

urlpatterns = [
    path("callback/<str:secret>/", views.callback, name="callback"),
]