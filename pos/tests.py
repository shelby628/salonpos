from decimal import Decimal
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from config.test_helpers import (
    MODEL_BACKEND,
    PASSWORD,
    add_item,
    make_owner,
    make_service,
    make_stylist,
    make_ticket,
    make_user,
)
from mpesa.models import MpesaRequest
from payments.models import Payment, StylistPayout
from sales.models import Ticket, TicketItem


def closed_ticket(creator, stylist, charged):
    """A finished ticket: one service, paid in full in cash, closed."""
    ticket = make_ticket(creator)
    add_item(ticket, stylist, charged=charged)
    Payment.objects.create(
        ticket=ticket,
        method=Payment.Method.CASH,
        amount=Decimal(charged),
        received_by=creator,
    )
    ticket.close(creator)
    return ticket


class ScreenCase(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.reception = make_user("reception")
        self.stylist_login = make_user("stylistlogin", role=User.Role.STYLIST)

    def login(self, user):
        self.client.force_login(user, backend=MODEL_BACKEND)


# ---------------------------------------------------------------- who can do what


class PermissionTests(ScreenCase):
    def test_visitors_who_are_not_signed_in_go_to_the_login_page(self):
        login_url = reverse("pos:login")
        for name in ("home", "daily_report", "end_of_day"):
            with self.subTest(page=name):
                response = self.client.get(reverse(f"pos:{name}"))
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(login_url))

    def test_visitors_who_are_not_signed_in_cannot_create_tickets(self):
        response = self.client.post(reverse("pos:ticket_new"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Ticket.objects.count(), 0)

    def test_stylist_accounts_cannot_use_the_pos(self):
        self.login(self.stylist_login)
        self.assertEqual(self.client.get(reverse("pos:home")).status_code, 403)
        self.assertEqual(self.client.post(reverse("pos:ticket_new")).status_code, 403)
        self.assertEqual(Ticket.objects.count(), 0)

    def test_receptionist_can_use_the_front_desk(self):
        self.login(self.reception)
        self.assertEqual(self.client.get(reverse("pos:home")).status_code, 200)
        response = self.client.post(reverse("pos:ticket_new"))
        self.assertEqual(response.status_code, 302)
        ticket = Ticket.objects.get()
        self.assertEqual(ticket.created_by, self.reception)

    def test_receptionist_is_blocked_from_owner_only_pages(self):
        ticket = make_ticket(self.reception)
        self.login(self.reception)
        self.assertEqual(self.client.get(reverse("pos:daily_report")).status_code, 403)
        self.assertEqual(self.client.get(reverse("pos:end_of_day")).status_code, 403)
        self.assertEqual(self.client.post(reverse("pos:payout_add")).status_code, 403)
        response = self.client.post(
            reverse("pos:ticket_void", args=[ticket.pk]),
            {"reason": "Made by mistake"},
        )
        self.assertEqual(response.status_code, 403)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.Status.OPEN)

    def test_owner_can_open_everything(self):
        self.login(self.owner)
        for name in ("home", "daily_report", "end_of_day"):
            with self.subTest(page=name):
                self.assertEqual(self.client.get(reverse(f"pos:{name}")).status_code, 200)

    def test_the_menu_shows_money_pages_only_to_the_owner(self):
        self.login(self.owner)
        page = self.client.get(reverse("pos:home"))
        self.assertContains(page, reverse("pos:end_of_day"))
        self.assertContains(page, reverse("pos:daily_report"))

        self.login(self.reception)
        page = self.client.get(reverse("pos:home"))
        self.assertNotContains(page, reverse("pos:end_of_day"))
        self.assertNotContains(page, reverse("pos:daily_report"))


# ---------------------------------------------------------------- the ticket screen


