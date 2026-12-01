from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase

from orders.tasks import print_bar_order_task, print_kitchen_order_task
from printer.service import PrintService


def order_with_departments(*departments):
    dish_orders = [
        SimpleNamespace(
            dish_or_custom_dish=SimpleNamespace(
                name=f"item {position}", department=department, category=None
            ),
            quantity=1,
            note=None,
        )
        for position, department in enumerate(departments)
    ]
    manager = Mock()
    manager.select_related.return_value.all.return_value = dish_orders
    return SimpleNamespace(
        id=17,
        created_at=None,
        ticket=SimpleNamespace(number=5, is_outside=False),
        waiter=SimpleNamespace(username="garcom"),
        note=None,
        dish_orders=manager,
    )


class DepartmentPrintingTests(SimpleTestCase):
    @patch.object(PrintService, "_format_datetime", return_value="2026-11-20T12:00:00")
    def test_each_department_only_sends_its_own_items(self, _format_datetime):
        order = order_with_departments("kitchen", "bar")
        service = PrintService()
        service.client = Mock()
        service.client.print_kitchen.return_value = SimpleNamespace(status_code=202, text="ok")
        service.client.print_bar.return_value = SimpleNamespace(status_code=202, text="ok")

        self.assertEqual(service.print_order(order, "kitchen")[0], True)
        self.assertEqual(service.print_order(order, "bar")[0], True)
        kitchen_payload = service.client.print_kitchen.call_args.args[0]
        bar_payload = service.client.print_bar.call_args.args[0]
        self.assertEqual([item["dish"]["dish_name"] for item in kitchen_payload["order_dishes"]], ["item 0"])
        self.assertEqual([item["dish"]["dish_name"] for item in bar_payload["order_dishes"]], ["item 1"])
        self.assertEqual(service.client.print_kitchen.call_count, 1)
        self.assertEqual(service.client.print_bar.call_count, 1)

    def test_department_without_items_does_not_call_driver(self):
        service = PrintService()
        service.client = Mock()

        self.assertEqual(service.print_order(order_with_departments("bar"), "kitchen"), (True, 202, ""))
        service.client.print_kitchen.assert_not_called()
        service.client.print_bar.assert_not_called()

    @patch("orders.tasks._refresh_order")
    @patch("orders.tasks.PrintService")
    def test_print_tasks_call_only_their_department(self, service_type, refresh_order):
        refresh_order.return_value = order_with_departments("kitchen", "bar")
        service_type.return_value.print_order.return_value = (True, 202, "ok")

        print_kitchen_order_task.apply(args=(17,)).get()
        print_bar_order_task.apply(args=(17,)).get()

        self.assertEqual(service_type.return_value.print_order.call_args_list[0].args[1], "kitchen")
        self.assertEqual(service_type.return_value.print_order.call_args_list[1].args[1], "bar")

