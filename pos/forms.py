from django import forms

from payments.models import Payment
from sales.models import TicketItem
from services.models import Service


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