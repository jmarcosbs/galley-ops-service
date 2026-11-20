"""Durable event processing. Network work never holds an event row lock."""

import logging
import re
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ai.order_parser import parse_order
from ai.transcription import transcribe_audio
from orders.drafts import VoiceOrderValidationError, apply_draft_action, prepare_draft
from orders.models import OrderDraft
from orders.voice_menu import get_voice_menu
from telegram.client import TelegramClient
from telegram.models import TelegramAccount, TelegramUpdate
from telegram.templates import (
    SummaryTooLong,
    render_closed_draft,
    render_draft,
    render_result,
)

logger = logging.getLogger(__name__)


def _sender_message(payload):
    callback = payload.get("callback_query")
    if callback:
        return callback["from"], callback.get("message", {})
    message = payload.get("message", {})
    return message.get("from", {}), message


def process_telegram_update(update_pk: int) -> None:
    from telegram.tasks import enqueue_delivery, enqueue_update

    now = timezone.now()
    with transaction.atomic():
        event = TelegramUpdate.objects.select_for_update().get(pk=update_pk)
        if event.status in {"done", "failed"} or (
            event.status == "processing"
            and event.lease_until
            and event.lease_until > now
        ):
            return
        if event.attempts >= 3:
            event.status = "failed"
            event.lease_until = None
            event.save()
            OrderDraft.objects.filter(
                source=event, status=OrderDraft.Status.PROCESSING
            ).update(status="failed", failure_code="technical")
            return
        event.status = "processing"
        event.attempts += 1
        event.lease_until = now + timedelta(minutes=10)
        event.save()
    try:
        payload = event.payload
        sender, message = _sender_message(payload)
        account = (
            TelegramAccount.objects.select_related("user")
            .filter(
                telegram_user_id=sender.get("id"), active=True, user__is_active=True
            )
            .first()
        )
        if account is None or message.get("chat", {}).get("type") != "private":
            TelegramUpdate.objects.filter(pk=event.pk).update(
                status="done", lease_until=None
            )
            return
        if "callback_query" in payload:
            callback = payload["callback_query"]
            match = re.fullmatch(
                r"order:(confirm|cancel):([1-9][0-9]{0,18}):([1-9][0-9]{0,8})",
                callback.get("data", ""),
            )
            if match:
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
        elif "voice" in message:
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
            if draft.status == OrderDraft.Status.PROCESSING:
                voice = message["voice"]
                if (
                    not isinstance(voice, dict)
                    or not isinstance(voice.get("duration"), (int, float))
                    or not 0 < voice["duration"] <= settings.TELEGRAM_MAX_VOICE_SECONDS
                    or voice.get("file_size", 0) > settings.TELEGRAM_MAX_VOICE_BYTES
                ):
                    raise VoiceOrderValidationError("interpretation")
                mime = voice.get("mime_type", "audio/ogg")
                if mime not in {
                    "audio/ogg",
                    "audio/opus",
                    "audio/mpeg",
                    "audio/mp4",
                    "audio/wav",
                    "audio/x-wav",
                    "audio/flac",
                }:
                    raise VoiceOrderValidationError("interpretation")
                with TemporaryDirectory(prefix="galley-voice-") as directory:
                    path = Path(directory) / "voice"
                    TelegramClient().get_voice_file(
                        voice["file_id"], path, settings.TELEGRAM_MAX_VOICE_BYTES
                    )
                    transcript = transcribe_audio(path, mime)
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
        else:
            TelegramClient().send_private_message(
                message["chat"]["id"],
                "Envie um áudio com o pedido completo e o número da mesa.",
            )
        TelegramUpdate.objects.filter(pk=event.pk).update(
            status="done", lease_until=None, last_error=""
        )
    except VoiceOrderValidationError as exc:
        # A semantic failure is terminal; don't try to make the model guess again.
        OrderDraft.objects.filter(
            source=event, status__in=["processing", "awaiting_confirmation"]
        ).update(status="failed", failure_code=exc.code)
        TelegramUpdate.objects.filter(pk=event.pk).update(
            status="done", lease_until=None, last_error=exc.code
        )
        draft = OrderDraft.objects.filter(source=event).first()
        if draft:
            enqueue_delivery(draft.pk)
    except Exception as exc:
        terminal = event.attempts >= 3
        TelegramUpdate.objects.filter(pk=event.pk).update(
            status="failed" if terminal else "pending",
            lease_until=None,
            last_error=type(exc).__name__[:100],
        )
        if terminal:
            OrderDraft.objects.filter(source=event, status="processing").update(
                status="failed", failure_code="technical"
            )
            draft = OrderDraft.objects.filter(source=event).first()
            if draft:
                enqueue_delivery(draft.pk)
        else:
            enqueue_update(event.pk, countdown=5)
        logger.warning("Telegram update %s failed (%s)", event.pk, type(exc).__name__)


def deliver_result(draft_id: int) -> None:
    now = timezone.now()
    with transaction.atomic():
        draft = OrderDraft.objects.select_for_update().get(pk=draft_id)
        if draft.status == "processing":
            return
        if draft.status == "awaiting_confirmation" and now >= draft.expires_at:
            draft.status = "expired"
        if draft.delivered_status == draft.status or (
            draft.delivery_lease_until and draft.delivery_lease_until > now
        ):
            draft.save(update_fields=["status"])
            return
        draft.delivery_lease_until = now + timedelta(seconds=90)
        draft.save()
        delivered_status = draft.status
    try:
        api = TelegramClient()
        if draft.status == "awaiting_confirmation":
            text, markup = render_draft(draft)
            message_id = api.send_private_message(draft.chat_id, text, markup)
        else:
            text = render_result(draft)
            if draft.summary_message_id:
                summary, markup = render_closed_draft(draft)
                api.edit_summary(
                    draft.chat_id, draft.summary_message_id, summary, markup
                )
            # Keep the existing separate result message after updating the summary.
            message_id = api.send_private_message(draft.chat_id, text)
        OrderDraft.objects.filter(pk=draft.pk).update(
            summary_message_id=message_id
            if delivered_status == "awaiting_confirmation"
            else draft.summary_message_id,
            delivered_status=delivered_status,
            delivery_lease_until=None,
        )
    except Exception as exc:
        OrderDraft.objects.filter(pk=draft.pk).update(delivery_lease_until=None)
        logger.warning("Telegram delivery %s failed (%s)", draft.pk, type(exc).__name__)
