import json
from decimal import Decimal
from unittest.mock import patch

from django.test import Client, TestCase, override_settings
from django.urls import reverse

from config.test_helpers import (
    add_item,
    make_owner,
    make_stylist,
    make_ticket,
    make_user,
)
from mpesa.client import MpesaError
from mpesa.models import MpesaRequest
from mpesa.services import apply_callback, start_stk_push
from payments.models import Payment
from sales.models import Ticket


def callback_data(
    checkout_id,
    code=0,
    amount=300,
    receipt="TEST123456",
    desc="The service request is processed successfully.",
):
    """A letter shaped like the ones Safaricom sends."""
    callback = {
        "MerchantRequestID": "m-1",
        "CheckoutRequestID": checkout_id,
        "ResultCode": code,
        "ResultDesc": desc,
    }
    if code == 0:
        callback["CallbackMetadata"] = {
            "Item": [
                {"Name": "Amount", "Value": amount},
                {"Name": "MpesaReceiptNumber", "Value": receipt},
                {"Name": "PhoneNumber", "Value": 254712345678},
            ]
        }
    return {"Body": {"stkCallback": callback}}


class WaitingRequestCase(TestCase):
    """A ticket of KSh 300 with one payment request waiting for the customer."""

    def setUp(self):
        self.reception = make_user("reception")
        self.owner = make_owner()
        self.mary = make_stylist("mary")
        self.ticket = make_ticket(self.reception)
        add_item(self.ticket, self.mary, charged="300.00")
        self.request = MpesaRequest.objects.create(
            ticket=self.ticket,
            phone="254712345678",
            amount=Decimal("300"),
            requested_by=self.reception,
            checkout_request_id="ws_CO_001",
        )

    def reload(self):
        self.request.refresh_from_db()
        return self.request


class ApplyCallbackTests(WaitingRequestCase):
    def test_success_records_one_payment(self):
        apply_callback(callback_data("ws_CO_001"))
        request = self.reload()
        self.assertEqual(request.status, MpesaRequest.Status.PAID)
        self.assertEqual(request.mpesa_receipt, "TEST123456")
        self.assertEqual(Payment.objects.count(), 1)
        payment = Payment.objects.get()
        self.assertEqual(payment.method, Payment.Method.MPESA)
        self.assertEqual(payment.amount, Decimal("300"))
        self.assertEqual(payment.mpesa_code, "TEST123456")
        self.assertEqual(payment.received_by, self.reception)
        self.assertEqual(request.payment, payment)
        self.assertEqual(self.ticket.balance, Decimal("0.00"))

    def test_the_same_letter_twice_pays_once(self):
        apply_callback(callback_data("ws_CO_001"))
        apply_callback(callback_data("ws_CO_001"))
        self.assertEqual(Payment.objects.count(), 1)

    def test_a_late_failure_does_not_undo_a_payment(self):
        apply_callback(callback_data("ws_CO_001"))
        apply_callback(callback_data("ws_CO_001", code=2001))
        self.assertEqual(self.reload().status, MpesaRequest.Status.PAID)
        self.assertEqual(Payment.objects.count(), 1)

    def test_customer_cancelled(self):
        apply_callback(callback_data("ws_CO_001", code=1032, desc="Cancelled by user"))
        self.assertEqual(self.reload().status, MpesaRequest.Status.CANCELLED)
        self.assertEqual(Payment.objects.count(), 0)

    def test_other_failure(self):
        apply_callback(callback_data("ws_CO_001", code=2001, desc="Wrong PIN"))
        request = self.reload()
        self.assertEqual(request.status, MpesaRequest.Status.FAILED)
        self.assertEqual(request.result_code, 2001)
        self.assertEqual(Payment.objects.count(), 0)

    def test_wrong_amount_goes_to_review(self):
        apply_callback(callback_data("ws_CO_001", amount=100))
        request = self.reload()
        self.assertEqual(request.status, MpesaRequest.Status.REVIEW)
        self.assertIn("differs", request.result_desc)
        self.assertEqual(Payment.objects.count(), 0)

    def test_missing_receipt_goes_to_review(self):
        apply_callback(callback_data("ws_CO_001", receipt=""))
        self.assertEqual(self.reload().status, MpesaRequest.Status.REVIEW)
        self.assertEqual(Payment.objects.count(), 0)

    def test_reused_receipt_goes_to_review(self):
        apply_callback(callback_data("ws_CO_001"))

        other_ticket = make_ticket(self.reception)
        add_item(other_ticket, self.mary, charged="200.00")
        other = MpesaRequest.objects.create(
            ticket=other_ticket,
            phone="254712345678",
            amount=Decimal("200"),
            requested_by=self.reception,
            checkout_request_id="ws_CO_002",
        )
        apply_callback(callback_data("ws_CO_002", amount=200, receipt="TEST123456"))
        other.refresh_from_db()
        self.assertEqual(other.status, MpesaRequest.Status.REVIEW)
        self.assertEqual(Payment.objects.count(), 1)

    def test_payment_for_a_voided_ticket_goes_to_review(self):
        self.ticket.void(self.owner, "Made by mistake")
        apply_callback(callback_data("ws_CO_001"))
        self.assertEqual(self.reload().status, MpesaRequest.Status.REVIEW)
        self.assertEqual(Payment.objects.count(), 0)

    def test_ticket_already_paid_in_cash_goes_to_review(self):
        Payment.objects.create(
            ticket=self.ticket,
            method=Payment.Method.CASH,
            amount=Decimal("300.00"),
            received_by=self.reception,
        )
        apply_callback(callback_data("ws_CO_001"))
        self.assertEqual(self.reload().status, MpesaRequest.Status.REVIEW)
        self.assertEqual(Payment.objects.count(), 1)

    def test_unknown_request_is_ignored(self):
        self.assertIsNone(apply_callback(callback_data("ws_CO_NOPE")))
        self.assertEqual(Payment.objects.count(), 0)

    def test_letter_without_an_id_is_ignored(self):
        self.assertIsNone(apply_callback({"Body": {"stkCallback": {}}}))
        self.assertIsNone(apply_callback({}))

    def test_the_raw_letter_is_kept(self):
        data = callback_data("ws_CO_001")
        apply_callback(data)
        self.assertEqual(self.reload().callback_raw, data)


