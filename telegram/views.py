import json
import secrets

from django.conf import settings
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from telegram.client import TelegramClient, TelegramTransportError
from telegram.models import TelegramAccount, TelegramUpdate
from telegram.tasks import enqueue_update


def sender_and_message(payload: dict):
    callback = payload.get("callback_query")
    if isinstance(callback, dict):
        return callback.get("from", {}), callback.get("message", {})
    message = payload.get("message", {})
    return message.get("from", {}), message


@csrf_exempt
@require_POST
def webhook(request):
    secret = settings.TELEGRAM_WEBHOOK_SECRET
    if not secret or not secrets.compare_digest(
        request.headers.get("X-Telegram-Bot-Api-Secret-Token", ""), secret
    ):
        return JsonResponse({"ok": False}, status=403)
    if len(request.body) > 131072:
        return JsonResponse({"ok": False}, status=413)
    try:
        payload = json.loads(request.body)
        if not isinstance(payload, dict) or type(payload.get("update_id")) is not int:
            raise ValueError()
        if not 0 <= payload["update_id"] <= 9223372036854775807:
            raise ValueError()
        sender, message = sender_and_message(payload)
        sender_id = sender.get("id")
        if type(sender_id) is not int or not isinstance(message, dict):
            raise ValueError()
        if message.get("chat", {}).get("type") != "private":
            return JsonResponse({"ok": True})
    except (ValueError, TypeError, AttributeError):
        return JsonResponse({"ok": False}, status=400)
    if not TelegramAccount.objects.filter(
        telegram_user_id=sender_id, active=True, user__is_active=True
    ).exists():
        return JsonResponse({"ok": True})
    with transaction.atomic():
        event, created = TelegramUpdate.objects.get_or_create(
            bot_key=settings.TELEGRAM_BOT_KEY,
            update_id=payload["update_id"],
            defaults={"payload": payload},
        )
        if created:
            transaction.on_commit(lambda: enqueue_update(event.pk))
    callback = payload.get("callback_query")
    if callback and callback.get("id"):
        try:
            TelegramClient().answer_callback(callback["id"], "Recebido")
        except TelegramTransportError:
            pass
    return JsonResponse({"ok": True})
