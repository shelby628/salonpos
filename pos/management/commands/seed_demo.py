import random
import string
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from customers.models import Customer
from mpesa.models import MpesaRequest
from payments.models import Payment, StylistPayout
from sales.models import Ticket, TicketItem
from services.models import Service, ServiceCategory

User = get_user_model()

PREFIX = "demo_"
FAKE_PHONE_START = "+2547000000"

# (category, name, price)
SERVICES = [
    ("Hair", "Wash & blow-dry", "300"),
    ("Hair", "Cornrows", "500"),
    ("Hair", "Braids", "1200"),
    ("Hair", "Relaxer", "800"),
    ("Hair", "Haircut", "150"),
    ("Nails", "Manicure", "200"),
    ("Nails", "Gel nails", "300"),
    ("Nails", "Pedicure", "350"),
]
WEIGHTS = [5, 4, 2, 2, 3, 3, 4, 2]
STYLISTS = [
    ("demo_mary", "Mary", "Wanjiru"),
    ("demo_jane", "Jane", "Akinyi"),
    ("demo_grace", "Grace", "Njeri"),
]
CUSTOMERS = [
    "Faith W.", "Lucy A.", "Esther M.", "Ruth K.",
    "Sharon O.", "Mercy N.", "Joy C.", "Linet P.",
]


