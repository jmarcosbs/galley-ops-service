from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from orders.models import Order, Ticket
from orders.services import create_order
from orders.tests.fixtures import dish, payload, waiter
from orders.views import OrderView


class CreationTests(TestCase):
    def setUp(self):
        self.user, self.item = waiter(), dish()

    def test_app_and_service_create_equivalent_order(self):
        first = create_order(actor=self.user, payload=payload(self.item))
        request = APIRequestFactory().post(
            "/api/order/", payload(self.item), format="json"
        )
        force_authenticate(request, self.user)
        response = OrderView.as_view()(request)
        self.assertEqual(response.status_code, 200)
        second = Order.objects.exclude(pk=first.pk).get()
        self.assertEqual(first.ticket_id, second.ticket_id)
        self.assertEqual(
            first.dish_orders.get().quantity, second.dish_orders.get().quantity
        )
        self.assertEqual(second.waiter, self.user)

    def test_custom_dish_still_supported_by_app(self):
        data = payload(self.item)
        data["dishes"] = [
            dict(
                custom_dish=dict(
                    name="Especial",
                    price="30.00",
                    ncm=self.item.ncm.code,
                    department="kitchen",
                ),
                amount=1,
            )
        ]
        order = create_order(actor=self.user, payload=data)
        self.assertEqual(order.dish_orders.get().custom_dish.name, "Especial")

    def test_invalid_item_rolls_back(self):
        data = payload(self.item)
        data["dishes"][0]["dish_uuid"] = "00000000-0000-0000-0000-000000000000"
        with self.assertRaises(type(self.item).DoesNotExist):
            create_order(actor=self.user, payload=data)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(Ticket.objects.count(), 0)

    @patch("orders.tasks.print_bar_order_task.delay")
    @patch("orders.tasks.print_kitchen_order_task.delay")
    @patch("orders.tasks.send_order_notification_task.delay")
    def test_effects_only_after_commit(self, notify, kitchen, bar):
        with self.captureOnCommitCallbacks(execute=True):
            order = create_order(actor=self.user, payload=payload(self.item))
            self.assertFalse(kitchen.called)
            self.assertFalse(bar.called)
        kitchen.assert_called_once_with(order.pk)
        bar.assert_called_once_with(order.pk)
        notify.assert_called_once_with(order.pk)


class DispatchRecoveryTests(TestCase):
    setUp = CreationTests.setUp

    @patch("orders.tasks.print_bar_order_task.delay", side_effect=OSError("broker unavailable"))
    @patch("orders.tasks.print_kitchen_order_task.delay", side_effect=OSError("broker unavailable"))
    @patch(
        "orders.tasks.send_order_notification_task.delay",
        side_effect=OSError("broker unavailable"),
    )
    def test_broker_failure_preserves_pending_dispatch(self, notify, kitchen, bar):
        from orders.models import OrderDispatch
        from telegram.tasks import recover_pending_updates

        with self.captureOnCommitCallbacks(execute=True):
            order = create_order(actor=self.user, payload=payload(self.item))
        dispatch = OrderDispatch.objects.get(order=order)
        self.assertFalse(dispatch.kitchen_enqueued)
        self.assertFalse(dispatch.bar_enqueued)
        self.assertFalse(dispatch.notification_enqueued)
        self.assertEqual(Order.objects.count(), 1)
        notify.side_effect = kitchen.side_effect = bar.side_effect = None
        recover_pending_updates()
        dispatch.refresh_from_db()
        self.assertTrue(dispatch.kitchen_enqueued)
        self.assertTrue(dispatch.bar_enqueued)
        self.assertTrue(dispatch.notification_enqueued)
        recover_pending_updates()
        self.assertEqual(kitchen.call_count, 2)
        self.assertEqual(bar.call_count, 2)
        self.assertEqual(notify.call_count, 2)
        self.assertEqual(Order.objects.count(), 1)

    @patch("orders.tasks.print_bar_order_task.delay", side_effect=OSError("broker unavailable"))
    @patch("orders.tasks.print_kitchen_order_task.delay")
    @patch("orders.tasks.send_order_notification_task.delay")
    def test_recovery_only_retries_the_failed_department(self, notify, kitchen, bar):
        from orders.models import OrderDispatch
        from telegram.tasks import recover_pending_updates

        with self.captureOnCommitCallbacks(execute=True):
            order = create_order(actor=self.user, payload=payload(self.item))
        dispatch = OrderDispatch.objects.get(order=order)
        self.assertTrue(dispatch.kitchen_enqueued)
        self.assertFalse(dispatch.bar_enqueued)
        self.assertTrue(dispatch.notification_enqueued)

        bar.side_effect = None
        recover_pending_updates()
        dispatch.refresh_from_db()
        self.assertTrue(dispatch.bar_enqueued)
        kitchen.assert_called_once_with(order.pk)
        notify.assert_called_once_with(order.pk)
        self.assertEqual(bar.call_count, 2)
