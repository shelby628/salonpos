from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("mpesa/", include("mpesa.urls")),
    path("", include("website.urls")),
    path("app/", include("pos.urls")),
]