class TicketScreenTests(ScreenCase):
    def setUp(self):
        super().setUp()
        self.mary = make_stylist("mary")
        self.ticket = make_ticket(self.reception)
        self.url = reverse("pos:ticket_detail", args=[self.ticket.pk])
        self.login(self.reception)

    def add_service(self, price="300.00", charged="300.00"):
        service = make_service(price=price)
        return self.client.post(
            self.url,
            {"service": service.pk, "stylist": self.mary.pk, "amount_charged": charged},
        )

    def pay(self, amount, method="cash", **extra):
        return self.client.post(
            reverse("pos:payment_add", args=[self.ticket.pk]),
            {"method": method, "amount": amount, **extra},
            follow=True,
        )
    def test_adding_a_service_to_a_closed_ticket_is_refused(self):
        self.add_service()
        self.pay("300.00")
        self.ticket.refresh_from_db()
        self.ticket.close(self.reception)
        self.add_service(price="200.00", charged="200.00")
        self.assertEqual(TicketItem.objects.count(), 1)

    def test_removing_a_paid_for_service_is_refused(self):
        self.add_service()
        self.pay("300.00")
        item = TicketItem.objects.get()
        self.client.post(
            reverse("pos:item_remove", args=[self.ticket.pk, item.pk])
        )
        self.assertEqual(TicketItem.objects.count(), 1)


    def test_adding_a_service(self):
        response = self.add_service()
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        item = TicketItem.objects.get()
        self.assertEqual(item.ticket, self.ticket)
        self.assertEqual(item.stylist, self.mary)
        self.assertEqual(item.list_price, Decimal("300.00"))

    def test_price_can_differ_from_the_list_price(self):
        self.add_service(price="300.00", charged="250.00")
        item = TicketItem.objects.get()
        self.assertEqual(item.list_price, Decimal("300.00"))
        self.assertEqual(item.amount_charged, Decimal("250.00"))

    def test_cannot_add_services_to_a_closed_ticket(self):
        self.add_service()
        self.pay("300.00")
        self.ticket.close(self.reception)
        self.add_service()
        self.assertEqual(TicketItem.objects.count(), 1)

    def test_cash_payment_reduces_the_balance(self):
        self.add_service()
        self.pay("100.00")
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(self.ticket.balance, Decimal("200.00"))

    def test_overpaying_is_refused_with_a_message(self):
        self.add_service()
        response = self.pay("400.00")
        self.assertEqual(Payment.objects.count(), 0)
        self.assertContains(response, "more than the balance")

    def test_paying_the_same_balance_twice_is_refused(self):
        self.add_service()
        self.pay("300.00")
        response = self.pay("300.00")  # the double tap
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(self.ticket.balance, Decimal("0.00"))
        self.assertContains(response, "more than the balance")

    def test_closing_twice_keeps_the_first_closing(self):
        self.add_service()
        self.pay("300.00")
        close_url = reverse("pos:ticket_close", args=[self.ticket.pk])
        self.client.post(close_url)
        self.ticket.refresh_from_db()
        first_time = self.ticket.closed_at

        response = self.client.post(close_url, follow=True)  # the double tap
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.closed_at, first_time)
        self.assertEqual(self.ticket.closed_by, self.reception)
        self.assertContains(response, "Only open tickets can be closed")

    def test_a_stale_copy_of_the_ticket_cannot_close_it_again(self):
        self.add_service()
        self.pay("300.00")
        stale = Ticket.objects.get(pk=self.ticket.pk)  # second tap loaded early
        self.ticket.close(self.reception)  # first tap finishes first

        with self.assertRaises(ValidationError):
            stale.close(self.owner)

        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.closed_by, self.reception)    

    def test_closing_with_a_balance_is_refused(self):
        self.add_service()
        self.pay("100.00")
        response = self.client.post(
            reverse("pos:ticket_close", args=[self.ticket.pk]), follow=True
        )
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.OPEN)
        self.assertContains(response, "Balance is KSh")

    def test_closing_a_fully_paid_ticket(self):
        self.add_service()
        self.pay("300.00")
        response = self.client.post(reverse("pos:ticket_close", args=[self.ticket.pk]))
        self.assertRedirects(response, reverse("pos:home"), fetch_redirect_response=False)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.PAID)

    def test_removing_a_service(self):
        self.add_service(charged="300.00")
        self.add_service(charged="200.00")
        item = self.ticket.items.get(amount_charged=Decimal("200.00"))
        self.client.post(
            reverse("pos:item_remove", args=[self.ticket.pk, item.pk])
        )
        self.assertEqual(self.ticket.items.count(), 1)

    def test_cannot_remove_a_service_if_payments_would_exceed_the_new_total(self):
        self.add_service(charged="300.00")
        self.add_service(charged="200.00")
        self.pay("400.00")
        item = self.ticket.items.get(amount_charged=Decimal("200.00"))
        self.client.post(
            reverse("pos:item_remove", args=[self.ticket.pk, item.pk])
        )
        self.assertEqual(self.ticket.items.count(), 2)


