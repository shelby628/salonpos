from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from config.test_helpers import (
    MODEL_BACKEND,
    add_item,
    make_owner,
    make_stylist,
    make_ticket,
    make_user,
)
from pos.charts import stylist_chart, takings_chart
from pos.tests import closed_ticket
from sales.models import Ticket


class TakingsChartTests(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.reception = make_user("reception")
        self.mary = make_stylist("mary")

    def finish(self, amount, days_ago=0):
        ticket = closed_ticket(self.reception, self.mary, amount)
        if days_ago:
            Ticket.objects.filter(pk=ticket.pk).update(
                closed_at=timezone.now() - timedelta(days=days_ago)
            )
        return ticket

    def test_money_is_added_up_per_day(self):
        self.finish("300.00")
        self.finish("200.00")
        self.finish("500.00", days_ago=1)
        chart = takings_chart(7)
        today, yesterday = chart["rows"][-1], chart["rows"][-2]
        self.assertEqual(today["total"], Decimal("500.00"))
        self.assertEqual(today["tickets"], 2)
        self.assertTrue(today["is_today"])
        self.assertEqual(yesterday["total"], Decimal("500.00"))
        self.assertEqual(yesterday["tickets"], 1)
        self.assertEqual(chart["total"], Decimal("1000.00"))

    def test_quiet_days_are_still_shown(self):
        self.finish("300.00")
        chart = takings_chart(7)
        self.assertEqual(len(chart["rows"]), 7)
        self.assertEqual(chart["rows"][0]["total"], Decimal("0.00"))
        self.assertEqual(chart["rows"][0]["percent"], 0)

    def test_open_and_voided_tickets_are_not_counted(self):
        open_ticket = make_ticket(self.reception)
        add_item(open_ticket, self.mary, charged="700.00")
        voided = self.finish("900.00")
        voided.void(self.owner, "Made by mistake")
        self.finish("300.00")
        self.assertEqual(takings_chart(7)["total"], Decimal("300.00"))

    def test_the_window_depends_on_the_choice_of_days(self):
        self.finish("900.00", days_ago=10)
        self.assertEqual(takings_chart(7)["total"], Decimal("0.00"))
        self.assertEqual(takings_chart(14)["total"], Decimal("900.00"))
        self.assertEqual(takings_chart(30)["total"], Decimal("900.00"))

    def test_odd_values_fall_back_to_seven_days(self):
        for raw in (None, "", "abc", "999", "-3", "0"):
            with self.subTest(raw=raw):
                self.assertEqual(takings_chart(raw)["days"], 7)
        self.assertEqual(takings_chart("30")["days"], 30)
        self.assertEqual(takings_chart(14)["days"], 14)

    def test_bars_are_in_proportion(self):
        self.finish("500.00")
        self.finish("250.00", days_ago=1)
        chart = takings_chart(7)
        self.assertEqual(chart["rows"][-1]["percent"], 100)
        self.assertEqual(chart["rows"][-2]["percent"], 50)
        self.assertEqual(chart["best"]["total"], Decimal("500.00"))

    def test_short_labels(self):
        self.finish("12400.00")
        self.finish("850.00", days_ago=1)
        chart = takings_chart(7)
        self.assertEqual(chart["rows"][-1]["label"], "12.4k")
        self.assertEqual(chart["rows"][-2]["label"], "850")
        self.assertEqual(chart["rows"][0]["label"], "")

    def test_an_empty_shop_has_no_best_day(self):
        chart = takings_chart(7)
        self.assertIsNone(chart["best"])
        self.assertEqual(chart["total"], Decimal("0.00"))


class ChartScreenTests(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.reception = make_user("reception")

    def test_both_roles_see_the_chart_on_the_home_screen(self):
        for user in (self.owner, self.reception):
            with self.subTest(user=user.username):
                self.client.force_login(user, backend=MODEL_BACKEND)
                response = self.client.get(reverse("pos:home"))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Takings per day")
                self.assertEqual(response.context["chart"]["days"], 7)

    def test_the_owner_sees_it_on_the_end_of_day_screen(self):
        self.client.force_login(self.owner, backend=MODEL_BACKEND)
        response = self.client.get(reverse("pos:end_of_day"), {"days": "14"})
        self.assertContains(response, "Takings per day")
        self.assertEqual(response.context["chart"]["days"], 14)

    def test_the_receptionist_still_cannot_open_end_of_day(self):
        self.client.force_login(self.reception, backend=MODEL_BACKEND)
        self.assertEqual(self.client.get(reverse("pos:end_of_day")).status_code, 403)



        from pos.charts import stylist_chart


class StylistChartTests(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.reception = make_user("reception")
        self.mary = make_stylist("mary")
        self.jane = make_stylist("jane")

    def finish(self, stylist, amount, days_ago=0):
        ticket = closed_ticket(self.reception, stylist, amount)
        if days_ago:
            Ticket.objects.filter(pk=ticket.pk).update(
                closed_at=timezone.now() - timedelta(days=days_ago)
            )
        return ticket

    def test_each_stylist_is_added_up_and_biggest_comes_first(self):
        self.finish(self.mary, "300.00")
        self.finish(self.mary, "200.00")
        self.finish(self.jane, "1000.00")
        chart = stylist_chart(7)
        self.assertEqual([r["name"] for r in chart["rows"]], [str(self.jane), str(self.mary)])
        self.assertEqual(chart["rows"][0]["total"], Decimal("1000.00"))
        self.assertEqual(chart["rows"][1]["total"], Decimal("500.00"))
        self.assertEqual(chart["rows"][1]["count"], 2)
        self.assertEqual(chart["total"], Decimal("1500.00"))

    def test_commission_matches_the_items(self):
        ticket = self.finish(self.mary, "300.00")
        expected = sum(i.commission_amount for i in ticket.items.all())
        self.assertEqual(stylist_chart(7)["rows"][0]["commission"], expected)
        self.assertGreater(expected, 0)

    def test_open_and_voided_tickets_are_not_counted(self):
        open_ticket = make_ticket(self.reception)
        add_item(open_ticket, self.mary, charged="700.00")
        voided = self.finish(self.mary, "900.00")
        voided.void(self.owner, "Made by mistake")
        self.finish(self.jane, "300.00")
        chart = stylist_chart(7)
        self.assertEqual(len(chart["rows"]), 1)
        self.assertEqual(chart["total"], Decimal("300.00"))

    def test_the_window_depends_on_the_choice_of_days(self):
        self.finish(self.mary, "900.00", days_ago=10)
        self.assertEqual(stylist_chart(7)["rows"], [])
        self.assertEqual(stylist_chart(14)["total"], Decimal("900.00"))

    def test_bad_days_fall_back_to_seven(self):
        for raw in (None, "", "abc", "999", "-3"):
            with self.subTest(raw=raw):
                self.assertEqual(stylist_chart(raw)["days"], 7)

    def test_bars_are_in_proportion(self):
        self.finish(self.jane, "1000.00")
        self.finish(self.mary, "500.00")
        rows = stylist_chart(7)["rows"]
        self.assertEqual(rows[0]["percent"], 100)
        self.assertEqual(rows[1]["percent"], 50)

    def test_an_empty_shop_shows_a_message(self):
        self.client.force_login(self.owner, backend=MODEL_BACKEND)
        response = self.client.get(reverse("pos:daily_report"))
        self.assertContains(response, "Stylist earnings")
        self.assertContains(response, "No finished tickets in this period yet.")

    def test_only_the_owner_can_see_it(self):
        self.finish(self.mary, "300.00")
        self.client.force_login(self.owner, backend=MODEL_BACKEND)
        response = self.client.get(reverse("pos:daily_report"), {"days": "14"})
        self.assertContains(response, "Stylist earnings")
        self.assertEqual(response.context["stylist_chart"]["days"], 14)
        self.client.force_login(self.reception, backend=MODEL_BACKEND)
        self.assertEqual(self.client.get(reverse("pos:daily_report")).status_code, 403)
        self.assertNotContains(self.client.get(reverse("pos:home")), "Stylist earnings")