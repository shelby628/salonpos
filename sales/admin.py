from django.contrib import admin, messages
from django.core.exceptions import ValidationError

from payments.models import Payment

from .models import Ticket, TicketItem


class TicketItemInline(admin.TabularInline):
    model = TicketItem
    extra = 1
    fields = (
        "service",
        "stylist",
        "amount_charged",
        "list_price",
        "commission_rate",
        "commission_amount_display",
    )
    readonly_fields = ("list_price", "commission_rate", "commission_amount_display")

    @admin.display(description="Commission (KSh)")
    def commission_amount_display(self, obj):
        return obj.commission_amount if obj.pk else "-"

    def _ticket_is_open(self, obj):
        return obj is None or obj.status == Ticket.Status.OPEN

    def has_add_permission(self, request, obj=None):
        return super().has_add_permission(request, obj) and self._ticket_is_open(obj)

    def has_change_permission(self, request, obj=None):
        return super().has_change_permission(request, obj) and self._ticket_is_open(
            obj
        )

    def has_delete_permission(self, request, obj=None):
        return super().has_delete_permission(request, obj) and self._ticket_is_open(
            obj
        )


class PaymentInline(admin.TabularInline):
    model = Payment
    extra = 1
    fields = ("method", "amount", "mpesa_code", "received_by", "created_at")
    readonly_fields = ("received_by", "created_at")

    def get_max_num(self, request, obj=None, **kwargs):
        return obj.payments.count() + 1 if obj else 0

    def has_add_permission(self, request, obj=None):
        return (
            obj is not None
            and obj.status == Ticket.Status.OPEN
            and super().has_add_permission(request, obj)
        )

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "customer",
        "status",
        "total_display",
        "amount_paid_display",
        "balance_display",
        "total_commission_display",
        "created_by",
        "created_at",
    )
    list_filter = ("status", "created_at")
    search_fields = ("customer__full_name", "customer__phone")
    readonly_fields = (
        "status",
        "created_by",
        "created_at",
        "closed_at",
        "closed_by",
        "total_display",
        "amount_paid_display",
        "balance_display",
        "total_commission_display",
    )
    list_select_related = ("customer", "created_by")
    inlines = [TicketItemInline, PaymentInline]
    actions = ["close_tickets"]

    @admin.display(description="Total (KSh)")
    def total_display(self, obj):
        return obj.total if obj.pk else "-"

    @admin.display(description="Paid (KSh)")
    def amount_paid_display(self, obj):
        return obj.amount_paid if obj.pk else "-"

    @admin.display(description="Balance (KSh)")
    def balance_display(self, obj):
        return obj.balance if obj.pk else "-"

    @admin.display(description="Total commission (KSh)")
    def total_commission_display(self, obj):
        return obj.total_commission if obj.pk else "-"

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        if obj and obj.status != Ticket.Status.OPEN:
            fields.append("customer")
        return fields

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for obj in instances:
            if isinstance(obj, Payment) and obj.received_by_id is None:
                obj.received_by = request.user
            obj.save()
        for obj in formset.deleted_objects:
            obj.delete()
        formset.save_m2m()

    @admin.action(description="Close selected tickets (must be fully paid)")
    def close_tickets(self, request, queryset):
        for ticket in queryset:
            try:
                ticket.close(request.user)
            except ValidationError as error:
                self.message_user(
                    request,
                    f"{ticket}: {' '.join(error.messages)}",
                    level=messages.ERROR,
                )
            else:
                self.message_user(
                    request, f"{ticket} closed.", level=messages.SUCCESS
                )

    def has_delete_permission(self, request, obj=None):
        return False