class VoidScreenTests(ScreenCase):
    def setUp(self):
        super().setUp()
        self.ticket = make_ticket(self.reception)
        self.void_url = reverse("pos:ticket_void", args=[self.ticket.pk])

    def test_owner_can_void_with_a_reason(self):
        self.login(self.owner)
        self.client.post(self.void_url, {"reason": "Made by mistake"})
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.VOID)
        self.assertEqual(self.ticket.voided_by, self.owner)
        self.assertEqual(self.ticket.void_reason, "Made by mistake")

    def test_a_reason_is_required(self):
        self.login(self.owner)
        self.client.post(self.void_url, {"reason": "no"})
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.OPEN)
    def test_voiding_twice_keeps_the_first_void(self):
        stale = Ticket.objects.get(pk=self.ticket.pk)  # second tap loaded early
        self.ticket.void(self.owner, "Made by mistake")

        with self.assertRaises(ValidationError):
            stale.void(self.owner, "Second reason here")

        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.void_reason, "Made by mistake")   

    def test_receptionist_cannot_void(self):
        self.login(self.reception)
        response = self.client.post(self.void_url, {"reason": "Made by mistake"})
        self.assertEqual(response.status_code, 403)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.OPEN)


# ---------------------------------------------------------------- the money screens


class MoneyBase(ScreenCase):
    """Two finished tickets today: Mary brought in 300, Grace brought in 200."""

    def setUp(self):
        super().setUp()
        self.mary = make_stylist("mary")
        self.grace = make_stylist("grace")
        self.a = closed_ticket(self.reception, self.mary, "300.00")
        self.b = closed_ticket(self.reception, self.grace, "200.00")
        self.login(self.owner)

    def rows(self, response):
        return {row["name"]: row for row in response.context["stylist_rows"]}


class MoneyScreenTests(MoneyBase):
    def test_daily_report_totals(self):
        response = self.client.get(reverse("pos:daily_report"))
        self.assertEqual(response.context["tickets_count"], 2)
        self.assertEqual(response.context["revenue"], Decimal("500.00"))
        self.assertEqual(response.context["cash"], Decimal("500.00"))
        self.assertEqual(response.context["mpesa"], Decimal("0.00"))
        self.assertEqual(response.context["total_commission"], Decimal("200.00"))
        self.assertEqual(response.context["after_commission"], Decimal("300.00"))

    def test_end_of_day_shares(self):
        response = self.client.get(reverse("pos:end_of_day"))
        rows = self.rows(response)
        self.assertEqual(rows["mary"]["owed"], Decimal("120.00"))
        self.assertEqual(rows["grace"]["owed"], Decimal("80.00"))
        self.assertEqual(response.context["revenue"], Decimal("500.00"))
        self.assertEqual(response.context["total_commission"], Decimal("200.00"))
        self.assertEqual(response.context["shop_keeps"], Decimal("300.00"))
        self.assertEqual(response.context["still_to_pay"], Decimal("200.00"))

    def test_voided_tickets_are_not_counted(self):
        self.b.void(self.owner, "Made by mistake")
        response = self.client.get(reverse("pos:end_of_day"))
        self.assertEqual(response.context["revenue"], Decimal("300.00"))
        self.assertEqual(list(self.rows(response)), ["mary"])

    def test_open_tickets_are_shown_but_not_counted(self):
        open_ticket = make_ticket(self.reception)
        add_item(open_ticket, self.mary, charged="100.00")
        response = self.client.get(reverse("pos:end_of_day"))
        self.assertEqual(response.context["revenue"], Decimal("500.00"))
        self.assertEqual(response.context["open_total"], Decimal("100.00"))

    def test_today_so_far_strip_on_the_home_screen(self):
        open_ticket = make_ticket(self.reception)
        add_item(open_ticket, self.mary, charged="100.00")
        today = self.client.get(reverse("pos:home")).context["today"]
        self.assertEqual(today["tickets"], 2)
        self.assertEqual(today["money"], Decimal("500.00"))
        self.assertEqual(today["cash"], Decimal("500.00"))
        self.assertEqual(today["open_count"], 1)
        self.assertEqual(today["open_money"], Decimal("100.00"))


