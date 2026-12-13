from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from ai.schemas import ParseResult
from menu.models import SideDish, SideDishOption
from orders.drafts import VoiceOrderValidationError, prepare_draft
from orders.models import Order, OrderDraft
from orders.tests.fixtures import dish, waiter
from orders.voice_menu import get_voice_menu
from telegram.models import TelegramUpdate


def draft_for(user, update_id=1):
    event = TelegramUpdate.objects.create(
        bot_key="test", update_id=update_id, payload={}
    )
    return OrderDraft.objects.create(
        actor=user, source=event, chat_id=123, source_message_id=update_id
    )


def interpretation(item, **changes):
    return ParseResult.model_validate(
        dict(
            status="ready",
            table_number=12,
            is_outside=False,
            items=[dict(dish_id=str(item.uuid), quantity="2")],
        )
        | changes
    )


class PreparationTests(TestCase):
    def setUp(self):
        self.user, self.item = waiter(), dish()
        self.draft = draft_for(self.user)

    def test_unavailable_or_unknown_item_rejects_whole_order(self):
        self.item.is_available = False
        self.item.save()
        with self.assertRaises(VoiceOrderValidationError):
            prepare_draft(
                draft_id=self.draft.pk,
                result=interpretation(self.item),
                now=timezone.now(),
            )
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(get_voice_menu().dishes, [])

    def test_side_selection_belongs_to_dish(self):
        side = SideDish.objects.create(name="Arroz")
        result = interpretation(
            self.item,
            items=[dict(dish_id=self.item.uuid, quantity=1, side_dish_ids=[side.uuid])],
        )
        with self.assertRaises(VoiceOrderValidationError):
            prepare_draft(draft_id=self.draft.pk, result=result, now=timezone.now())

    def test_omitted_selection_without_default_stays_empty(self):
        side = SideDish.objects.create(name="Sem açúcar")
        option = SideDishOption.objects.create()
        option.side_dishes.add(side)
        self.item.side_dish_options.add(option)
        prepared = prepare_draft(
            draft_id=self.draft.pk,
            result=interpretation(self.item),
            now=timezone.now(),
        )
        self.assertEqual(prepared.parsed_payload["dishes"][0]["side_dishes"], [])
        self.assertEqual(prepared.status, OrderDraft.Status.AWAITING)
        self.assertEqual(Order.objects.count(), 0)

    def test_explicit_selection_overrides_default(self):
        default = SideDish.objects.create(name="Pouco açúcar")
        selected = SideDish.objects.create(name="Sem açúcar")
        option = SideDishOption.objects.create(default_side_dish=default)
        option.side_dishes.add(default, selected)
        self.item.side_dish_options.add(option)
        prepared = prepare_draft(
            draft_id=self.draft.pk,
            result=interpretation(self.item, items=[dict(
                dish_id=self.item.uuid, quantity=1, side_dish_ids=[selected.uuid]
            )]),
            now=timezone.now(),
        )
        self.assertEqual(prepared.parsed_payload["dishes"][0]["side_dishes"],
                         [{"side_dish_uuid": str(selected.uuid)}])

    def test_conflicting_explicit_choices_in_same_group_are_rejected(self):
        first = SideDish.objects.create(name="Sem açúcar")
        second = SideDish.objects.create(name="Bem docinho")
        option = SideDishOption.objects.create()
        option.side_dishes.add(first, second)
        self.item.side_dish_options.add(option)
        with self.assertRaises(VoiceOrderValidationError):
            prepare_draft(
                draft_id=self.draft.pk,
                result=interpretation(self.item, items=[dict(
                    dish_id=self.item.uuid, quantity=1,
                    side_dish_ids=[first.uuid, second.uuid]
                )]),
                now=timezone.now(),
            )

    def test_explicit_default_is_resolved(self):
        side = SideDish.objects.create(name="Arroz")
        option = SideDishOption.objects.create(default_side_dish=side)
        option.side_dishes.add(side)
        self.item.side_dish_options.add(option)
        result = prepare_draft(
            draft_id=self.draft.pk, result=interpretation(self.item), now=timezone.now()
        )
        self.assertEqual(
            result.parsed_payload["dishes"][0]["side_dishes"],
            [{"side_dish_uuid": str(side.uuid)}],
        )

    def test_distinct_notes_keep_separate_lines(self):
        now = timezone.now()
        result = interpretation(
            self.item,
            items=[
                dict(dish_id=self.item.uuid, quantity=1, note="Sem sal"),
                dict(dish_id=self.item.uuid, quantity=1),
            ],
        )
        prepared = prepare_draft(draft_id=self.draft.pk, result=result, now=now)
        self.assertEqual(
            [i["dish_note"] for i in prepared.parsed_payload["dishes"]],
            ["Sem sal", None],
        )
        self.assertEqual(prepared.expires_at, now + timedelta(minutes=10))
        self.assertEqual(prepared.actor, self.user)
        self.assertNotIn("price", prepared.parsed_payload["dishes"][0])
        self.assertEqual(Order.objects.count(), 0)

    def test_model_cannot_override_actor_or_price(self):
        from pydantic import ValidationError

        with self.assertRaises(ValidationError):
            interpretation(self.item, actor=123, price=0)
