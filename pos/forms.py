from django import forms
from django.db.models import Q

from payments.models import Payment
from sales.models import TicketItem
from services.models import Service, ServiceCategory


class TicketItemForm(forms.ModelForm):
    class Meta:
        model = TicketItem
        fields = ["service", "stylist", "amount_charged"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["service"].queryset = Service.objects.filter(
            is_active=True, category__is_active=True
        ).select_related("category")
        self.fields["amount_charged"].widget.attrs["inputmode"] = "decimal"


class PaymentForm(forms.ModelForm):
    class Meta:
        model = Payment
        fields = ["method", "amount", "mpesa_code"]
        labels = {"mpesa_code": "M-Pesa code"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["method"].choices = Payment.Method.choices
        self.fields["method"].initial = Payment.Method.CASH
        self.fields["amount"].widget.attrs["inputmode"] = "decimal"
        self.fields["mpesa_code"].widget.attrs.update(
            {"autocapitalize": "characters", "placeholder": "e.g. QGH7XYZ12A"}
        )


class ServiceForm(forms.ModelForm):
    class Meta:
        model = Service
        fields = ["category", "name", "price", "duration_minutes", "is_active"]
        labels = {
            "price": "Price (KSh)",
            "duration_minutes": "Time it takes (minutes)",
            "is_active": "Offered (shows on new tickets)",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Active categories, plus the service's own category if it was switched off.
        self.fields["category"].queryset = ServiceCategory.objects.filter(
            Q(is_active=True) | Q(pk=self.instance.category_id)
        )
        self.fields["price"].widget.attrs["inputmode"] = "decimal"
        self.fields["duration_minutes"].widget.attrs["inputmode"] = "numeric"

    def clean_price(self):
        price = self.cleaned_data["price"]
        if price <= 0:
            raise forms.ValidationError("Enter a price above 0.")
        return price

    def clean(self):
        cleaned = super().clean()
        category, name = cleaned.get("category"), cleaned.get("name")
        if category and name:
            clash = Service.objects.filter(
                category=category, name__iexact=name
            ).exclude(pk=self.instance.pk)
            if clash.exists():
                self.add_error("name", "That service already exists in this category.")
        return cleaned