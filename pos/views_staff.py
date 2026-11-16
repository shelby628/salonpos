from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import User

from .decorators import owner_only
from .forms_staff import StylistForm


def _stylists():
    return User.objects.filter(is_stylist=True).exclude(role=User.Role.OWNER)


@owner_only
def stylist_list(request):
    people = sorted(_stylists(), key=lambda u: (not u.is_active, str(u).lower()))
    return render(request, "pos/stylists.html", {"stylists": people})


@owner_only
def stylist_new(request):
    if request.method == "POST":
        form = StylistForm(request.POST)
        if form.is_valid():
            person = form.save()
            messages.success(request, f"Added {person}.")
            return redirect("pos:stylist_list")
    else:
        form = StylistForm()
    return render(request, "pos/stylist_form.html", {"form": form, "stylist": None})


@owner_only
def stylist_edit(request, pk):
    person = get_object_or_404(_stylists(), pk=pk)
    stylist_name = str(person)
    if request.method == "POST":
        form = StylistForm(request.POST, instance=person)
        if form.is_valid():
            rate_changed = "commission_rate" in form.changed_data
            person = form.save()
            if rate_changed:
                rate = format(person.commission_rate.normalize(), "f")
                messages.success(
                    request,
                    f"Saved {person}. New tickets will use {rate}% commission.",
                )
            else:
                messages.success(request, f"Saved {person}.")
            return redirect("pos:stylist_list")
    else:
        form = StylistForm(instance=person)
    return render(
        request,
        "pos/stylist_form.html",
        {"form": form, "stylist": person, "stylist_name": stylist_name},
    )


@owner_only
@require_POST
def stylist_toggle(request, pk):
    person = get_object_or_404(_stylists(), pk=pk)
    person.is_active = not person.is_active
    person.save(update_fields=["is_active"])
    if person.is_active:
        messages.success(request, f"{person} is back on the list.")
    else:
        messages.success(request, f"{person} is switched off. New tickets won't show them.")
    return redirect("pos:stylist_list")