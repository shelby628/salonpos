from decimal import Decimal

from django.contrib.auth.models import AbstractUser
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class User(AbstractUser):
    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        RECEPTIONIST = "receptionist", "Receptionist"
        STYLIST = "stylist", "Stylist"

    role = models.CharField(
        max_length=20, choices=Role.choices, default=Role.RECEPTIONIST
    )
    phone = models.CharField(max_length=20, blank=True)
    is_stylist = models.BooleanField(
        default=False,
        help_text="Tick if this person does services and earns commission.",
    )
    commission_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("40.00"),
        validators=[
            MinValueValidator(Decimal("0.00")),
            MaxValueValidator(Decimal("100.00")),
        ],
        help_text="Percent of each service this person earns.",
    )

    def clean(self):
        super().clean()
        if self.role == self.Role.STYLIST:
            self.is_stylist = True
        if not self.is_stylist:
            self.commission_rate = Decimal("0.00")

    def __str__(self):
        return self.get_full_name() or self.username