from django.db import IntegrityError, transaction
from django.test import TestCase

from orders.models import OrderDraft
from orders.services import create_order
from orders.tests.fixtures import dish, payload, waiter
from telegram.models import TelegramUpdate


class DraftModelTests(TestCase):
    def test_one_order_per_draft(self):
        user = waiter()
        order = create_order(actor=user, payload=payload(dish()))
        one = TelegramUpdate.objects.create(bot_key="test", update_id=1, payload={})
        two = TelegramUpdate.objects.create(bot_key="test", update_id=2, payload={})
        OrderDraft.objects.create(
            source=one, actor=user, chat_id=123, source_message_id=1, order=order
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            OrderDraft.objects.create(
                source=two, actor=user, chat_id=123, source_message_id=2, order=order
            )
