from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from orders.models import Order, OrderDraft
from orders.tests.fixtures import dish, waiter
from orders.tests.test_draft_preparation import interpretation
from telegram.models import TelegramAccount, TelegramUpdate
from telegram.processing import process_telegram_update
from telegram.tasks import deliver_draft_result
from telegram.tests.test_webhook import voice_update


class ProcessingTests(TestCase):
    def setUp(self):
        self.user, self.item = waiter(), dish()
        TelegramAccount.objects.create(user=self.user, telegram_user_id=123)
        self.client_patch = patch("telegram.processing.TelegramClient")
        self.api = self.client_patch.start().return_value
        self.api.send_private_message.return_value = 42
        self.paths = []

        def download(file_id, path, max_bytes):
            self.paths.append(path)
            path.write_bytes(b"ogg-test")

        self.api.get_voice_file.side_effect = download
        self.transcribe_patch = patch(
            "telegram.processing.transcribe_audio", return_value="Mesa 12, duas batatas"
        )
        self.transcribe = self.transcribe_patch.start()
        self.parse_patch = patch(
            "telegram.processing.parse_order", return_value=interpretation(self.item)
        )
        self.parse = self.parse_patch.start()
        self.queue_patch = patch("telegram.tasks.deliver_draft_result.delay")
        self.queue_patch.start()
        self.retry_patch = patch(
            "telegram.tasks.process_telegram_update_task.apply_async"
        )
        self.retry_patch.start()
        self.addCleanup(patch.stopall)

    def event(self, payload=None):
        return TelegramUpdate.objects.create(
            bot_key="test", update_id=1, payload=payload or voice_update()
        )

    def test_worker_redelivery_is_safe(self):
        event = self.event()
        process_telegram_update(event.pk)
        process_telegram_update(event.pk)
        self.assertEqual(OrderDraft.objects.count(), 1)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(self.parse.call_count, 1)

    def test_temporary_audio_removed_on_failure(self):
        self.transcribe.side_effect = RuntimeError("transcription unavailable")
        event = self.event()
        process_telegram_update(event.pk)
        self.assertFalse(self.paths[0].exists())
        self.assertEqual(Order.objects.count(), 0)
        event.refresh_from_db()
        self.assertEqual(event.status, "pending")

    def test_oversized_audio_never_calls_ai(self):
        event = self.event(
            voice_update(voice={"file_id": "x", "duration": 61, "file_size": 100})
        )
        process_telegram_update(event.pk)
        self.assertEqual(self.transcribe.call_count, 0)
        self.assertEqual(OrderDraft.objects.get().status, "failed")

    def test_no_expiry_extension_on_resend(self):
        event = self.event()
        process_telegram_update(event.pk)
        draft = OrderDraft.objects.get()
        expires = draft.expires_at
        deliver_draft_result.run(draft.pk)
        deliver_draft_result.run(draft.pk)
        draft.refresh_from_db()
        self.assertEqual(draft.expires_at, expires)
        self.assertEqual(draft.summary_message_id, 42)
        self.assertEqual(self.api.send_private_message.call_count, 1)

    def test_callback_from_other_message_does_not_confirm(self):
        event = self.event()
        process_telegram_update(event.pk)
        draft = OrderDraft.objects.get()
        draft.summary_message_id = 42
        draft.save()
        cb = {
            "update_id": 2,
            "callback_query": {
                "id": "cb",
                "from": {"id": 123},
                "data": f"order:confirm:{draft.pk}:1",
                "message": {"message_id": 99, "chat": {"id": 123, "type": "private"}},
            },
        }
        event = TelegramUpdate.objects.create(bot_key="test", update_id=2, payload=cb)
        process_telegram_update(event.pk)
        self.assertEqual(Order.objects.count(), 0)

    def test_delivery_failure_after_commit_preserves_order(self):
        event = self.event()
        process_telegram_update(event.pk)
        draft = OrderDraft.objects.get()
        from orders.drafts import apply_draft_action

        apply_draft_action(
            draft_id=draft.pk,
            actor=self.user,
            action="confirm",
            version=1,
            now=timezone.now(),
        )
        self.api.send_private_message.side_effect = RuntimeError("network failed")
        deliver_draft_result.run(draft.pk)
        self.api.send_private_message.side_effect = None
        deliver_draft_result.run(draft.pk)
        self.assertEqual(Order.objects.count(), 1)
