from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (
        (
            "Salon info",
            {"fields": ("role", "phone", "is_stylist", "commission_rate")},
        ),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        (
            "Salon info",
            {"fields": ("role", "phone", "is_stylist", "commission_rate")},
        ),
    )
    list_display = (
        "username",
        "first_name",
        "last_name",
        "role",
        "is_stylist",
        "commission_rate",
        "is_active",
    )
    list_filter = ("role", "is_stylist", "is_active")