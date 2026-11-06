from django.core.exceptions import ValidationError
from django.db import models


def normalize_phone(raw):
    """Turn 0712345678, 712345678 or +254712345678 into +254712345678."""
    digits = "".join(ch for ch in raw if ch.isdigit())
    if digits.startswith("254") and len(digits) == 12:
        return "+" + digits
    if digits.startswith("0") and len(digits) == 10:
        return "+254" + digits[1:]
    if len(digits) == 9:
        return "+254" + digits
    raise ValidationError("Enter a valid Kenyan phone number, e.g. 0712345678.")


class Customer(models.Model):
    full_name = models.CharField(max_length=120)
    phone = models.CharField(max_length=20, unique=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["full_name"]

    def clean(self):
        super().clean()
        self.phone = normalize_phone(self.phone)

    def __str__(self):
        return f"{self.full_name} ({self.phone})"