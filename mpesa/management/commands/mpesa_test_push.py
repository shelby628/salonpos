from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from accounts.models import User
from mpesa.client import MpesaError
from mpesa.services import start_stk_push
from sales.models import Ticket


class Command(BaseCommand):
    help = "Send a SANDBOX payment request for an open ticket (testing only)."

    def add_arguments(self, parser):
        parser.add_argument("--ticket", type=int, required=True)
        parser.add_argument("--phone", default="254708374149")
        parser.add_argument("--amount", default="1")

    def handle(self, *args, **options):
        if settings.MPESA_ENV != "sandbox":
            raise CommandError("This test only runs when MPESA_ENV=sandbox.")

        try:
            ticket = Ticket.objects.get(pk=options["ticket"])
        except Ticket.DoesNotExist:
            raise CommandError("There is no ticket with that number.")

        user = User.objects.filter(is_superuser=True).first()
        if user is None:
            raise CommandError("No owner account found.")

        try:
            request = start_stk_push(
                ticket=ticket,
                phone=options["phone"],
                amount=options["amount"],
                user=user,
            )
        except MpesaError as error:
            raise CommandError(str(error))

        self.stdout.write(
            self.style.SUCCESS(
                "Safaricom accepted the request.\n"
                f"CheckoutRequestID: {request.checkout_request_id}\n"
                f"Status: {request.get_status_display()}"
            )
        )