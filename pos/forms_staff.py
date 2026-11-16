from django import forms
from django.core.exceptions import ValidationError
from django.utils.text import slugify

from accounts.models import User
from customers.models import normalize_phone


def make_username(first_name, last_name):
    base = slugify(f"{first_name}{last_name}").replace("-", "")[:140] or "stylist"
    username, number = base, 2
    while User.objects.filter(username__iexact=username).exists():
        username = f"{base}{number}"
        number += 1
    return username


class StylistForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["first_name", "last_name", "phone", "commission_rate", "is_active"]
        labels = {
            "first_name": "First name",
            "last_name": "Last name",
            "phone": "Phone (optional)",
            "commission_rate": "Commission (% of each service)",
            "is_active": "Works here (shows on new tickets)",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk is None:
            # Set before validation, so the User rules don't reset the commission.
            self.instance.role = User.Role.STYLIST
            self.instance.is_stylist = True
        self.fields["first_name"].required = True
        self.fields["phone"].widget.attrs["inputmode"] = "tel"
        self.fields["commission_rate"].widget.attrs["inputmode"] = "decimal"

    def clean_phone(self):
        phone = self.cleaned_data.get("phone", "").strip()
        if not phone:
            return ""
        try:
            return normalize_phone(phone)
        except ValidationError as error:
            raise forms.ValidationError(error.messages)

    def clean(self):
        cleaned = super().clean()
        first = (cleaned.get("first_name") or "").strip()
        last = (cleaned.get("last_name") or "").strip()
        if first:
            clash = User.objects.filter(
                is_stylist=True, first_name__iexact=first, last_name__iexact=last
            ).exclude(pk=self.instance.pk)
            if clash.exists():
                self.add_error(
                    "first_name",
                    "A stylist with this name already exists. "
                    "Add a last name or initial to tell them apart.",
                )
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        if user.pk is None:
            user.username = make_username(user.first_name, user.last_name)
            user.set_unusable_password()
        if commit:
            user.save()
        return user