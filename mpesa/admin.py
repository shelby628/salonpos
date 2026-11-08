from django.contrib import admin

from .models import MpesaRequest


@admin.register(MpesaRequest)
class MpesaRequestAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "ticket",
        "phone",
        "amount",
        "status",
        "mpesa_receipt",
        "requested_by",
        "created_at",
    )
    list_filter = ("status", "created_at")
    search_fields = ("phone", "mpesa_receipt", "checkout_request_id")
    list_select_related = ("ticket", "requested_by")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False