from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q


class Payment(models.Model):
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        MPESA = "mpesa", "M-Pesa"

    ticket = models.ForeignKey(
        "sales.Ticket", on_delete=models.PROTECT, related_name="payments"
    )
    method = models.CharField(max_length=10, choices=Method.choices)
    amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    mpesa_code = models.CharField(
        max_length=10,
        blank=True,
        validators=[
            RegexValidator(
                r"^[A-Za-z0-9]{10}$",
                "M-Pesa codes are 10 letters/digits, e.g. QGH7XYZ12A.",
            )
        ],
    )
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="payments_received",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["mpesa_code"],
                condition=~Q(mpesa_code=""),
                name="unique_mpesa_code",
            )
        ]

    def clean(self):
        super().clean()
        self.mpesa_code = self.mpesa_code.strip().upper()
        if self.method == self.Method.CASH:
            self.mpesa_code = ""
        elif self.method == self.Method.MPESA and not self.mpesa_code:
            raise ValidationError({"mpesa_code": "Enter the M-Pesa code."})

        if self.ticket_id and self._state.adding:
            ticket = self.ticket
            if ticket.status != ticket.Status.OPEN:
                raise ValidationError("Payments can only be added to open tickets.")
            if self.amount is not None and self.amount > ticket.balance:
                raise ValidationError(
                    {"amount": f"That is more than the balance (KSh {ticket.balance})."}
                )

    def __str__(self):
        return f"{self.get_method_display()} KSh {self.amount} on {self.ticket}"
# Create your models here.


class StylistPayout(models.Model):
    stylist = models.ForeignKey(
        "accounts.User", on_delete=models.PROTECT, related_name="payouts"
    )
    day = models.DateField()
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    paid_by = models.ForeignKey(
        "accounts.User", on_delete=models.PROTECT, related_name="payouts_made"
    )
    paid_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-paid_at"]

    def __str__(self):
        return f"{self.stylist} {self.day} KSh {self.amount}"