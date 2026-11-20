import json
from unittest.mock import patch

from django.test import TestCase, override_settings

from orders.tests.fixtures import waiter
from telegram.models import TelegramAccount, TelegramUpdate
from telegram.client import TelegramTransportError


def voice_update(update_id=1, **message_changes):
    message = {
        "message_id": 1,
        "from": {"id": 123, "is_bot": False, "first_name": "Waiter"},
        "chat": {"id": 123, "type": "private"},
        "voice": {
            "file_id": "voice-file",
            "file_unique_id": "voice-unique",
            "duration": 4,
            "mime_type": "audio/ogg",
            "file_size": 123,
        },
    }
    return {"update_id": update_id, "message": message | message_changes}


@override_settings(TELEGRAM_WEBHOOK_SECRET="secret", TELEGRAM_BOT_KEY="test")
class WebhookTests(TestCase):
    def setUp(self):
        TelegramAccount.objects.create(user=waiter(), telegram_user_id=123)

    def post(self, data, secret="secret"):
        return self.client.post(
            "/api/telegram/webhook/",
            json.dumps(data),
            content_type="application/json",
            HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=secret,
        )

    def test_wrong_secret_rejects_before_persistence(self):
        self.assertEqual(self.post(voice_update(), secret="wrong").status_code, 403)
        self.assertEqual(TelegramUpdate.objects.count(), 0)

    def test_group_or_unknown_user_ignored(self):
        self.post(voice_update(chat={"id": -123, "type": "group"}))
        self.post(voice_update(**{"from": {"id": 999}}))
        self.assertEqual(TelegramUpdate.objects.count(), 0)

    @patch("telegram.tasks.process_telegram_update_task.delay")
    @patch("telegram.views.TelegramClient")
    def test_duplicate_event_queued_once(self, api, delay):
        with self.captureOnCommitCallbacks(execute=True):
            self.post(voice_update())
            self.post(voice_update())
        self.assertEqual(TelegramUpdate.objects.count(), 1)
        delay.assert_called_once()
        api.return_value.send_private_message.assert_called_once_with(
            123, "Analisando áudio..."
        )

    @patch("telegram.views.enqueue_update")
    @patch("telegram.views.TelegramClient")
    def test_voice_ack_precedes_processing(self, api, enqueue):
        def verify_ack(update_pk):
            api.return_value.send_private_message.assert_called_once_with(
                123, "Analisando áudio..."
            )

        enqueue.side_effect = verify_ack
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post(voice_update()).status_code, 200)
        enqueue.assert_called_once()

    @patch("telegram.views.enqueue_update")
    @patch("telegram.views.TelegramClient")
    def test_ack_failure_still_queues_voice(self, api, enqueue):
        api.return_value.send_private_message.side_effect = TelegramTransportError(
            "Telegram API failed"
        )
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post(voice_update()).status_code, 200)
        enqueue.assert_called_once()

    @patch(
        "telegram.tasks.process_telegram_update_task.delay",
        side_effect=OSError("broker down"),
    )
    @patch("telegram.views.TelegramClient")
    def test_pending_update_recovers_after_broker_failure(self, api, delay):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.post(voice_update())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(TelegramUpdate.objects.get().status, "pending")
        from telegram.tasks import recover_pending_updates

        delay.side_effect = None
        recover_pending_updates()
        self.assertEqual(delay.call_count, 2)
