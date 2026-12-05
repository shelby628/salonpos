from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Count, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.db import transaction
from django.urls import reverse
from .charts import stylist_chart, takings_chart


from mpesa.client import MpesaError
from mpesa.models import MpesaRequest
from mpesa.services import start_stk_push
from payments.models import Payment, StylistPayout
from sales.models import Ticket, TicketItem
from services.models import Service

from .decorators import front_desk, owner_only
from .forms import PaymentForm, TicketItemForm

MPESA_WAIT = timedelta(minutes=2)


@front_desk
def home(request):
    open_tickets = (
        Ticket.objects.filter(status=Ticket.Status.OPEN)
        .select_related("customer")
        .prefetch_related("items__service", "items__stylist")
        .order_by("created_at")
    )

    today_date = timezone.localdate()
    done = Ticket.objects.filter(status=Ticket.Status.PAID, closed_at__date=today_date)
    done_payments = Payment.objects.filter(ticket__in=done)
    today = {
        "tickets": done.count(),
        "money": _money(TicketItem.objects.filter(ticket__in=done), "amount_charged"),
        "cash": _money(done_payments.filter(method=Payment.Method.CASH), "amount"),
        "mpesa": _money(done_payments.filter(method=Payment.Method.MPESA), "amount"),
        "open_count": open_tickets.count(),
        "open_money": _money(
            TicketItem.objects.filter(ticket__status=Ticket.Status.OPEN),
            "amount_charged",
        ),
    }
    return render(
        request,
        "pos/home.html",
                {
            "open_tickets": open_tickets,
            "today": today,
            "today_date": today_date,
            "chart": takings_chart(request.GET.get("days")),
        },
    )


@front_desk
@require_POST
def ticket_new(request):
    ticket = Ticket.objects.create(created_by=request.user)
    return redirect("pos:ticket_detail", pk=ticket.pk)


@front_desk
def ticket_detail(request, pk):
    ticket = get_object_or_404(Ticket.objects.select_related("customer"), pk=pk)
    is_open = ticket.status == Ticket.Status.OPEN

    if request.method == "POST":
        with transaction.atomic():
            Ticket.objects.select_for_update().get(pk=ticket.pk)
            ticket.refresh_from_db()
            if ticket.status != Ticket.Status.OPEN:
                messages.error(request, "This ticket is closed. No more services can be added.")
                return redirect("pos:ticket_detail", pk=ticket.pk)
            form = TicketItemForm(request.POST)
            if form.is_valid():
                item = form.save(commit=False)
                item.ticket = ticket
                item.save()
                messages.success(request, f"Added {item.service.name}.")
                return redirect("pos:ticket_detail", pk=ticket.pk)
    else:
        form = TicketItemForm()

    service_prices = {
        str(service.pk): str(service.price)
        for service in Service.objects.filter(is_active=True)
    }

    balance = ticket.balance
    mpesa_waiting = ticket.mpesa_requests.filter(
        status=MpesaRequest.Status.PENDING,
        created_at__gte=timezone.now() - MPESA_WAIT,
    ).first()

    context = {
        "ticket": ticket,
        "is_open": is_open,
        "form": form,
        "payment_form": PaymentForm(initial={"amount": balance}),
        "service_prices": service_prices,
        "items": ticket.items.select_related("service", "stylist"),
        "payments": ticket.payments.select_related("received_by"),
        "mpesa_enabled": bool(settings.MPESA_CONSUMER_KEY and settings.MPESA_SHORTCODE),
        "mpesa_waiting": mpesa_waiting,
        "mpesa_phone": ticket.customer.phone if ticket.customer else "",
        "mpesa_amount": int(balance) if balance >= 1 else "",
    }
    return render(request, "pos/ticket_detail.html", context)


@front_desk
@require_POST
def item_remove(request, pk, item_pk):
    with transaction.atomic():
        ticket = get_object_or_404(
            Ticket.objects.select_for_update(),
            pk=pk,
            status=Ticket.Status.OPEN,
        )
        item = get_object_or_404(ticket.items, pk=item_pk)
        if ticket.total - item.amount_charged < ticket.amount_paid:
            messages.error(
                request,
                "You can't remove this service because payments already taken "
                "would be more than the new total.",
            )
        else:
            item.delete()
            messages.success(request, f"Removed {item.service.name}.")
    return redirect("pos:ticket_detail", pk=ticket.pk)


