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
