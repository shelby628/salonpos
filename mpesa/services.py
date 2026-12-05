import logging
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from customers.models import normalize_phone
from payments.models import Payment
from sales.models import Ticket

from . import client
from .client import MpesaError
from .models import MpesaRequest

logger = logging.getLogger(__name__)

RECENT = timedelta(minutes=2)
CANCELLED_CODE = 1032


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


def _metadata(callback):
    items = (callback.get("CallbackMetadata") or {}).get("Item") or []
    return {
        item.get("Name"): item.get("Value")
        for item in items
        if isinstance(item, dict)
    }


def _record_payment(request, paid_amount, receipt):
    """On a successful result, create the Payment, or flag the request for review."""
    try:
        paid = Decimal(str(paid_amount))
    except (InvalidOperation, TypeError):
        paid = None

    duplicate = bool(receipt) and (
        MpesaRequest.objects.filter(mpesa_receipt=receipt)
        .exclude(pk=request.pk)
        .exists()
    )
    if not duplicate:
        request.mpesa_receipt = receipt

    problem = None
    if paid is None or paid != request.amount:
        problem = f"Amount received ({paid_amount}) differs from the request."
    elif not receipt:
        problem = "No receipt code in the result."
    elif duplicate:
        problem = "This receipt code was already used."

    if problem is None:
        payment = Payment(
            ticket=request.ticket,
            method=Payment.Method.MPESA,
            amount=paid,
            mpesa_code=receipt,
            received_by=request.requested_by,
        )
        try:
            payment.full_clean()
        except ValidationError as error:
            problem = " ".join(error.messages)
        else:
            payment.save()
            request.payment = payment
            request.status = MpesaRequest.Status.PAID
            return

    request.status = MpesaRequest.Status.REVIEW
    request.result_desc = f"{request.result_desc} | {problem}"[:255]


@transaction.atomic
def apply_callback(data):
    """Record Safaricom's result for a payment request. Safe to call twice."""
    callback = (data.get("Body") or {}).get("stkCallback") or {}
    checkout_id = callback.get("CheckoutRequestID")
    if not checkout_id:
        logger.warning("M-Pesa callback without a CheckoutRequestID")
        return None

    try:
        request = MpesaRequest.objects.select_for_update().get(
            checkout_request_id=checkout_id
        )
    except MpesaRequest.DoesNotExist:
        logger.warning("M-Pesa callback for an unknown request: %s", checkout_id)
        return None

    if request.is_final:
        return request  # already handled, ignore the repeat

    request.callback_raw = data
    try:
        code = int(callback.get("ResultCode"))
    except (TypeError, ValueError):
        code = None
    request.result_code = code
    request.result_desc = str(callback.get("ResultDesc", ""))[:255]

    if code == 0:
        request.ticket = Ticket.objects.select_for_update().get(
            pk=request.ticket_id
        )
        details = _metadata(callback)
        receipt = str(details.get("MpesaReceiptNumber", "")).strip().upper()
        _record_payment(request, details.get("Amount"), receipt)
    elif code == CANCELLED_CODE:
        request.status = MpesaRequest.Status.CANCELLED
    else:
        request.status = MpesaRequest.Status.FAILED

    request.save()
    return request