@front_desk
@require_POST
def payment_add(request, pk):
    with transaction.atomic():
        ticket = get_object_or_404(
            Ticket.objects.select_for_update(),
            pk=pk,
            status=Ticket.Status.OPEN,
        )
        form = PaymentForm(request.POST, instance=Payment(ticket=ticket))
        if form.is_valid():
            payment = form.save(commit=False)
            payment.received_by = request.user
            payment.save()
            messages.success(
                request,
                f"Recorded {payment.get_method_display()} KSh {payment.amount}.",
            )
        else:
            for errors in form.errors.values():
                for error in errors:
                    messages.error(request, error)
    return redirect("pos:ticket_detail", pk=ticket.pk)


@front_desk
@require_POST
def ticket_close(request, pk):
    ticket = get_object_or_404(Ticket, pk=pk)
    try:
        ticket.close(request.user)
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
        return redirect("pos:ticket_detail", pk=ticket.pk)
    messages.success(request, f"Ticket {ticket.pk} closed.")
    return redirect("pos:home")


@owner_only
@require_POST
def ticket_void(request, pk):
    ticket = get_object_or_404(Ticket, pk=pk)
    try:
        ticket.void(request.user, request.POST.get("reason", ""))
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
    else:
       messages.success(request, f"Ticket {ticket.pk} voided.")
    return redirect("pos:ticket_detail", pk=ticket.pk)


@front_desk
@require_POST
def mpesa_start(request, pk):
    ticket = get_object_or_404(Ticket, pk=pk, status=Ticket.Status.OPEN)
    try:
        mpesa = start_stk_push(
            ticket=ticket,
            phone=request.POST.get("phone", ""),
            amount=request.POST.get("amount", ""),
            user=request.user,
        )
    except MpesaError as error:
        messages.error(request, str(error))
    else:
        messages.success(
            request,
            f"Payment request sent to {mpesa.phone}. Waiting for the customer.",
        )
    return redirect("pos:ticket_detail", pk=ticket.pk)


@front_desk
def mpesa_status(request, pk, req_pk):
    mpesa = get_object_or_404(MpesaRequest, pk=req_pk, ticket_id=pk)
    return JsonResponse(
        {
            "status": mpesa.status,
            "label": mpesa.get_status_display(),
            "detail": mpesa.result_desc,
            "receipt": mpesa.mpesa_receipt,
        }
    )


def _money(queryset, field):
    return queryset.aggregate(total=Sum(field))["total"] or Decimal("0.00")

@owner_only
def mpesa_review(request):
    review_list = (
               MpesaRequest.objects.filter(
            status=MpesaRequest.Status.REVIEW, resolved_at__isnull=True
        )
        .select_related("ticket", "requested_by")
        .order_by("created_at")
    )
    return render(request, "pos/mpesa_review.html", {"review_list": review_list})


@owner_only
@require_POST
def mpesa_resolve(request, pk):
    note = request.POST.get("note", "").strip()[:255]
    if not note:
        messages.error(request, "Please write a short note about what you did.")
        return redirect("pos:mpesa_review")

    with transaction.atomic():
        mpesa = get_object_or_404(MpesaRequest.objects.select_for_update(), pk=pk)
        if mpesa.status != MpesaRequest.Status.REVIEW or mpesa.resolved_at:
            messages.error(request, "That payment has already been dealt with.")
        else:
            mpesa.resolved_at = timezone.now()
            mpesa.resolved_by = request.user
            mpesa.resolution_note = note
            mpesa.save(
                update_fields=[
                    "resolved_at",
                    "resolved_by",
                    "resolution_note",
                    "updated_at",
                ]
            )
            messages.success(request, "Marked as resolved.")
    return redirect("pos:mpesa_review")


