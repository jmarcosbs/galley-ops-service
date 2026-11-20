"""Telegram confirmation and delivery for voice orders."""

import logging
import re
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from ai.order_parser import parse_order
from orders.drafts import VoiceOrderValidationError, apply_draft_action, prepare_draft
from orders.models import OrderDraft
from orders.voice_menu import get_voice_menu
from telegram.tasks import enqueue_delivery
from telegram.templates import (
    SummaryTooLong,
    render_closed_draft,
    render_draft,
    render_result,
)

logger = logging.getLogger(__name__)

CALLBACK = re.compile(r"order:(confirm|cancel):([1-9][0-9]{0,18}):([1-9][0-9]{0,8})")


def get_draft(event, account, message):
    draft, _ = OrderDraft.objects.get_or_create(
        source=event,
        defaults=dict(
            actor=account.user,
            chat_id=message["chat"]["id"],
            source_message_id=message["message_id"],
        ),
    )
    if draft.actor_id != account.user_id:
        raise VoiceOrderValidationError("identity_changed")
    return draft


def prepare_voice(draft, transcript):
    if draft.status == OrderDraft.Status.PROCESSING:
        OrderDraft.objects.filter(pk=draft.pk).update(transcript=transcript)
        draft = prepare_draft(
            draft_id=draft.pk,
            result=parse_order(transcript, get_voice_menu()),
            now=timezone.now(),
        )
        try:
            render_draft(draft)
        except SummaryTooLong:
            raise VoiceOrderValidationError("summary_too_long")
    enqueue_delivery(draft.pk)


def process_callback(data, account, message):
    match = CALLBACK.fullmatch(data)
    if not match:
        return
    action, draft_id, version = match.groups()
    if int(draft_id) > 9223372036854775807:
        raise VoiceOrderValidationError("callback")
    draft = OrderDraft.objects.filter(
        pk=draft_id,
        actor=account.user,
        chat_id=message["chat"]["id"],
        summary_message_id=message.get("message_id"),
    ).first()
    if draft:
        draft = apply_draft_action(
            draft_id=draft.pk,
            actor=account.user,
            action=action,
            version=int(version),
            now=timezone.now(),
        )
        enqueue_delivery(draft.pk)


def fail(event, code, *, processing_only=False, notify=True):
    statuses = [OrderDraft.Status.PROCESSING] if processing_only else [
        OrderDraft.Status.PROCESSING,
        OrderDraft.Status.AWAITING,
    ]
    OrderDraft.objects.filter(source=event, status__in=statuses).update(
        status=OrderDraft.Status.FAILED, failure_code=code
    )
    draft = OrderDraft.objects.filter(source=event).first()
    if draft and notify:
        enqueue_delivery(draft.pk)


def deliver_result(draft_id, api_factory):
    now = timezone.now()
    with transaction.atomic():
        draft = OrderDraft.objects.select_for_update().get(pk=draft_id)
        if draft.status == OrderDraft.Status.PROCESSING:
            return
        if draft.status == OrderDraft.Status.AWAITING and now >= draft.expires_at:
            draft.status = OrderDraft.Status.EXPIRED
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
        if delivered_status == OrderDraft.Status.AWAITING:
            text, markup = render_draft(draft)
            message_id = api.send_private_message(draft.chat_id, text, markup)
        else:
            text = render_result(draft)
            if draft.summary_message_id:
                summary, markup = render_closed_draft(draft)
                api.edit_summary(
                    draft.chat_id, draft.summary_message_id, summary, markup
                )
            message_id = api.send_private_message(draft.chat_id, text)
        OrderDraft.objects.filter(pk=draft.pk).update(
            summary_message_id=message_id
            if delivered_status == OrderDraft.Status.AWAITING
            else draft.summary_message_id,
            delivered_status=delivered_status,
            delivery_lease_until=None,
        )
    except Exception as exc:
        OrderDraft.objects.filter(pk=draft.pk).update(delivery_lease_until=None)
        logger.warning("Telegram delivery %s failed (%s)", draft.pk, type(exc).__name__)
