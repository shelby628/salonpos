from django.shortcuts import render

from services.models import Service

PHONE_DISPLAY = "0707 887 162"
PHONE_TEL = "+254707887162"
WHATSAPP_NUMBER = "254707887162"


def landing(request):
    services = (
               Service.objects.filter(
            is_active=True, show_on_website=True, category__is_active=True
        )
        .select_related("category")
        .order_by("category__name", "name")
    )
    groups = {}
    for service in services:
        groups.setdefault(service.category.name, []).append(service)

    return render(
        request,
        "website/landing.html",
        {
            "groups": groups,
            "phone_display": PHONE_DISPLAY,
            "phone_tel": PHONE_TEL,
            "whatsapp_number": WHATSAPP_NUMBER,
        },
    )