@override_settings(
    MPESA_CALLBACK_BASE_URL="https://example.test",
    MPESA_CALLBACK_SECRET="s3cret",
)
class StartPushTests(TestCase):
    def setUp(self):
        self.reception = make_user("reception")
        self.mary = make_stylist("mary")
        self.ticket = make_ticket(self.reception)
        add_item(self.ticket, self.mary, charged="300.00")
        self.accepted = {
            "ResponseCode": "0",
            "MerchantRequestID": "m-9",
            "CheckoutRequestID": "ws_CO_999",
        }

    def start(self, phone="0712 345 678", amount="300"):
        return start_stk_push(
            ticket=self.ticket, phone=phone, amount=amount, user=self.reception
        )

    @patch("mpesa.services.client.stk_push")
    def test_a_good_request_is_saved_and_sent(self, push):
        push.return_value = self.accepted
        request = self.start()
        self.assertEqual(request.status, MpesaRequest.Status.PENDING)
        self.assertEqual(request.phone, "254712345678")
        self.assertEqual(request.amount, Decimal("300"))
        self.assertEqual(request.checkout_request_id, "ws_CO_999")
        push.assert_called_once()
        self.assertEqual(
            push.call_args.kwargs["callback_url"],
            "https://example.test/mpesa/callback/s3cret/",
        )

    @patch("mpesa.services.client.stk_push")
    def test_bad_requests_never_reach_safaricom(self, push):
        cases = {
            "more than the balance": {"amount": "301"},
            "cents": {"amount": "100.50"},
            "zero": {"amount": "0"},
            "not a number": {"amount": "abc"},
            "bad phone": {"phone": "12345"},
        }
        for label, kwargs in cases.items():
            with self.subTest(case=label):
                with self.assertRaises(MpesaError):
                    self.start(**kwargs)
        push.assert_not_called()
        self.assertEqual(MpesaRequest.objects.count(), 0)

    @patch("mpesa.services.client.stk_push")
    def test_closed_ticket_is_refused(self, push):
        Payment.objects.create(
            ticket=self.ticket,
            method=Payment.Method.CASH,
            amount=Decimal("300.00"),
            received_by=self.reception,
        )
        self.ticket.close(self.reception)
        with self.assertRaises(MpesaError):
            self.start(amount="1")
        push.assert_not_called()

    @patch("mpesa.services.client.stk_push")
    def test_second_request_within_two_minutes_is_refused(self, push):
        push.return_value = self.accepted
        self.start()
        with self.assertRaises(MpesaError):
            self.start()
        self.assertEqual(push.call_count, 1)
        self.assertEqual(MpesaRequest.objects.count(), 1)

    @patch("mpesa.services.client.stk_push")
    def test_safaricom_error_marks_the_request_failed(self, push):
        push.side_effect = MpesaError("Safaricom is down")
        with self.assertRaises(MpesaError):
            self.start()
        request = MpesaRequest.objects.get()
        self.assertEqual(request.status, MpesaRequest.Status.FAILED)
        self.assertIn("down", request.result_desc)

    @patch("mpesa.services.client.stk_push")
    def test_safaricom_refusal_marks_the_request_failed(self, push):
        push.return_value = {"ResponseCode": "1", "ResponseDescription": "Rejected"}
        with self.assertRaises(MpesaError):
            self.start()
        self.assertEqual(MpesaRequest.objects.get().status, MpesaRequest.Status.FAILED)

    @patch("mpesa.services.client.stk_push")
    def test_missing_or_insecure_callback_address_is_refused(self, push):
        for base in ("", "http://example.test"):
            with self.subTest(base=base):
                with override_settings(MPESA_CALLBACK_BASE_URL=base):
                    with self.assertRaises(MpesaError):
                        self.start()
        push.assert_not_called()
        self.assertEqual(MpesaRequest.objects.count(), 0)


