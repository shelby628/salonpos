from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.db.models import Sum
from django.utils import timezone


class Ticket(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        PAID = "paid", "Paid"
        VOID = "void", "Void"

    customer = models.ForeignKey(
        "customers.Customer",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="tickets",
    )
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.OPEN
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="tickets_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="tickets_closed",
    )
    voided_at = models.DateTimeField(null=True, blank=True, editable=False)
    voided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="tickets_voided",
        editable=False,
    )
    void_reason = models.CharField(max_length=200, blank=True, editable=False)

    class Meta:
        ordering = ["-created_at"]

    @property
    def total(self):
        result = self.items.aggregate(total=Sum("amount_charged"))["total"]
        return result or Decimal("0.00")

    @property
    def total_commission(self):
        return sum(
            (item.commission_amount for item in self.items.all()),
            Decimal("0.00"),
        )

    @property
    def amount_paid(self):
        result = self.payments.aggregate(total=Sum("amount"))["total"]
        return result or Decimal("0.00")

    @property
    def balance(self):
        return self.total - self.amount_paid

    def close(self, user):
        with transaction.atomic():
            # Take the lock first, then re-read this ticket so every
            # check below uses fresh data, not what we loaded earlier.
            Ticket.objects.select_for_update().get(pk=self.pk)
            self.refresh_from_db()

            if self.status != self.Status.OPEN:
                raise ValidationError("Only open tickets can be closed.")
            if not self.items.exists():
                raise ValidationError("Add at least one service before closing.")
            if self.balance != 0:
                raise ValidationError(
                    f"Balance is KSh {self.balance}. Take full payment first."
                )
            self.status = self.Status.PAID
            self.closed_at = timezone.now()
            self.closed_by = user
            self.save(update_fields=["status", "closed_at", "closed_by"])

    def void(self, user, reason):
        reason = (reason or "").strip()
        with transaction.atomic():
            Ticket.objects.select_for_update().get(pk=self.pk)
            self.refresh_from_db()

            if self.status == self.Status.VOID:
                raise ValidationError("This ticket is already void.")
            if len(reason) < 5:
                raise ValidationError(
                    "Please give a reason (at least 5 characters)."
                )
            self.status = self.Status.VOID
            self.voided_at = timezone.now()
            self.voided_by = user
            self.void_reason = reason[:200]
            self.save(
                update_fields=["status", "voided_at", "voided_by", "void_reason"]
            )

    def __str__(self):
        return f"Ticket #{self.pk}"


class TicketItem(models.Model):
    ticket = models.ForeignKey(
        Ticket, on_delete=models.CASCADE, related_name="items"
    )
    service = models.ForeignKey(
        "services.Service", on_delete=models.PROTECT, related_name="ticket_items"
    )
    stylist = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="ticket_items",
        limit_choices_to={"is_stylist": True, "is_active": True},
    )
    list_price = models.DecimalField(
        max_digits=10, decimal_places=2, editable=False
    )
    amount_charged = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    commission_rate = models.DecimalField(
        max_digits=5, decimal_places=2, editable=False
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if self._state.adding:
            self.list_price = self.service.price
            self.commission_rate = self.stylist.commission_rate
        super().save(*args, **kwargs)

    @property
    def commission_amount(self):
        amount = self.amount_charged * self.commission_rate / Decimal("100")
        return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def __str__(self):
        return f"{self.service.name} by {self.stylist}"