from django.contrib import messages
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from customers.models import Customer
from sales.models import Ticket

from .decorators import front_desk
from .forms_customers import CustomerForm

LIST_LIMIT = 50


def _search(queryset, text):
    text = (text or "").strip()
    if not text:
        return queryset
    condition = Q(full_name__icontains=text)
    digits = "".join(ch for ch in text if ch.isdigit())
    if digits.startswith("254"):
        digits = digits[3:]
    elif digits.startswith("0"):
        digits = digits[1:]
    if len(digits) >= 3:
        condition |= Q(phone__contains=digits)
    return queryset.filter(condition)


@front_desk
def customer_list(request):
    query = request.GET.get("q", "").strip()
    matches = _search(Customer.objects.all(), query)
    total = matches.count()
    return render(
        request,
        "pos/customers.html",
        {
            "customers": list(matches[:LIST_LIMIT]),
            "query": query,
            "total": total,
            "limited": total > LIST_LIMIT,
            "limit": LIST_LIMIT,
        },
    )


@front_desk
def customer_new(request):
    if request.method == "POST":
        form = CustomerForm(request.POST)
        if form.is_valid():
            customer = form.save()
            messages.success(request, f"Added {customer.full_name}.")
            return redirect("pos:customer_detail", pk=customer.pk)
    else:
        form = CustomerForm()
    return render(request, "pos/customer_form.html", {"form": form, "customer": None})


@front_desk
def customer_detail(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    paid = Ticket.objects.filter(customer=customer, status=Ticket.Status.PAID)
    visits = list(
        paid.annotate(spent=Sum("items__amount_charged")).order_by("-closed_at")[:10]
    )
    context = {
        "customer": customer,
        "visits": visits,
        "visit_count": paid.count(),
        "total_spent": paid.aggregate(spent=Sum("items__amount_charged"))["spent"] or 0,
        "last_visit": visits[0].closed_at if visits else None,
        "open_tickets": customer.tickets.filter(status=Ticket.Status.OPEN),
    }
    return render(request, "pos/customer_detail.html", context)


@front_desk
def customer_edit(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    customer_name = customer.full_name
    if request.method == "POST":
        form = CustomerForm(request.POST, instance=customer)
        if form.is_valid():
            customer = form.save()
            messages.success(request, f"Saved {customer.full_name}.")
            return redirect("pos:customer_detail", pk=customer.pk)
    else:
        form = CustomerForm(instance=customer)
    return render(
        request,
        "pos/customer_form.html",
        {"form": form, "customer": customer, "customer_name": customer_name},
    )


@front_desk
@require_POST
def customer_ticket(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    ticket = Ticket.objects.create(customer=customer, created_by=request.user)
    return redirect("pos:ticket_detail", pk=ticket.pk)