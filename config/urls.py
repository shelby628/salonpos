from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("mpesa/", include("mpesa.urls")),
    path("welcome/", include("website.urls")),
    path("", include("pos.urls")),
   
]