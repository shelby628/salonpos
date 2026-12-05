from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q


class MpesaRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for customer"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled by customer"
        REVIEW = "review", "Paid, needs review"

    ticket = models.ForeignKey(
        "sales.Ticket", on_delete=models.PROTECT, related_name="mpesa_requests"
    )
    phone = models.CharField(max_length=12, help_text="Format 2547XXXXXXXX")
    amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("1.00"))],
    )
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.PENDING
    )

    # Filled in from Safaricom's replies
    merchant_request_id = models.CharField(max_length=64, blank=True)
    checkout_request_id = models.CharField(
        max_length=64, null=True, blank=True, unique=True
    )
    result_code = models.IntegerField(null=True, blank=True)
    result_desc = models.CharField(max_length=255, blank=True)
    mpesa_receipt = models.CharField(max_length=20, blank=True)
    callback_raw = models.JSONField(null=True, blank=True)

    payment = models.OneToOneField(
        "payments.Payment",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="mpesa_request",
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="mpesa_requests",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Filled in when the owner deals with a payment flagged "needs review"
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="mpesa_resolutions",
    )
    resolution_note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["mpesa_receipt"],
                condition=~Q(mpesa_receipt=""),
                name="unique_mpesa_receipt",
            )
        ]

    @property
    def is_final(self):
        return self.status != self.Status.PENDING

    def __str__(self):
        return f"M-Pesa KSh {self.amount} for {self.ticket} ({self.get_status_display()})"