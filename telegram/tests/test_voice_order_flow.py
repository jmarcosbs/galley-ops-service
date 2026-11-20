import json
from datetime import timedelta
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from ai.schemas import ParseResult
from orders.models import Order, OrderDraft
from telegram.models import TelegramUpdate
from telegram.processing import process_telegram_update
from telegram.tasks import deliver_draft_result
from telegram.tests import test_processing
from telegram.tests.test_webhook import voice_update


@override_settings(TELEGRAM_WEBHOOK_SECRET="secret", TELEGRAM_BOT_KEY="test")
class VoiceFlowTests(TestCase):
    setUp = test_processing.ProcessingTests.setUp

    def post_process(self, payload):
        with (
            patch("telegram.tasks.process_telegram_update_task.delay"),
            patch("telegram.views.TelegramClient", return_value=self.api),
            self.captureOnCommitCallbacks(execute=False),
        ):
            response = self.client.post(
                "/api/telegram/webhook/",
                json.dumps(payload),
                content_type="application/json",
                HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN="secret",
            )
        self.assertEqual(response.status_code, 200)
        event = TelegramUpdate.objects.get(update_id=payload["update_id"])
        process_telegram_update(event.pk)
        return event

    def audio(self, update_id=1):
        self.post_process(voice_update(update_id))
        draft = OrderDraft.objects.get(source__update_id=update_id)
        deliver_draft_result.run(draft.pk)
        draft.refresh_from_db()
        return draft

    def callback(self, draft, action="confirm", update_id=2):
        return {
            "update_id": update_id,
            "callback_query": {
                "id": f"cb{update_id}",
                "from": {"id": 123},
                "data": f"order:{action}:{draft.pk}:1",
                "message": {
                    "message_id": draft.summary_message_id,
                    "chat": {"id": 123, "type": "private"},
                },
            },
        }

    @patch("orders.tasks.print_order_task.delay")
    @patch("orders.tasks.send_order_notification_task.delay")
    def test_full_confirmation_flow_has_no_early_effects(self, notify, printing):
        draft = self.audio()
        self.assertEqual(Order.objects.count(), 0)
        self.assertFalse(printing.called)
        # Execute only callbacks registered by confirmation, not suppressed voice queue callbacks.
        with self.captureOnCommitCallbacks(execute=True):
            event = TelegramUpdate.objects.create(
                bot_key="test", update_id=2, payload=self.callback(draft)
            )
            process_telegram_update(event.pk)
        order = Order.objects.get()
        self.assertEqual(order.waiter, self.user)
        printing.assert_called_once_with(order.pk)
        notify.assert_called_once_with(order.pk)
        deliver_draft_result.run(draft.pk)
        self.api.edit_summary.assert_called_once()
        args = self.api.edit_summary.call_args.args
        self.assertEqual(args[:2], (123, draft.summary_message_id))
        self.assertIn(f"Pedido {order.pk} confirmado.", args[2])
        self.assertEqual(
            args[3],
            {"inline_keyboard": [[
                {"text": "Confirmar", "disabled": {}},
                {"text": "Cancelar", "disabled": {}},
            ]]},
        )
        self.post_process(self.callback(draft, update_id=3))
        self.assertEqual(Order.objects.count(), 1)
        deliver_draft_result.run(draft.pk)
        self.api.edit_summary.assert_called_once()

    def test_cancel_returns_fixed_response(self):
        draft = self.audio()
        self.post_process(self.callback(draft, "cancel"))
        deliver_draft_result.run(draft.pk)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(
            self.api.send_private_message.call_args.args, (123, "Ordem cancelada")
        )
        self.api.edit_summary.assert_called_once()
        args = self.api.edit_summary.call_args.args
        self.assertEqual(args[:2], (123, draft.summary_message_id))
        self.assertIn("Ordem cancelada", args[2])
        self.assertEqual(
            args[3],
            {"inline_keyboard": [[
                {"text": "Confirmar", "disabled": {}},
                {"text": "Cancelar", "disabled": {}},
            ]]},
        )

    def test_ambiguous_audio_rejects_entire_order(self):
        self.parse.return_value = ParseResult(
            status="needs_retry", reason="ambiguous_item"
        )
        draft = self.audio()
        self.assertEqual(draft.status, "failed")
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(
            self.api.send_private_message.call_args.args,
            (
                123,
                "Não foi possível interpretar o pedido com segurança. Envie um novo áudio.",
            ),
        )
        self.assertNotIn("reply_markup", self.api.send_private_message.call_args.kwargs)

    def test_missing_table_requests_table_number(self):
        self.parse.return_value = ParseResult(
            status="needs_retry", reason="missing_table"
        )
        draft = self.audio()
        self.assertEqual(draft.status, "failed")
        self.assertEqual(draft.failure_code, "missing_table")
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(
            self.api.send_private_message.call_args.args,
            (123, "Refaça o pedido e informe o número da mesa"),
        )

    def test_callback_at_600_seconds_expires(self):
        draft = self.audio()
        with patch("telegram.processing.timezone.now", return_value=draft.expires_at):
            self.post_process(self.callback(draft))
        draft.refresh_from_db()
        self.assertEqual(draft.status, "expired")
        self.assertEqual(Order.objects.count(), 0)

    def test_two_audios_remain_independent(self):
        first = self.audio()
        second = self.audio(2)
        self.assertNotEqual(first.pk, second.pk)
        self.post_process(self.callback(first, "cancel", 3))
        second.refresh_from_db()
        self.assertEqual(second.status, "awaiting_confirmation")

    def test_cleanup_removes_content_but_keeps_deduplication(self):
        draft = self.audio()
        self.post_process(self.callback(draft, "cancel"))
        OrderDraft.objects.filter(pk=draft.pk).update(
            updated_at=timezone.now() - timedelta(days=8)
        )
        TelegramUpdate.objects.filter(pk=draft.source_id).update(
            updated_at=timezone.now() - timedelta(days=8)
        )
        call_command("purge_voice_order_content")
        draft.refresh_from_db()
        self.assertEqual(draft.transcript, "")
        self.assertEqual(draft.parsed_payload, {})
        self.assertEqual(TelegramUpdate.objects.get(pk=draft.source_id).payload, {})
        self.post_process(voice_update())
        self.assertEqual(OrderDraft.objects.count(), 1)
