import logging
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from orders.drafts import VoiceOrderValidationError
from orders.models import DishOrder, Ticket, TicketCloseDraft, TicketStatus
from orders.settlements import SettlementUnavailable, settle_ticket
from telegram.models import TelegramAccount


ACTIVE = [TicketStatus.OPEN, TicketStatus.PARTIALLY_CLOSED]
logger = logging.getLogger(__name__)


def prepare_close_draft(*, draft_id, result, now):
    result = result if isinstance(result, dict) else result.model_dump()
    with transaction.atomic():
        draft = TicketCloseDraft.objects.select_for_update().get(pk=draft_id)
        if draft.status != TicketCloseDraft.Status.PROCESSING:
            return draft
        if result.get("status", "ready") != "ready":
            reason = result.get("reason")
            raise VoiceOrderValidationError(
                {
                    "missing_table": "missing_table",
                    "ambiguous_table": "ambiguous_table",
                    "not_total": "partial_not_supported",
                }.get(reason, "interpretation")
            )
        number = result.get("table_number")
        outside = result.get("is_outside")
        if (
            not isinstance(number, int)
            or isinstance(number, bool)
            or not 0 < number <= 2147483647
            or not isinstance(outside, bool)
        ):
            raise VoiceOrderValidationError("interpretation")
        ticket = Ticket.objects.filter(
            number=number, is_outside=outside, status__in=ACTIVE
        ).first()
        if ticket is None or not DishOrder.objects.filter(
            order__ticket=ticket, quantity__gt=0
        ).exists():
            raise VoiceOrderValidationError("table_unavailable")
        draft.ticket = ticket
        draft.table_number = number
        draft.is_outside = outside
        draft.expires_at = now + timedelta(minutes=10)
        draft.status = TicketCloseDraft.Status.AWAITING
        draft.save()
        return draft


def apply_close_action(*, draft_id, actor, action, version, now):
    with transaction.atomic():
        draft = TicketCloseDraft.objects.select_for_update().get(pk=draft_id)
        if (
            action not in {"confirm", "cancel"}
            or draft.actor_id != actor.pk
            or draft.version != version
            or not get_user_model().objects.filter(pk=actor.pk, is_active=True).exists()
            or not TelegramAccount.objects.filter(user_id=actor.pk, active=True).exists()
        ):
            raise VoiceOrderValidationError("unauthorized_action")
        if draft.status != TicketCloseDraft.Status.AWAITING:
            return draft
        if max(now, timezone.now()) >= draft.expires_at:
            draft.status = TicketCloseDraft.Status.EXPIRED
        elif action == "cancel":
            draft.status = TicketCloseDraft.Status.CANCELLED
        else:
            ticket = Ticket.objects.filter(pk=draft.ticket_id, status__in=ACTIVE).first()
            if (
                ticket is None
                or ticket.number != draft.table_number
                or ticket.is_outside != draft.is_outside
            ):
                draft.status = TicketCloseDraft.Status.FAILED
                draft.failure_code = "table_unavailable"
            else:
                draft.status = TicketCloseDraft.Status.SETTLING
                draft.settling_since = timezone.now()
        draft.save()
    if draft.status != TicketCloseDraft.Status.SETTLING:
        return draft

    try:
        settlement = settle_ticket(ticket=draft.ticket, actor=actor)
    except SettlementUnavailable:
        TicketCloseDraft.objects.filter(pk=draft.pk, status="settling").update(
            status="failed", failure_code="table_unavailable"
        )
    except Exception as exc:
        # NFC-e outcome may be unknown. Never automatically issue another one.
        logger.warning(
            "Telegram close draft %s needs review (%s)",
            draft.pk,
            type(exc).__name__,
        )
        TicketCloseDraft.objects.filter(pk=draft.pk, status="settling").update(
            status="needs_review", failure_code="fiscal_uncertain"
        )
    else:
        TicketCloseDraft.objects.filter(pk=draft.pk, status="settling").update(
            status="confirmed", settlement=settlement
        )
    draft.refresh_from_db()
    return draft
