"""Durable Telegram update processing and voice intent routing."""

import logging
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ai.close_parser import is_close_request
from ai.transcription import transcribe_audio
from orders.drafts import VoiceOrderValidationError
from orders.models import OrderDraft
from telegram import close_flow, order_flow
from telegram.client import TelegramClient
from telegram.models import TelegramAccount, TelegramUpdate

logger = logging.getLogger(__name__)


def _sender_message(payload):
    callback = payload.get("callback_query")
    if callback:
        return callback["from"], callback.get("message", {})
    message = payload.get("message", {})
    return message.get("from", {}), message


def _transcribe_voice(message):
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
        return transcribe_audio(path, mime)


def _process_voice(event, account, message):
    if close_flow.resume_voice(event, account):
        return
    draft = order_flow.get_draft(event, account, message)
    if draft.status != OrderDraft.Status.PROCESSING:
        order_flow.prepare_voice(draft, "")
        return
    transcript = _transcribe_voice(message)
    if is_close_request(transcript):
        OrderDraft.objects.filter(pk=draft.pk).delete()
        close_flow.prepare_voice(event, account, message, transcript)
    else:
        order_flow.prepare_voice(draft, transcript)


def _process_callback(payload, account, message):
    data = payload["callback_query"].get("data", "")
    if data.startswith("close:"):
        close_flow.process_callback(data, account, message)
    elif data.startswith("order:"):
        order_flow.process_callback(data, account, message)


def _mark_done(event, *, error=""):
    TelegramUpdate.objects.filter(pk=event.pk).update(
        status="done", lease_until=None, last_error=error
    )


def process_telegram_update(update_pk: int) -> None:
    from telegram.tasks import enqueue_update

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
            order_flow.fail(event, "technical", processing_only=True, notify=False)
            close_flow.fail(event, "technical", processing_only=True, notify=False)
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
            _mark_done(event)
            return
        if "callback_query" in payload:
            _process_callback(payload, account, message)
        elif "voice" in message:
            _process_voice(event, account, message)
        else:
            TelegramClient().send_private_message(
                message["chat"]["id"],
                "Envie um áudio com o pedido completo e o número da mesa.",
            )
        _mark_done(event)
    except VoiceOrderValidationError as exc:
        order_flow.fail(event, exc.code)
        close_flow.fail(event, exc.code)
        _mark_done(event, error=exc.code)
    except Exception as exc:
        terminal = event.attempts >= 3
        TelegramUpdate.objects.filter(pk=event.pk).update(
            status="failed" if terminal else "pending",
            lease_until=None,
            last_error=type(exc).__name__[:100],
        )
        if terminal:
            order_flow.fail(event, "technical", processing_only=True)
            close_flow.fail(event, "technical", processing_only=True)
        else:
            enqueue_update(event.pk, countdown=5)
        logger.warning("Telegram update %s failed (%s)", event.pk, type(exc).__name__)


def deliver_result(draft_id: int) -> None:
    order_flow.deliver_result(draft_id, TelegramClient)


def deliver_close_result(draft_id: int) -> None:
    close_flow.deliver_result(draft_id, TelegramClient)
