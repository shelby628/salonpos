from django import forms
from django.core.exceptions import ValidationError

from customers.models import Customer, normalize_phone


class CustomerForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = ["full_name", "phone", "notes"]
        labels = {"full_name": "Name", "phone": "Phone"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["phone"].widget.attrs.update(
            {"inputmode": "tel", "placeholder": "0712 345 678"}
        )
        self.fields["notes"].widget.attrs["rows"] = 3

    def clean_phone(self):
        try:
            phone = normalize_phone(self.cleaned_data["phone"])
        except ValidationError as error:
            raise forms.ValidationError(error.messages)
        clash = (
            Customer.objects.filter(phone=phone).exclude(pk=self.instance.pk).first()
        )
        if clash:
            raise forms.ValidationError(f"{clash.full_name} already has this number.")
        return phone