@override_settings(MPESA_CALLBACK_SECRET="s3cret")
class CallbackViewTests(WaitingRequestCase):
    def post(self, body, secret="s3cret"):
        return Client().post(
            f"/mpesa/callback/{secret}/",
            data=body if isinstance(body, str) else json.dumps(body),
            content_type="application/json",
        )

    def test_right_secret_is_accepted_and_applied(self):
        response = self.post(callback_data("ws_CO_001"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ResultCode": 0, "ResultDesc": "Accepted"})
        self.assertEqual(self.reload().status, MpesaRequest.Status.PAID)

    def test_wrong_secret_looks_like_a_missing_page(self):
        response = self.post(callback_data("ws_CO_001"), secret="guess")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.reload().status, MpesaRequest.Status.PENDING)
        self.assertEqual(Payment.objects.count(), 0)

    @override_settings(MPESA_CALLBACK_SECRET="")
    def test_no_secret_configured_means_nothing_is_accepted(self):
        response = self.post(callback_data("ws_CO_001"), secret="anything")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.reload().status, MpesaRequest.Status.PENDING)

    def test_only_post_is_allowed(self):
        response = Client().get("/mpesa/callback/s3cret/")
        self.assertEqual(response.status_code, 405)

    def test_broken_json_is_rejected(self):
        self.assertEqual(self.post("this is not json").status_code, 400)

    def test_json_that_is_not_an_object_is_rejected(self):
        self.assertEqual(self.post("[1, 2, 3]").status_code, 400)

class ResolveReviewTests(WaitingRequestCase):
    """The owner's "Mark as resolved" button on the review page."""

    def setUp(self):
        super().setUp()
        self.request.status = MpesaRequest.Status.REVIEW
        self.request.save()
        self.url = reverse("pos:mpesa_resolve", args=[self.request.pk])

    def test_owner_can_resolve_with_a_note(self):
        self.client.force_login(self.owner)
        self.client.post(self.url, {"note": "test payment"})
        request = self.reload()
        self.assertIsNotNone(request.resolved_at)
        self.assertEqual(request.resolved_by, self.owner)
        self.assertEqual(request.resolution_note, "test payment")
        response = self.client.get(reverse("pos:mpesa_review"))
        self.assertEqual(len(response.context["review_list"]), 0)

    def test_receptionist_cannot_resolve(self):
        self.client.force_login(self.reception)
        response = self.client.post(self.url, {"note": "sneaky"})
        self.assertEqual(response.status_code, 403)
        self.assertIsNone(self.reload().resolved_at)

    def test_an_empty_note_is_refused(self):
        self.client.force_login(self.owner)
        self.client.post(self.url, {"note": "   "})
        self.assertIsNone(self.reload().resolved_at)

    def test_resolving_twice_keeps_the_first_note(self):
        self.client.force_login(self.owner)
        self.client.post(self.url, {"note": "first note"})
        self.client.post(self.url, {"note": "second note"})
        self.assertEqual(self.reload().resolution_note, "first note")        