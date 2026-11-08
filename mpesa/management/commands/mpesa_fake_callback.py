import json
import random
import string

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.test import Client

from mpesa.models import MpesaRequest


class Command(BaseCommand):
    help = "Send our own mailbox a FAKE Safaricom result (sandbox testing only)."

    def add_arguments(self, parser):
        parser.add_argument("--request", type=int, required=True)
        parser.add_argument(
            "--result", choices=["success", "cancel", "fail"], required=True
        )
        parser.add_argument("--receipt", default="")

    def handle(self, *args, **options):
        if settings.MPESA_ENV != "sandbox":
            raise CommandError("This test only runs when MPESA_ENV=sandbox.")

        try:
            mpesa = MpesaRequest.objects.get(pk=options["request"])
        except MpesaRequest.DoesNotExist:
            raise CommandError("There is no M-Pesa request with that number.")
        if not mpesa.checkout_request_id:
            raise CommandError("That request never got an ID from Safaricom.")

        callback = {
            "MerchantRequestID": mpesa.merchant_request_id,
            "CheckoutRequestID": mpesa.checkout_request_id,
        }
        if options["result"] == "success":
            receipt = options["receipt"] or "TEST" + "".join(
                random.choices(string.ascii_uppercase + string.digits, k=6)
            )
            callback.update(
                {
                    "ResultCode": 0,
                    "ResultDesc": "The service request is processed successfully.",
                    "CallbackMetadata": {
                        "Item": [
                            {"Name": "Amount", "Value": float(mpesa.amount)},
                            {"Name": "MpesaReceiptNumber", "Value": receipt},
                            {"Name": "PhoneNumber", "Value": int(mpesa.phone)},
                        ]
                    },
                }
            )
        elif options["result"] == "cancel":
            callback.update(
                {"ResultCode": 1032, "ResultDesc": "Request cancelled by user"}
            )
        else:
            callback.update(
                {
                    "ResultCode": 1,
                    "ResultDesc": "The balance is insufficient for the transaction.",
                }
            )

        http = Client(HTTP_HOST="127.0.0.1")
        url = f"/mpesa/callback/{settings.MPESA_CALLBACK_SECRET}/"
        response = http.post(
            url,
            data=json.dumps({"Body": {"stkCallback": callback}}),
            content_type="application/json",
        )

        mpesa.refresh_from_db()
        self.stdout.write(f"Our mailbox answered: HTTP {response.status_code}")
        self.stdout.write(f"Request status: {mpesa.get_status_display()}")
        if mpesa.mpesa_receipt:
            self.stdout.write(f"Receipt: {mpesa.mpesa_receipt}")
        if mpesa.result_desc:
            self.stdout.write(f"Note: {mpesa.result_desc}")