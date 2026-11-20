from datetime import datetime, timedelta
from math import isfinite

from django.db import transaction
from django.utils import timezone

from ai.schemas import ParseResult
from menu.models import Dish
from orders.models import OrderDraft, Ticket, TicketStatus

ACTIVE = [TicketStatus.OPEN, TicketStatus.PARTIALLY_CLOSED]


class VoiceOrderValidationError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def validated_payload(result: ParseResult) -> dict:
    if result.status != "ready":
        code = "missing_table" if result.reason == "missing_table" else "interpretation"
        raise VoiceOrderValidationError(code)
    if result.table_number > 2147483647:
        raise VoiceOrderValidationError("interpretation")
    rows = []
    for item in result.items:
        dish = Dish.objects.filter(uuid=item.dish_id, is_available=True).first()
        if (
            dish is None
            or not isfinite(float(item.quantity))
            or float(item.quantity) <= 0
        ):
            raise VoiceOrderValidationError("item")
        options = list(dish.side_dish_options.prefetch_related("side_dishes"))
        selected = [str(s) for s in item.side_dish_ids]
        if len(selected) != len(set(selected)):
            raise VoiceOrderValidationError("side_dish")
        available = {
            o.pk: {str(s.uuid) for s in o.side_dishes.all() if s.is_available}
            for o in options
        }
        for side in selected:
            if sum(side in available[o.pk] for o in options) != 1:
                raise VoiceOrderValidationError("side_dish")
        for option in options:
            choices = set(selected) & available[option.pk]
            if (
                not choices
                and option.default_side_dish
                and str(option.default_side_dish.uuid) in available[option.pk]
            ):
                selected.append(str(option.default_side_dish.uuid))
                choices = {str(option.default_side_dish.uuid)}
            if len(choices) != 1:
                raise VoiceOrderValidationError("side_dish")
        # The existing order helper resolves each side to exactly one option.
        if any(sum(side in available[o.pk] for o in options) != 1 for side in selected):
            raise VoiceOrderValidationError("side_dish")
        rows.append(
            dict(
                dish_uuid=str(item.dish_id),
                amount=str(item.quantity),
                dish_note=item.note,
                side_dishes=[dict(side_dish_uuid=s) for s in selected],
            )
        )
    return dict(
        ticket=result.table_number,
        is_outside=result.is_outside,
        general_note=result.general_note,
        dishes=rows,
    )


@transaction.atomic
def prepare_draft(*, draft_id: int, result: ParseResult, now: datetime) -> OrderDraft:
    draft = OrderDraft.objects.select_for_update().get(pk=draft_id)
    if draft.status != OrderDraft.Status.PROCESSING:
        return draft
    payload = validated_payload(result)
    draft.ticket = Ticket.objects.filter(
        number=payload["ticket"], is_outside=payload["is_outside"], status__in=ACTIVE
    ).first()
    draft.parsed_payload = payload
    draft.expires_at = now + timedelta(minutes=10)
    draft.status = OrderDraft.Status.AWAITING
    draft.save()
    return draft


def _result_from_payload(payload: dict) -> ParseResult:
    return ParseResult(
        status="ready",
        table_number=payload["ticket"],
        is_outside=payload["is_outside"],
        general_note=payload.get("general_note"),
        items=[
            dict(
                dish_id=i["dish_uuid"],
                quantity=i["amount"],
                note=i.get("dish_note"),
                side_dish_ids=[s["side_dish_uuid"] for s in i.get("side_dishes", [])],
            )
            for i in payload["dishes"]
        ],
    )


@transaction.atomic
def apply_draft_action(
    *, draft_id: int, actor, action: str, version: int, now: datetime
) -> OrderDraft:
    from django.contrib.auth import get_user_model

    from orders.services import create_order, lock_table
    from telegram.models import TelegramAccount

    draft = OrderDraft.objects.select_for_update().get(pk=draft_id)
    if (
        action not in {"confirm", "cancel"}
        or draft.actor_id != actor.pk
        or draft.version != version
        or not get_user_model().objects.filter(pk=actor.pk, is_active=True).exists()
        or not TelegramAccount.objects.filter(user_id=actor.pk, active=True).exists()
    ):
        raise VoiceOrderValidationError("unauthorized_action")
    if draft.status != OrderDraft.Status.AWAITING:
        return draft
    if max(now, timezone.now()) >= draft.expires_at:
        draft.status = OrderDraft.Status.EXPIRED
    elif action == "cancel":
        draft.status = OrderDraft.Status.CANCELLED
    else:
        payload = draft.parsed_payload
        lock_table(payload["ticket"], payload["is_outside"])
        ticket = (
            Ticket.objects.select_for_update()
            .filter(
                number=payload["ticket"],
                is_outside=payload["is_outside"],
                status__in=ACTIVE,
            )
            .first()
        )
        if draft.ticket_id and (ticket is None or ticket.pk != draft.ticket_id):
            draft.status = OrderDraft.Status.FAILED
            draft.failure_code = "ticket_changed"
        else:
            # Keep item availability stable until the order is committed.
            list(
                Dish.objects.select_for_update()
                .filter(uuid__in=[i["dish_uuid"] for i in payload["dishes"]])
                .order_by("pk")
            )
            try:
                if validated_payload(_result_from_payload(payload)) != payload:
                    raise VoiceOrderValidationError("menu_changed")
            except VoiceOrderValidationError:
                draft.status = OrderDraft.Status.FAILED
                draft.failure_code = "menu_changed"
            else:
                # Lock acquisition may have consumed the remaining confirmation window.
                if max(now, timezone.now()) >= draft.expires_at:
                    draft.status = OrderDraft.Status.EXPIRED
                else:
                    draft.order = create_order(actor=actor, payload=payload)
                    draft.status = OrderDraft.Status.CONFIRMED
    draft.save()
    return draft