class PayoutTests(MoneyBase):
    def payout(self, stylist_id, amount, follow=False):
        return self.client.post(
            reverse("pos:payout_add"),
            {
                "stylist": stylist_id,
                "amount": amount,
                "date": timezone.localdate().isoformat(),
            },
            follow=follow,
        )

    def test_mark_as_paid(self):
        response = self.payout(self.mary.pk, "120.00")
        self.assertEqual(response.status_code, 302)
        payout = StylistPayout.objects.get()
        self.assertEqual(payout.stylist, self.mary)
        self.assertEqual(payout.amount, Decimal("120.00"))
        self.assertEqual(payout.paid_by, self.owner)
        self.assertEqual(payout.day, timezone.localdate())

        page = self.client.get(reverse("pos:end_of_day"))
        rows = self.rows(page)
        self.assertEqual(rows["mary"]["owed"], Decimal("0.00"))
        self.assertEqual(rows["grace"]["owed"], Decimal("80.00"))

    def test_pressing_the_button_twice_pays_once(self):
        self.payout(self.mary.pk, "120.00")
        response = self.payout(self.mary.pk, "120.00", follow=True)
        self.assertEqual(StylistPayout.objects.count(), 1)
        self.assertContains(response, "already been paid")

    def test_an_old_amount_on_the_screen_is_refused(self):
        response = self.payout(self.mary.pk, "100.00", follow=True)
        self.assertEqual(StylistPayout.objects.count(), 0)
        self.assertContains(response, "figures changed")

    def test_someone_with_no_earnings_cannot_be_paid(self):
        newbie = make_stylist("newbie")
        self.payout(newbie.pk, "50.00")
        self.assertEqual(StylistPayout.objects.count(), 0)

    def test_garbage_is_refused(self):
        self.payout(self.mary.pk, "abc")
        self.payout("not-a-number", "120.00")
        self.assertEqual(StylistPayout.objects.count(), 0)

    def test_a_late_ticket_creates_a_new_amount_to_pay(self):
        self.payout(self.mary.pk, "120.00")
        closed_ticket(self.reception, self.mary, "100.00")

        self.payout(self.mary.pk, "120.00")  # the old figure
        self.assertEqual(StylistPayout.objects.count(), 1)

        self.payout(self.mary.pk, "40.00")  # 40% of the late KSh 100
        self.assertEqual(StylistPayout.objects.count(), 2)
        total = sum(p.amount for p in StylistPayout.objects.all())
        self.assertEqual(total, Decimal("160.00"))

    def test_receptionist_cannot_pay_out(self):
        self.login(self.reception)
        response = self.payout(self.mary.pk, "120.00")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(StylistPayout.objects.count(), 0)


# ---------------------------------------------------------------- the M-Pesa card

CARD = "Ask customer to pay by M-Pesa"
MPESA_ON = dict(
    MPESA_CONSUMER_KEY="key",
    MPESA_SHORTCODE="174379",
    MPESA_CALLBACK_BASE_URL="https://example.test",
    MPESA_CALLBACK_SECRET="s3cret",
)


