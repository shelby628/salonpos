from django.contrib import admin

from .models import Payment


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "ticket",
        "method",
        "amount",
        "mpesa_code",
        "received_by",
        "created_at",
    )
    list_filter = ("method", "created_at")
    search_fields = ("mpesa_code",)
    list_select_related = ("ticket", "received_by")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

# Register your models here.
