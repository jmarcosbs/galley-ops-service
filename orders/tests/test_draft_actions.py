from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from orders.drafts import VoiceOrderValidationError, apply_draft_action, prepare_draft
from orders.models import Order, Ticket
from orders.services import create_order
from orders.tests.fixtures import dish, payload, waiter
from orders.tests.test_draft_preparation import draft_for, interpretation
from telegram.models import TelegramAccount


class ActionTests(TestCase):
    def setUp(self):
        self.user, self.item = waiter(), dish()
        TelegramAccount.objects.create(user=self.user, telegram_user_id=123)
        self.now = timezone.now()
        self.draft = prepare_draft(
            draft_id=draft_for(self.user).pk,
            result=interpretation(self.item),
            now=self.now,
        )

    def act(self, action="confirm", **changes):
        args = dict(
            draft_id=self.draft.pk,
            actor=self.user,
            action=action,
            version=1,
            now=self.now,
        )
        return apply_draft_action(**(args | changes))

    def test_confirm_twice_creates_one_order(self):
        first = self.act()
        second = self.act()
        self.assertEqual(first.order_id, second.order_id)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(Order.objects.get().waiter, self.user)

    def test_cancel_creates_no_order(self):
        self.assertEqual(self.act("cancel").status, "cancelled")
        self.act()
        self.assertEqual(Order.objects.count(), 0)

    def test_expires_at_exact_boundary(self):
        self.assertEqual(
            self.act(now=self.now + timedelta(minutes=10)).status, "expired"
        )
        self.assertEqual(Order.objects.count(), 0)

    def test_inactive_or_other_actor_denied(self):
        with self.assertRaises(VoiceOrderValidationError):
            self.act(actor=waiter("other"))
        self.user.is_active = False
        self.user.save()
        with self.assertRaises(VoiceOrderValidationError):
            self.act()
        self.assertEqual(Order.objects.count(), 0)

    def test_reopened_table_does_not_receive_old_draft(self):
        order = create_order(actor=self.user, payload=payload(self.item))
        draft = prepare_draft(
            draft_id=draft_for(self.user, 2).pk,
            result=interpretation(self.item),
            now=self.now,
        )
        Ticket.objects.filter(pk=order.ticket_id).update(status="closed")
        create_order(actor=self.user, payload=payload(self.item))
        self.assertEqual(self.act(draft_id=draft.pk).status, "failed")
        self.assertEqual(Order.objects.count(), 2)

    def test_availability_change_prevents_confirmation(self):
        self.item.is_available = False
        self.item.save()
        self.assertEqual(self.act().status, "failed")
        self.assertEqual(Order.objects.count(), 0)

    def test_failed_response_cannot_recreate_order(self):
        self.act()
        self.act()
        self.assertEqual(Order.objects.count(), 1)

    def test_wrong_version_denied(self):
        with self.assertRaises(VoiceOrderValidationError):
            self.act(version=2)


class ConcurrentActionTests(TransactionTestCase):
    def setUp(self):
        self.user, self.item = waiter(), dish()
        TelegramAccount.objects.create(user=self.user, telegram_user_id=123)
        self.now = timezone.now()
        self.draft = prepare_draft(
            draft_id=draft_for(self.user).pk,
            result=interpretation(self.item),
            now=self.now,
        )

    def run_actions(self, actions):
        def run(action):
            close_old_connections()
            try:
                return apply_draft_action(
                    draft_id=self.draft.pk,
                    actor=self.user,
                    action=action,
                    version=1,
                    now=self.now,
                ).status
            finally:
                close_old_connections()

        with (
            patch("orders.tasks.print_order_task.delay"),
            patch("orders.tasks.send_order_notification_task.delay"),
            ThreadPoolExecutor(max_workers=2) as executor,
        ):
            return list(executor.map(run, actions))

    def test_simultaneous_confirm_creates_one_order(self):
        self.assertEqual(
            self.run_actions(["confirm", "confirm"]), ["confirmed", "confirmed"]
        )
        self.assertEqual(Order.objects.count(), 1)

    def test_confirm_cancel_have_one_terminal_state(self):
        results = self.run_actions(["confirm", "cancel"])
        self.assertEqual(results[0], results[1])
        self.assertEqual(Order.objects.count(), int(results[0] == "confirmed"))


class ReviewRegressionTests(TestCase):
    setUp = ActionTests.setUp
    act = ActionTests.act

    def test_new_required_default_after_summary_rejects_confirmation(self):
        from menu.models import SideDish, SideDishOption

        side = SideDish.objects.create(name="Arroz")
        option = SideDishOption.objects.create(default_side_dish=side)
        option.side_dishes.add(side)
        self.item.side_dish_options.add(option)
        result = self.act()
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.failure_code, "menu_changed")
        self.assertEqual(Order.objects.count(), 0)

    def test_expiration_is_rechecked_after_blocking_table_lock(self):
        from django.utils import timezone as django_timezone

        # The request arrived before expiry; acquiring the lock finishes at expiry.
        with (
            patch("orders.services.lock_table") as lock,
            patch.object(django_timezone, "now", return_value=self.now) as clock,
        ):
            lock.side_effect = lambda *args: setattr(
                clock, "return_value", self.draft.expires_at
            )
            result = self.act()
        self.assertEqual(result.status, "expired")
        self.assertEqual(Order.objects.count(), 0)
