from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone

from customers.models import normalize_phone
from sales.models import Ticket

from . import client
from .client import MpesaError
from .models import MpesaRequest

RECENT = timedelta(minutes=2)


def build_callback_url():
    base = settings.MPESA_CALLBACK_BASE_URL.rstrip("/")
    if not base.startswith("https://"):
        raise MpesaError(
            "MPESA_CALLBACK_BASE_URL must be set in .env and start with https://"
        )
    if not settings.MPESA_CALLBACK_SECRET:
        raise MpesaError("MPESA_CALLBACK_SECRET is not set in .env")
    return f"{base}/mpesa/callback/{settings.MPESA_CALLBACK_SECRET}/"


def start_stk_push(*, ticket, phone, amount, user):
    """Save a waiting request, then ask Safaricom to prompt the customer."""
    try:
        amount = Decimal(str(amount))
    except InvalidOperation:
        raise MpesaError("Enter the amount as a number.")

    if ticket.status != Ticket.Status.OPEN:
        raise MpesaError("M-Pesa can only be requested on an open ticket.")
    if amount < 1 or amount != amount.to_integral_value():
        raise MpesaError("M-Pesa amounts must be whole shillings, KSh 1 or more.")
    if amount > ticket.balance:
        raise MpesaError(f"That is more than the balance (KSh {ticket.balance}).")

    try:
        phone = normalize_phone(phone).lstrip("+")
    except ValidationError as error:
        raise MpesaError(" ".join(error.messages)) from error

    waiting = ticket.mpesa_requests.filter(
        status=MpesaRequest.Status.PENDING,
        created_at__gte=timezone.now() - RECENT,
    )
    if waiting.exists():
        raise MpesaError(
            "A request is already waiting for this customer. "
            "Give her a minute before trying again."
        )

    callback_url = build_callback_url()

    request = MpesaRequest.objects.create(
        ticket=ticket, phone=phone, amount=amount, requested_by=user
    )
    try:
        data = client.stk_push(
            phone=phone,
            amount=amount,
            reference=f"Ticket{ticket.pk}"[:12],
            description="Salon",
            callback_url=callback_url,
        )
        if str(data.get("ResponseCode")) != "0":
            raise MpesaError(
                data.get("ResponseDescription") or "Safaricom did not accept the request."
            )
    except MpesaError as error:
        request.status = MpesaRequest.Status.FAILED
        request.result_desc = str(error)[:255]
        request.save(update_fields=["status", "result_desc", "updated_at"])
        raise

    request.merchant_request_id = data.get("MerchantRequestID", "")
    request.checkout_request_id = data.get("CheckoutRequestID")
    request.save(
        update_fields=["merchant_request_id", "checkout_request_id", "updated_at"]
    )
    return request