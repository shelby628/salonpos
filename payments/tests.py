from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from config.test_helpers import (
    add_item,
    make_owner,
    make_service,
    make_stylist,
    make_ticket,
    make_user,
)
from payments.models import Payment
from sales.models import Ticket


def pay_cash(ticket, user, amount):
    return Payment.objects.create(
        ticket=ticket,
        method=Payment.Method.CASH,
        amount=Decimal(amount),
        received_by=user,
    )


class TotalsTests(TestCase):
    def setUp(self):
        self.reception = make_user("reception")
        self.mary = make_stylist("mary")

    def test_total_paid_and_balance(self):
        ticket = make_ticket(self.reception)
        add_item(ticket, self.mary, charged="300.00")
        add_item(ticket, self.mary, charged="250.50")
        pay_cash(ticket, self.reception, "200.00")
        self.assertEqual(ticket.total, Decimal("550.50"))
        self.assertEqual(ticket.amount_paid, Decimal("200.00"))
        self.assertEqual(ticket.balance, Decimal("350.50"))

    def test_empty_ticket_is_zero(self):
        ticket = make_ticket(self.reception)
        self.assertEqual(ticket.total, Decimal("0.00"))
        self.assertEqual(ticket.balance, Decimal("0.00"))


class CommissionTests(TestCase):
    def setUp(self):
        self.reception = make_user("reception")
        self.mary = make_stylist("mary", rate="40.00")

    def test_commission_is_percent_of_amount_charged(self):
        ticket = make_ticket(self.reception)
        item = add_item(ticket, self.mary, charged="300.00")
        self.assertEqual(item.commission_amount, Decimal("120.00"))

    def test_discount_lowers_commission(self):
        ticket = make_ticket(self.reception)
        service = make_service(price="300.00")
        item = add_item(ticket, self.mary, service=service, charged="250.00")
        self.assertEqual(item.list_price, Decimal("300.00"))
        self.assertEqual(item.commission_amount, Decimal("100.00"))

    def test_later_changes_do_not_rewrite_old_tickets(self):
        ticket = make_ticket(self.reception)
        service = make_service(price="300.00")
        item = add_item(ticket, self.mary, service=service)

        self.mary.commission_rate = Decimal("50.00")
        self.mary.save()
        service.price = Decimal("999.00")
        service.save()

        item.refresh_from_db()
        self.assertEqual(item.commission_rate, Decimal("40.00"))
        self.assertEqual(item.list_price, Decimal("300.00"))
        self.assertEqual(item.commission_amount, Decimal("120.00"))

    def test_half_cents_round_up(self):
        half = make_stylist("half", rate="50.00")
        ticket = make_ticket(self.reception)
        item = add_item(ticket, half, charged="0.01")
        self.assertEqual(item.commission_amount, Decimal("0.01"))

    def test_ticket_total_commission_adds_up(self):
        ticket = make_ticket(self.reception)
        add_item(ticket, self.mary, charged="300.00")
        add_item(ticket, self.mary, charged="100.00")
        self.assertEqual(ticket.total_commission, Decimal("160.00"))


class CloseTests(TestCase):
    def setUp(self):
        self.reception = make_user("reception")
        self.mary = make_stylist("mary")

    def test_cannot_close_without_services(self):
        ticket = make_ticket(self.reception)
        with self.assertRaises(ValidationError):
            ticket.close(self.reception)

    def test_cannot_close_with_balance_left(self):
        ticket = make_ticket(self.reception)
        add_item(ticket, self.mary, charged="300.00")
        pay_cash(ticket, self.reception, "100.00")
        with self.assertRaises(ValidationError):
            ticket.close(self.reception)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.Status.OPEN)

    def test_close_when_fully_paid(self):
        ticket = make_ticket(self.reception)
        add_item(ticket, self.mary, charged="300.00")
        pay_cash(ticket, self.reception, "300.00")
        ticket.close(self.reception)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.Status.PAID)
        self.assertEqual(ticket.closed_by, self.reception)
        self.assertIsNotNone(ticket.closed_at)

    def test_cannot_close_twice(self):
        ticket = make_ticket(self.reception)
        add_item(ticket, self.mary, charged="300.00")
        pay_cash(ticket, self.reception, "300.00")
        ticket.close(self.reception)
        with self.assertRaises(ValidationError):
            ticket.close(self.reception)


class VoidTests(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.reception = make_user("reception")

    def test_void_needs_a_real_reason(self):
        ticket = make_ticket(self.reception)
        with self.assertRaises(ValidationError):
            ticket.void(self.owner, "no")
        with self.assertRaises(ValidationError):
            ticket.void(self.owner, "     ")
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.Status.OPEN)

    def test_void_records_who_when_and_why(self):
        ticket = make_ticket(self.reception)
        ticket.void(self.owner, "  Made by mistake  ")
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.Status.VOID)
        self.assertEqual(ticket.voided_by, self.owner)
        self.assertEqual(ticket.void_reason, "Made by mistake")
        self.assertIsNotNone(ticket.voided_at)

    def test_cannot_void_twice(self):
        ticket = make_ticket(self.reception)
        ticket.void(self.owner, "Made by mistake")
        with self.assertRaises(ValidationError):
            ticket.void(self.owner, "Another reason")