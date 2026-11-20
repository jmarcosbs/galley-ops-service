from unittest.mock import patch
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from ai.close_parser import is_close_request
from orders.models import DishOrder, Order, Ticket, TicketSettlement, TicketStatus
from telegram.models import TelegramUpdate
from telegram.processing import process_telegram_update
from telegram.tasks import deliver_close_result
from telegram.tests import test_processing
from telegram.tests.test_webhook import voice_update


class VoiceCloseFlowTests(TestCase):
    setUp = test_processing.ProcessingTests.setUp

    def event(self, update_id, payload):
        event = TelegramUpdate.objects.create(
            bot_key="test", update_id=update_id, payload=payload
        )
        process_telegram_update(event.pk)
        return event

    def callback(self, draft, action, update_id):
        return {
            "update_id": update_id,
            "callback_query": {
                "id": f"cb{update_id}",
                "from": {"id": 123},
                "data": f"close:{action}:{draft.pk}:1",
                "message": {
                    "message_id": draft.summary_message_id,
                    "chat": {"id": 123, "type": "private"},
                },
            },
        }

    def test_confirmation_closes_current_total_only_after_click(self):
        from orders.models import TicketCloseDraft

        ticket = Ticket.objects.create(number=2, is_outside=True, created_by=self.user, status=TicketStatus.OPEN)
        order = Order.objects.create(ticket=ticket, waiter=self.user)
        first = DishOrder.objects.create(order=order, dish=self.item, quantity=1)
        self.transcribe.return_value = "Fechar a conta da mesa R2"
        with patch("telegram.close_flow.parse_close_request") as parse:
            parse.return_value = {"table_number": 2, "is_outside": True}
            self.event(1, voice_update())
        draft = TicketCloseDraft.objects.get()
        deliver_close_result.run(draft.pk)
        draft.refresh_from_db()
        self.assertIn("mesa R2", self.api.send_private_message.call_args.args[1])
        self.assertNotIn(self.item.name, self.api.send_private_message.call_args.args[1])
        self.assertEqual(TicketSettlement.objects.count(), 0)
        second = DishOrder.objects.create(order=order, dish=self.item, quantity=2)
        with (
            patch("orders.settlements.OrderHelper.send_nfce", return_value={"success": True}) as nfce,
            patch("orders.settlements.print_settlement_task.delay"),
            patch("orders.settlements.broadcast_open_tables"),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.event(2, self.callback(draft, "confirm", 2))
        draft.refresh_from_db()
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(draft.status, "confirmed")
        self.assertEqual(TicketSettlement.objects.count(), 1)
        self.assertEqual({first.quantity, second.quantity}, {0})
        self.assertEqual(draft.settlement.items.count(), 2)
        nfce.assert_called_once()
        self.event(3, self.callback(draft, "confirm", 3))
        self.assertEqual(TicketSettlement.objects.count(), 1)

    def test_cancel_never_settles(self):
        from orders.models import TicketCloseDraft

        ticket = Ticket.objects.create(number=2, is_outside=True, created_by=self.user, status=TicketStatus.OPEN)
        order = Order.objects.create(ticket=ticket, waiter=self.user)
        DishOrder.objects.create(order=order, dish=self.item, quantity=1)
        self.transcribe.return_value = "Fechar a conta da mesa R2"
        with patch("telegram.close_flow.parse_close_request", return_value={"table_number": 2, "is_outside": True}):
            self.event(1, voice_update())
        draft = TicketCloseDraft.objects.get()
        deliver_close_result.run(draft.pk)
        draft.refresh_from_db()
        self.event(2, self.callback(draft, "cancel", 2))
        draft.refresh_from_db()
        self.assertEqual(draft.status, "cancelled")
        self.assertEqual(TicketSettlement.objects.count(), 0)

    def test_missing_table_sends_specific_message(self):
        from orders.models import TicketCloseDraft

        self.transcribe.return_value = "Fechar a conta"
        with patch("telegram.close_flow.parse_close_request", return_value={"status": "needs_retry", "reason": "missing_table"}):
            self.event(1, voice_update())
        draft = TicketCloseDraft.objects.get()
        deliver_close_result.run(draft.pk)
        self.assertEqual(draft.status, "failed")
        self.assertEqual(self.api.send_private_message.call_args.args[1], "Refaça o pedido e informe o número da mesa")

    def test_partial_close_request_is_rejected(self):
        from orders.models import TicketCloseDraft

        self.transcribe.return_value = "Fechar metade da conta da mesa R2"
        with patch("telegram.close_flow.parse_close_request", return_value={"status": "needs_retry", "reason": "not_total"}):
            self.event(1, voice_update())
        draft = TicketCloseDraft.objects.get()
        deliver_close_result.run(draft.pk)
        self.assertEqual(draft.status, "failed")
        self.assertIn("conta inteira", self.api.send_private_message.call_args.args[1])
        self.assertEqual(TicketSettlement.objects.count(), 0)

    def test_wrong_summary_or_expired_confirmation_has_no_effect(self):
        from orders.models import TicketCloseDraft

        ticket = Ticket.objects.create(number=2, is_outside=True, created_by=self.user, status=TicketStatus.OPEN)
        order = Order.objects.create(ticket=ticket, waiter=self.user)
        DishOrder.objects.create(order=order, dish=self.item, quantity=1)
        self.transcribe.return_value = "Fechar a conta da mesa R2"
        with patch("telegram.close_flow.parse_close_request", return_value={"table_number": 2, "is_outside": True}):
            self.event(1, voice_update())
        draft = TicketCloseDraft.objects.get()
        deliver_close_result.run(draft.pk)
        draft.refresh_from_db()
        wrong = self.callback(draft, "confirm", 2)
        wrong["callback_query"]["message"]["message_id"] = 999
        self.event(2, wrong)
        self.assertEqual(TicketSettlement.objects.count(), 0)
        TicketCloseDraft.objects.filter(pk=draft.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.event(3, self.callback(draft, "confirm", 3))
        draft.refresh_from_db()
        self.assertEqual(draft.status, "expired")
        self.assertEqual(TicketSettlement.objects.count(), 0)

    def test_fiscal_uncertainty_never_retries_issuance(self):
        from orders.models import TicketCloseDraft

        ticket = Ticket.objects.create(number=2, is_outside=True, created_by=self.user, status=TicketStatus.OPEN)
        order = Order.objects.create(ticket=ticket, waiter=self.user)
        DishOrder.objects.create(order=order, dish=self.item, quantity=1)
        self.transcribe.return_value = "Fechar a conta da mesa R2"
        with patch("telegram.close_flow.parse_close_request", return_value={"table_number": 2, "is_outside": True}):
            self.event(1, voice_update())
        draft = TicketCloseDraft.objects.get()
        deliver_close_result.run(draft.pk)
        draft.refresh_from_db()
        with (
            patch("orders.settlements.OrderHelper.send_nfce", side_effect=RuntimeError("unknown")) as nfce,
            patch("orders.settlements.broadcast_open_tables"),
        ):
            self.event(2, self.callback(draft, "confirm", 2))
            self.event(3, self.callback(draft, "confirm", 3))
        draft.refresh_from_db()
        self.assertEqual(draft.status, "needs_review")
        self.assertEqual(TicketSettlement.objects.count(), 0)
        nfce.assert_called_once()


class CloseIntentTests(TestCase):
    def test_routes_only_explicit_close_intent(self):
        self.assertTrue(is_close_request("Por favor, fechar a conta da mesa R2"))
        self.assertFalse(is_close_request("Mesa R2, uma batata. Não fechar a conta."))
        self.assertFalse(is_close_request("Mesa R2, uma batata"))
