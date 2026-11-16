import itertools
from decimal import Decimal

from accounts.models import User
from sales.models import Ticket, TicketItem
from services.models import Service, ServiceCategory

PASSWORD = "test-pass-12345"
MODEL_BACKEND = "django.contrib.auth.backends.ModelBackend"

_numbers = itertools.count(1)


def make_user(username, role=User.Role.RECEPTIONIST):
    user = User(username=username, role=role)
    user.set_password(PASSWORD)
    user.save()
    return user


def make_owner(username="owner"):
    return make_user(username, User.Role.OWNER)


def make_stylist(username="mary", rate="40.00"):
    user = User(
        username=username,
        role=User.Role.STYLIST,
        is_stylist=True,
        commission_rate=Decimal(rate),
    )
    user.set_password(PASSWORD)
    user.save()
    return user


def make_service(name=None, price="300.00"):
    category, _ = ServiceCategory.objects.get_or_create(name="Nails")
    return Service.objects.create(
        category=category,
        name=name or f"Service {next(_numbers)}",
        price=Decimal(price),
        duration_minutes=30,
    )


def make_ticket(user):
    return Ticket.objects.create(created_by=user)


def add_item(ticket, stylist, service=None, charged=None):
    service = service or make_service()
    amount = service.price if charged is None else Decimal(charged)
    return TicketItem.objects.create(
        ticket=ticket, service=service, stylist=stylist, amount_charged=amount
    )