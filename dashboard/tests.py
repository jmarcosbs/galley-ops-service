from django.test import TestCase

# Create your tests here.

from datetime import datetime
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.urls import reverse

from orders.models import DishOrder, Order, Ticket, TicketStatus
from orders.tests.fixtures import dish


class KitchenCalendarTests(TestCase):
    def setUp(self):
        self.staff = get_user_model().objects.create_user(username="calendar-staff", is_staff=True)
        self.url = reverse("kitchen-calendar")

    def test_requires_staff(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)
        user = get_user_model().objects.create_user(username="calendar-user")
        self.client.force_login(user)
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_counts_each_kitchen_order_once(self):
        ticket = Ticket.objects.create(number=1, created_by=self.staff, status=TicketStatus.OPEN)
        order = Order.objects.create(ticket=ticket, waiter=self.staff)
        Order.objects.filter(pk=order.pk).update(
            created_at=datetime(2026, 12, 10, 23, 30, tzinfo=ZoneInfo("America/Sao_Paulo"))
        )
        item = dish()
        DishOrder.objects.create(order=order, dish=item, quantity=1)
        DishOrder.objects.create(order=order, dish=item, quantity=2)
        self.client.force_login(self.staff)
        response = self.client.get(self.url, {"month": "2026-12"})
        self.assertEqual(response.status_code, 200)
        cells = [cell for cell in response.context["cells"] if cell]
        self.assertEqual(cells[9]["count"], 1)
        self.assertEqual(sum(cell["count"] for cell in cells), 1)

    def test_invalid_month(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.url, {"month": "invalid"}).status_code, 400)

    def test_year_ranking_and_day_items(self):
        ticket = Ticket.objects.create(number=2, created_by=self.staff, status=TicketStatus.OPEN)
        order = Order.objects.create(ticket=ticket, waiter=self.staff)
        Order.objects.filter(pk=order.pk).update(
            created_at=datetime(2026, 3, 10, 12, tzinfo=ZoneInfo("America/Sao_Paulo"))
        )
        DishOrder.objects.create(order=order, dish=dish(), quantity=3)
        self.client.force_login(self.staff)
        response = self.client.get(self.url, {"month": "2026-03", "day": "2026-03-10"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["monthly"][0]["month"], "2026-03")
        self.assertEqual(response.context["monthly"][0]["count"], 1)
        self.assertEqual(response.context["ranking"][0]["quantity"], 3)

    def test_day_must_belong_to_selected_month(self):
        self.client.force_login(self.staff)
        response = self.client.get(self.url, {"month": "2026-03", "day": "2026-04-01"})
        self.assertEqual(response.status_code, 400)

    def test_chart_compares_same_month_previous_year(self):
        ticket = Ticket.objects.create(number=3, created_by=self.staff, status=TicketStatus.OPEN)
        item = dish()
        for year, month in [(2025, 1), (2026, 1)]:
            order = Order.objects.create(ticket=ticket, waiter=self.staff)
            Order.objects.filter(pk=order.pk).update(
                created_at=datetime(year, month, 4, 12, tzinfo=ZoneInfo("America/Sao_Paulo"))
            )
            DishOrder.objects.create(order=order, dish=item, quantity=1)
        self.client.force_login(self.staff)
        response = self.client.get(self.url, {"month": "2026-01"})
        self.assertEqual(response.status_code, 200)
        fourth = response.context["chart"]["rows"][3]
        self.assertEqual(fourth, {"day": 4, "current": 1, "previous": 1})
        self.assertEqual(response.context["previous_title"], "Janeiro de 2025")

    def test_chart_marks_days_outside_month(self):
        self.client.force_login(self.staff)
        response = self.client.get(self.url, {"month": "2024-02"})
        rows = response.context["chart"]["rows"]
        self.assertEqual(len(rows), 29)
        self.assertIsNone(rows[28]["previous"])
        self.assertEqual(rows[28]["current"], 0)
