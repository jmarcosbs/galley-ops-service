from django.db import IntegrityError, transaction
from django.test import TestCase

from orders.tests.fixtures import waiter
from telegram.models import TelegramAccount, TelegramUpdate


class IdentityTests(TestCase):
    def test_one_account_per_waiter(self):
        user = waiter()
        TelegramAccount.objects.create(user=user, telegram_user_id=123)
        with self.assertRaises(IntegrityError), transaction.atomic():
            TelegramAccount.objects.create(user=user, telegram_user_id=456)

    def test_telegram_id_is_unique(self):
        TelegramAccount.objects.create(user=waiter(), telegram_user_id=123)
        with self.assertRaises(IntegrityError), transaction.atomic():
            TelegramAccount.objects.create(user=waiter("other"), telegram_user_id=123)

    def test_update_is_unique_per_bot(self):
        TelegramUpdate.objects.create(bot_key="test", update_id=1, payload={})
        with self.assertRaises(IntegrityError), transaction.atomic():
            TelegramUpdate.objects.create(bot_key="test", update_id=1, payload={})
        TelegramUpdate.objects.create(bot_key="other", update_id=1, payload={})
