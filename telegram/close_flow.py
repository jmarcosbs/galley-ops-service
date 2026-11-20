"""Telegram confirmation and delivery for total bill closure."""

import logging
import re
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from ai.close_parser import parse_close_request
from orders.close_drafts import apply_close_action, prepare_close_draft
from orders.drafts import VoiceOrderValidationError
from orders.models import TicketCloseDraft
from telegram.tasks import enqueue_close_delivery
from telegram.templates import (
    render_close_draft,
    render_close_result,
    render_closed_close_draft,
)

logger = logging.getLogger(__name__)

CALLBACK = re.compile(r"close:(confirm|cancel):([1-9][0-9]{0,18}):([1-9][0-9]{0,8})")


def resume_voice(event, account):
    draft = TicketCloseDraft.objects.filter(source=event).first()
    if draft is None:
        return False
    if draft.actor_id != account.user_id:
        raise VoiceOrderValidationError("identity_changed")
    if draft.status == TicketCloseDraft.Status.PROCESSING:
        prepare_close_draft(
            draft_id=draft.pk,
            result=parse_close_request(draft.transcript),
            now=timezone.now(),
        )
    enqueue_close_delivery(draft.pk)
    return True


def prepare_voice(event, account, message, transcript):
    draft = TicketCloseDraft.objects.create(
        source=event,
        actor=account.user,
        chat_id=message["chat"]["id"],
        source_message_id=message["message_id"],
        transcript=transcript,
    )
    prepare_close_draft(
        draft_id=draft.pk,
        result=parse_close_request(transcript),
        now=timezone.now(),
    )
    enqueue_close_delivery(draft.pk)


def process_callback(data, account, message):
    match = CALLBACK.fullmatch(data)
    if not match:
        return
    action, draft_id, version = match.groups()
    if int(draft_id) > 9223372036854775807:
        raise VoiceOrderValidationError("callback")
    draft = TicketCloseDraft.objects.filter(
        pk=draft_id,
        actor=account.user,
        chat_id=message["chat"]["id"],
        summary_message_id=message.get("message_id"),
    ).first()
    if draft:
        draft = apply_close_action(
            draft_id=draft.pk,
            actor=account.user,
            action=action,
            version=int(version),
            now=timezone.now(),
        )
        enqueue_close_delivery(draft.pk)


def fail(event, code, *, processing_only=False, notify=True):
    statuses = [TicketCloseDraft.Status.PROCESSING] if processing_only else [
        TicketCloseDraft.Status.PROCESSING,
        TicketCloseDraft.Status.AWAITING,
    ]
    TicketCloseDraft.objects.filter(source=event, status__in=statuses).update(
        status=TicketCloseDraft.Status.FAILED, failure_code=code
    )
    draft = TicketCloseDraft.objects.filter(source=event).first()
    if draft and notify:
        enqueue_close_delivery(draft.pk)


def deliver_result(draft_id, api_factory):
    now = timezone.now()
    with transaction.atomic():
        draft = TicketCloseDraft.objects.select_for_update().get(pk=draft_id)
        if draft.status in {
            TicketCloseDraft.Status.PROCESSING,
            TicketCloseDraft.Status.SETTLING,
        }:
            return
        if draft.status == TicketCloseDraft.Status.AWAITING and now >= draft.expires_at:
            draft.status = TicketCloseDraft.Status.EXPIRED
        if draft.delivered_status == draft.status or (
            draft.delivery_lease_until and draft.delivery_lease_until > now
        ):
            draft.save(update_fields=["status"])
            return
        draft.delivery_lease_until = now + timedelta(seconds=90)
        draft.save()
        delivered_status = draft.status
    try:
        api = api_factory()
        if delivered_status == TicketCloseDraft.Status.AWAITING:
            text, markup = render_close_draft(draft)
            message_id = api.send_private_message(draft.chat_id, text, markup)
        else:
            text = render_close_result(draft)
            if draft.summary_message_id:
                summary, markup = render_closed_close_draft(draft)
                api.edit_summary(
                    draft.chat_id, draft.summary_message_id, summary, markup
                )
            message_id = api.send_private_message(draft.chat_id, text)
        TicketCloseDraft.objects.filter(pk=draft.pk).update(
            summary_message_id=message_id
            if delivered_status == TicketCloseDraft.Status.AWAITING
            else draft.summary_message_id,
            delivered_status=delivered_status,
            delivery_lease_until=None,
        )
    except Exception as exc:
        TicketCloseDraft.objects.filter(pk=draft.pk).update(delivery_lease_until=None)
        logger.warning(
            "Telegram close delivery %s failed (%s)", draft.pk, type(exc).__name__
        )