class Command(BaseCommand):
    help = "Fill the database with made-up demo data (for screenshots and demos)."

    def add_arguments(self, parser):
        parser.add_argument("--clear", action="store_true", help="Remove the demo data.")
        parser.add_argument("--force", action="store_true", help="Allow running when DEBUG is off. Never use on the host.")
        parser.add_argument("--password", default="Demo-Pass-2026", help="Password for the demo owner and receptionist.")

    def handle(self, *args, **options):
        if not settings.DEBUG and not options["force"]:
            raise CommandError(
                "DEBUG is off, so this command refuses to run. "
                "On your own laptop you can add --force. Never use it on the host."
            )
        with transaction.atomic():
            if options["clear"]:
                self.clear()
                self.stdout.write(self.style.SUCCESS("Demo data removed."))
                return
            if User.objects.filter(username__startswith=PREFIX).exists():
                raise CommandError("Demo data already exists. Run with --clear first.")
            self.seed(options["password"])

    # ---------- helpers ----------
    @staticmethod
    def at(day, hour, minute):
        return timezone.make_aware(datetime.combine(day, time(hour, minute)))

    @staticmethod
    def new_code(rng, used):
        alphabet = string.ascii_uppercase + string.digits
        while True:
            code = "DEMO" + "".join(rng.choices(alphabet, k=6))
            if code not in used and not Payment.objects.filter(mpesa_code=code).exists():
                used.add(code)
                return code

    @staticmethod
    def make_ticket(created, items, customer, creator):
        ticket = Ticket.objects.create(created_by=creator, customer=customer)
        made = []
        for service, stylist, charged in items:
            made.append(
                TicketItem.objects.create(
                    ticket=ticket, service=service, stylist=stylist, amount_charged=charged
                )
            )
        Ticket.objects.filter(pk=ticket.pk).update(created_at=created)
        return ticket, made

    # ---------- remove ----------
    def clear(self):
        tickets = Ticket.objects.filter(created_by__username__startswith=PREFIX)
        MpesaRequest.objects.filter(ticket__in=tickets).delete()
        Payment.objects.filter(ticket__in=tickets).delete()
        tickets.delete()
        StylistPayout.objects.filter(stylist__username__startswith=PREFIX).delete()
        Customer.objects.filter(phone__startswith=FAKE_PHONE_START).delete()
        User.objects.filter(username__startswith=PREFIX).delete()

    # ---------- create ----------
    def seed(self, password):
        rng = random.Random(2026)
        now = timezone.now()
        today = timezone.localdate()

        owner = User.objects.create_user(
            username="demo_owner", password=password, role=User.Role.OWNER,
            first_name="Demo", last_name="Owner", commission_rate=Decimal("0.00"),
        )
        reception = User.objects.create_user(
            username="demo_reception", password=password, role=User.Role.RECEPTIONIST,
            first_name="Demo", last_name="Reception", commission_rate=Decimal("0.00"),
        )
        stylists = [
            User.objects.create_user(
                username=username, password=None, role=User.Role.STYLIST, is_stylist=True,
                first_name=first, last_name=last, commission_rate=Decimal("40.00"),
            )
            for username, first, last in STYLISTS
        ]
        customers = [
            Customer.objects.create(full_name=name, phone=f"{FAKE_PHONE_START}{i:02d}")
            for i, name in enumerate(CUSTOMERS, start=1)
        ]
        services = []
        for category_name, name, price in SERVICES:
            category, _ = ServiceCategory.objects.get_or_create(name=category_name)
            service, _ = Service.objects.get_or_create(
                category=category, name=name, defaults={"price": Decimal(price)}
            )
            services.append(service)

        used_codes = set()
        earned = {}  # (day, stylist id) -> commission

        # Finished tickets for the last 14 days
        for offset in range(13, -1, -1):
            day = today - timedelta(days=offset)
            if offset == 0:
                earliest, latest = self.at(day, 8, 0), now - timedelta(minutes=45)
                count = rng.randint(3, 5)
            else:
                earliest, latest = self.at(day, 8, 0), self.at(day, 20, 0)
                count = rng.randint(8, 12) if day.weekday() >= 5 else rng.randint(5, 9)
            if latest <= earliest:
                continue
            span = int((latest - earliest).total_seconds() // 60)

            for _ in range(count):
                created = earliest + timedelta(minutes=rng.randint(0, span))
                closed = min(created + timedelta(minutes=rng.randint(30, 90)), now - timedelta(minutes=5))

                items = []
                for _ in range(rng.choice([1, 1, 2, 2, 3])):
                    service = rng.choices(services, weights=WEIGHTS)[0]
                    charged = service.price
                    if rng.random() < 0.08:
                        charged = max(Decimal("0.00"), service.price - Decimal("50"))
                    items.append((service, rng.choice(stylists), charged))
                customer = rng.choice(customers) if rng.random() < 0.4 else None

                ticket, made = self.make_ticket(created, items, customer, reception)
                total = ticket.total

                roll = rng.random()
                if roll < 0.55:
                    parts = [(Payment.Method.CASH, total)]
                elif roll < 0.90:
                    parts = [(Payment.Method.MPESA, total)]
                else:
                    cash = total // 2
                    parts = [(Payment.Method.CASH, cash), (Payment.Method.MPESA, total - cash)]
                for method, amount in parts:
                    if amount <= 0:
                        continue
                    code = self.new_code(rng, used_codes) if method == Payment.Method.MPESA else ""
                    payment = Payment.objects.create(
                        ticket=ticket, method=method, amount=amount,
                        mpesa_code=code, received_by=reception,
                    )
                    Payment.objects.filter(pk=payment.pk).update(created_at=closed)
                Ticket.objects.filter(pk=ticket.pk).update(
                    status=Ticket.Status.PAID, closed_at=closed, closed_by=reception
                )

                closed_day = timezone.localtime(closed).date()
                for item in made:
                    key = (closed_day, item.stylist_id)
                    earned[key] = earned.get(key, Decimal("0.00")) + item.commission_amount

        # Earlier days: the owner has already paid the stylists
        for (day, stylist_id), amount in earned.items():
            if day >= today:
                continue
            payout = StylistPayout.objects.create(
                stylist_id=stylist_id, day=day, amount=amount, paid_by=owner
            )
            StylistPayout.objects.filter(pk=payout.pk).update(paid_at=self.at(day, 21, 30))

        # Open tickets for the home screen
        for minutes_ago in (15, 50, 95):
            items = [
                (service, rng.choice(stylists), service.price)
                for service in rng.sample(services, rng.choice([1, 2, 3]))
            ]
            customer = rng.choice(customers) if rng.random() < 0.5 else None
            self.make_ticket(now - timedelta(minutes=minutes_ago), items, customer, reception)

        # One open ticket with a paid M-Pesa request, for the screenshot
        by_name = {s.name: s for s in services}
        braids, wash = by_name["Braids"], by_name["Wash & blow-dry"]
        ticket, _ = self.make_ticket(
            now - timedelta(minutes=35),
            [(braids, stylists[0], braids.price), (wash, stylists[1], wash.price)],
            customers[0],
            reception,
        )
        code = self.new_code(rng, used_codes)
        payment = Payment.objects.create(
            ticket=ticket, method=Payment.Method.MPESA, amount=ticket.total,
            mpesa_code=code, received_by=reception,
        )
        MpesaRequest.objects.create(
            ticket=ticket, phone="254700000001", amount=ticket.total,
            status=MpesaRequest.Status.PAID,
            merchant_request_id="demo-merchant-0001",
            checkout_request_id="ws_CO_DEMO_0001",
            result_code=0,
            result_desc="The service request is processed successfully.",
            mpesa_receipt=code, payment=payment, requested_by=reception,
        )

        self.stdout.write(self.style.SUCCESS("Demo data created."))
        self.stdout.write(f"Owner login:        demo_owner / {password}")
        self.stdout.write(f"Receptionist login: demo_reception / {password}")