class MpesaScreenTests(ScreenCase):
    def setUp(self):
        super().setUp()
        self.mary = make_stylist("mary")
        self.ticket = make_ticket(self.reception)
        add_item(self.ticket, self.mary, charged="300.00")
        self.url = reverse("pos:ticket_detail", args=[self.ticket.pk])
        self.login(self.reception)

    @override_settings(**MPESA_ON)
    def test_card_is_shown_when_mpesa_is_set_up(self):
        self.assertContains(self.client.get(self.url), CARD)

    @override_settings(MPESA_CONSUMER_KEY="", MPESA_SHORTCODE="")
    def test_card_is_hidden_when_mpesa_is_not_set_up(self):
        self.assertNotContains(self.client.get(self.url), CARD)

    @override_settings(**MPESA_ON)
    def test_card_is_hidden_when_nothing_is_owed(self):
        Payment.objects.create(
            ticket=self.ticket,
            method=Payment.Method.CASH,
            amount=Decimal("300.00"),
            received_by=self.reception,
        )
        self.assertNotContains(self.client.get(self.url), CARD)

    @override_settings(**MPESA_ON)
    @patch("mpesa.services.client.stk_push")
    def test_sending_a_request_shows_the_waiting_message(self, push):
        push.return_value = {
            "ResponseCode": "0",
            "MerchantRequestID": "m-1",
            "CheckoutRequestID": "ws_CO_1",
        }
        response = self.client.post(
            reverse("pos:mpesa_start", args=[self.ticket.pk]),
            {"phone": "0712345678", "amount": "300"},
            follow=True,
        )
        self.assertContains(response, "Payment request sent")
        self.assertContains(response, "Waiting for")
        self.assertEqual(MpesaRequest.objects.count(), 1)

    @override_settings(**MPESA_ON)
    @patch("mpesa.services.client.stk_push")
    def test_a_bad_amount_is_refused_with_a_message(self, push):
        response = self.client.post(
            reverse("pos:mpesa_start", args=[self.ticket.pk]),
            {"phone": "0712345678", "amount": "500"},
            follow=True,
        )
        self.assertContains(response, "more than the balance")
        self.assertEqual(MpesaRequest.objects.count(), 0)
        push.assert_not_called()

    def make_request(self, ticket):
        return MpesaRequest.objects.create(
            ticket=ticket,
            phone="254712345678",
            amount=Decimal("300"),
            requested_by=self.reception,
            checkout_request_id="ws_CO_STATUS",
        )

    def test_status_check_reports_the_state(self):
        request = self.make_request(self.ticket)
        response = self.client.get(
            reverse("pos:mpesa_status", args=[self.ticket.pk, request.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "pending")
        self.assertEqual(response.json()["receipt"], "")

    def test_status_check_cannot_peek_at_another_tickets_request(self):
        other = make_ticket(self.reception)
        request = self.make_request(self.ticket)
        response = self.client.get(
            reverse("pos:mpesa_status", args=[other.pk, request.pk])
        )
        self.assertEqual(response.status_code, 404)

    def test_status_check_needs_a_login(self):
        request = self.make_request(self.ticket)
        self.client.logout()
        response = self.client.get(
            reverse("pos:mpesa_status", args=[self.ticket.pk, request.pk])
        )
        self.assertEqual(response.status_code, 302)


# ---------------------------------------------------------------- login protection


class LoginProtectionTests(TestCase):
    def setUp(self):
        self.reception = make_user("reception")
        self.owner = make_owner()
        self.url = reverse("pos:login")

    def attempt(self, username, password):
        return self.client.post(self.url, {"username": username, "password": password})

    def test_the_right_password_signs_in(self):
        response = self.attempt("reception", PASSWORD)
        self.assertRedirects(response, reverse("pos:home"), fetch_redirect_response=False)

    def test_wrong_password_does_not_sign_in(self):
        response = self.attempt("reception", "wrong")
        self.assertNotEqual(response.status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_four_wrong_passwords_are_still_allowed(self):
        for _ in range(4):
            self.attempt("reception", "wrong")
        response = self.attempt("reception", PASSWORD)
        self.assertRedirects(response, reverse("pos:home"), fetch_redirect_response=False)

    def test_five_wrong_passwords_lock_the_account(self):
        for _ in range(5):
            self.attempt("reception", "wrong")
        response = self.attempt("reception", PASSWORD)
        self.assertEqual(response.status_code, 429)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_locking_one_account_does_not_lock_the_others(self):
        for _ in range(5):
            self.attempt("reception", "wrong")
        response = self.attempt("owner", PASSWORD)
        self.assertRedirects(response, reverse("pos:home"), fetch_redirect_response=False)

    def test_logins_expire_after_eight_idle_hours(self):
        self.assertEqual(settings.SESSION_COOKIE_AGE, 8 * 60 * 60)
        self.assertTrue(settings.SESSION_SAVE_EVERY_REQUEST)