@owner_only
def daily_report(request):
    try:
        day = date.fromisoformat(request.GET.get("date", ""))
    except ValueError:
        day = timezone.localdate()

    tickets = Ticket.objects.filter(status=Ticket.Status.PAID, closed_at__date=day)
    items = TicketItem.objects.filter(ticket__in=tickets).select_related(
        "service", "stylist"
    )
    payments = Payment.objects.filter(ticket__in=tickets)

    revenue = _money(items, "amount_charged")
    cash = _money(payments.filter(method=Payment.Method.CASH), "amount")
    mpesa = _money(payments.filter(method=Payment.Method.MPESA), "amount")

    service_rows = (
        items.values("service__name")
        .annotate(count=Count("id"), total=Sum("amount_charged"))
        .order_by("-total")
    )

    stylist_data = {}
    for item in items:
        row = stylist_data.setdefault(
            item.stylist_id,
            {
                "name": str(item.stylist),
                "count": 0,
                "total": Decimal("0.00"),
                "commission": Decimal("0.00"),
            },
        )
        row["count"] += 1
        row["total"] += item.amount_charged
        row["commission"] += item.commission_amount
    stylist_rows = sorted(stylist_data.values(), key=lambda r: r["total"], reverse=True)
    total_commission = sum((r["commission"] for r in stylist_rows), Decimal("0.00"))

    price_changes = [i for i in items if i.amount_charged != i.list_price]

    context = {
        "day": day,
        "tickets_count": tickets.count(),
        "services_count": items.count(),
        "revenue": revenue,
        "cash": cash,
        "mpesa": mpesa,
        "service_rows": service_rows,
        "stylist_rows": stylist_rows,
        "total_commission": total_commission,
        "after_commission": revenue - total_commission,
        "price_changes": price_changes,
        "stylist_chart": stylist_chart(request.GET.get("days")),
    }
    return render(request, "pos/daily_report.html", context)



def _parse_day(source):
    try:
        return date.fromisoformat(source.get("date", ""))
    except ValueError:
        return timezone.localdate()


def _earnings_for(day):
    """What each stylist earned from tickets closed on this day."""
    tickets = Ticket.objects.filter(status=Ticket.Status.PAID, closed_at__date=day)
    items = TicketItem.objects.filter(ticket__in=tickets).select_related("stylist")
    rows = {}
    for item in items:
        row = rows.setdefault(
            item.stylist_id,
            {
                "stylist_id": item.stylist_id,
                "name": str(item.stylist),
                "count": 0,
                "total": Decimal("0.00"),
                "commission": Decimal("0.00"),
            },
        )
        row["count"] += 1
        row["total"] += item.amount_charged
        row["commission"] += item.commission_amount
    return rows, items


@owner_only
def end_of_day(request):
    day = _parse_day(request.GET)
    rows, items = _earnings_for(day)

    paid_map = {
        r["stylist"]: r["total"]
        for r in StylistPayout.objects.filter(day=day)
        .values("stylist")
        .annotate(total=Sum("amount"))
        .order_by()
    }

    stylist_rows = []
    for row in rows.values():
        row["paid"] = paid_map.get(row["stylist_id"], Decimal("0.00"))
        row["owed"] = row["commission"] - row["paid"]
        stylist_rows.append(row)
    stylist_rows.sort(key=lambda r: r["commission"], reverse=True)

    revenue = sum((r["total"] for r in stylist_rows), Decimal("0.00"))
    total_commission = sum((r["commission"] for r in stylist_rows), Decimal("0.00"))
    still_to_pay = sum(
        (r["owed"] for r in stylist_rows if r["owed"] > 0), Decimal("0.00")
    )
    open_total = _money(
        TicketItem.objects.filter(ticket__status=Ticket.Status.OPEN),
        "amount_charged",
    )

    context = {
        "day": day,
        "stylist_rows": stylist_rows,
        "revenue": revenue,
        "total_commission": total_commission,
        "shop_keeps": revenue - total_commission,
        "still_to_pay": still_to_pay,
        "open_total": open_total,
        "is_today": day == timezone.localdate(),
        "chart": takings_chart(request.GET.get("days")),
    }
    return render(request, "pos/end_of_day.html", context)


@owner_only
@require_POST
def payout_add(request):
    day = _parse_day(request.POST)
    back = f"{reverse('pos:end_of_day')}?date={day.isoformat()}"

    try:
        stylist_id = int(request.POST.get("stylist", ""))
        expected = Decimal(request.POST.get("amount", ""))
    except (ValueError, ArithmeticError):
        messages.error(request, "Something was wrong with that request. Try again.")
        return redirect(back)

    with transaction.atomic():
        rows, _ = _earnings_for(day)
        row = rows.get(stylist_id)
        if row is None:
            messages.error(request, "That stylist has no earnings for this day.")
            return redirect(back)

        already = StylistPayout.objects.filter(
            stylist_id=stylist_id, day=day
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        owed = row["commission"] - already

        if owed <= 0:
            messages.error(request, f"{row['name']} has already been paid.")
        elif owed != expected:
            messages.error(
                request,
                "The figures changed. Check the screen and press the button again.",
            )
        else:
            StylistPayout.objects.create(
                stylist_id=stylist_id,
                day=day,
                amount=owed,
                paid_by=request.user,
            )
            messages.success(request, f"Marked {row['name']} as paid KSh {owed}.")
    return redirect(back)