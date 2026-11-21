from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from sales.models import Ticket, TicketItem

ALLOWED_DAYS = (7, 14, 30)


def _short(amount):
    """12400 -> '12.4k', 850 -> '850', 0 -> ''."""
    if amount <= 0:
        return ""
    if amount >= 1000:
        thousands = (amount / Decimal(1000)).quantize(Decimal("0.1"))
        return f"{thousands:f}".rstrip("0").rstrip(".") + "k"
    return str(int(amount))


def takings_chart(raw_days=None):
    """Money from finished tickets, one bar per day, ending today."""
    try:
        days = int(raw_days)
    except (TypeError, ValueError):
        days = 7
    if days not in ALLOWED_DAYS:
        days = 7

    today = timezone.localdate()
    start = today - timedelta(days=days - 1)

    paid = Ticket.objects.filter(
        status=Ticket.Status.PAID,
        closed_at__date__gte=start,
        closed_at__date__lte=today,
    )
    money = {
        row["day"]: row["total"]
        for row in TicketItem.objects.filter(ticket__in=paid)
        .annotate(day=TruncDate("ticket__closed_at"))
        .values("day")
        .annotate(total=Sum("amount_charged"))
        .order_by()
    }
    counts = {
        row["day"]: row["n"]
        for row in paid.annotate(day=TruncDate("closed_at"))
        .values("day")
        .annotate(n=Count("id"))
        .order_by()
    }

    rows = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        total = money.get(day) or Decimal("0.00")
        rows.append(
            {
                "day": day,
                "total": total,
                "tickets": counts.get(day, 0),
                "label": _short(total),
                "is_today": day == today,
                "percent": 0,
            }
        )

    top = max((row["total"] for row in rows), default=Decimal("0"))
    if top > 0:
        for row in rows:
            if row["total"] > 0:
                row["percent"] = max(3, int(row["total"] / top * 100))

    total = sum((row["total"] for row in rows), Decimal("0.00"))
    best = max(rows, key=lambda r: r["total"]) if top > 0 else None
    return {
        "days": days,
        "options": ALLOWED_DAYS,
        "rows": rows,
        "total": total,
        "average": (total / days).quantize(Decimal("0.01")),
        "best": best,
        "tickets": sum(row["tickets"] for row in rows),
    }