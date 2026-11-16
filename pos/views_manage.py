from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from services.models import Service, ServiceCategory

from .decorators import owner_only
from .forms import ServiceForm


@owner_only
def service_list(request):
    groups = []
    for category in ServiceCategory.objects.prefetch_related("services"):
        services = sorted(category.services.all(), key=lambda s: s.name.lower())
        if services:
            groups.append({"category": category, "services": services})
    return render(request, "pos/services.html", {"groups": groups})


@owner_only
def service_new(request):
    if request.method == "POST":
        form = ServiceForm(request.POST)
        if form.is_valid():
            service = form.save()
            messages.success(request, f"Added {service.name}.")
            return redirect("pos:service_list")
    else:
        form = ServiceForm()
    return render(request, "pos/service_form.html", {"form": form, "service": None})


@owner_only
def service_edit(request, pk):
    service = get_object_or_404(Service.objects.select_related("category"), pk=pk)
    service_name = service.name
    if request.method == "POST":
        form = ServiceForm(request.POST, instance=service)
        if form.is_valid():
            price_changed = "price" in form.changed_data
            service = form.save()
            if price_changed:
                messages.success(
                    request,
                    f"Saved {service.name}. New tickets will use KSh {service.price}.",
                )
            else:
                messages.success(request, f"Saved {service.name}.")
            return redirect("pos:service_list")
    else:
        form = ServiceForm(instance=service)
    return render(
        request,
        "pos/service_form.html",
        {"form": form, "service": service, "service_name": service_name},
    )


@owner_only
@require_POST
def service_toggle(request, pk):
    service = get_object_or_404(Service, pk=pk)
    service.is_active = not service.is_active
    service.save(update_fields=["is_active", "updated_at"])
    if service.is_active:
        messages.success(request, f"{service.name} is offered again.")
    else:
        messages.success(request, f"{service.name} is switched off. New tickets won't show it.")
    return redirect("pos:service_list")