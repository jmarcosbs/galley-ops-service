import os
from pathlib import Path, PurePosixPath
from typing import Literal

import requests
from django.conf import settings


class TelegramTransportError(RuntimeError):
    """Sanitized error: Telegram URLs contain the bot token."""


class TelegramClient:
    def __init__(self):
        self.token = getattr(
            settings, "TELEGRAM_TOKEN", os.environ.get("TELEGRAM_TOKEN")
        )
        self.kitchen_chat_id = os.environ.get("KITCHEN_CHAT_ID")
        self.general_chat_id = os.environ.get("GENERAL_CHAT_ID")

    def _post(self, method: str, payload: dict):
        if not self.token:
            raise TelegramTransportError("Telegram token is not configured")
        try:
            return requests.post(
                f"https://api.telegram.org/bot{self.token}/{method}",
                json=payload,
                timeout=15,
            )
        except requests.RequestException:
            raise TelegramTransportError("Telegram request failed") from None

    def _api(self, method: str, payload: dict, *, allow_not_modified=False):
        response = self._post(method, payload)
        try:
            body = response.json()
            if (
                allow_not_modified
                and not body.get("ok")
                and body.get("description", "").startswith(
                    "Bad Request: message is not modified"
                )
            ):
                return None
            response.raise_for_status()
            if not body.get("ok"):
                raise ValueError("Telegram rejected request")
            return body["result"]
        except (requests.RequestException, ValueError, KeyError):
            raise TelegramTransportError("Telegram API failed") from None

    def send_message(self, send_to_chat: Literal["kitchen", "general"], message: str):
        if send_to_chat not in {"kitchen", "general"}:
            raise ValueError("Invalid send_to value")
        return self._post(
            "sendMessage",
            dict(
                chat_id=(
                    self.kitchen_chat_id
                    if send_to_chat == "kitchen"
                    else self.general_chat_id
                ),
                text=message,
                parse_mode="HTML",
            ),
        )

    def send_private_message(
        self, chat_id: int, text: str, reply_markup: dict | None = None
    ) -> int:
        payload = dict(chat_id=chat_id, text=text, parse_mode="HTML")
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return self._api("sendMessage", payload)["message_id"]

    def answer_callback(self, callback_id: str, text: str) -> None:
        self._api("answerCallbackQuery", dict(callback_query_id=callback_id, text=text))

    def edit_summary(
        self, chat_id: int, message_id: int, text: str, reply_markup: dict
    ) -> None:
        self._api(
            "editMessageText",
            dict(
                chat_id=chat_id,
                message_id=message_id,
                text=text,
                parse_mode="HTML",
                reply_markup=reply_markup,
            ),
            allow_not_modified=True,
        )

    def get_voice_file(self, file_id: str, destination: Path, max_bytes: int) -> None:
        metadata = self._api("getFile", dict(file_id=file_id))
        file_path = metadata.get("file_path", "")
        if (
            not file_path
            or PurePosixPath(file_path).is_absolute()
            or ".." in PurePosixPath(file_path).parts
            or metadata.get("file_size", 0) > max_bytes
        ):
            raise TelegramTransportError("Invalid or oversized voice file")
        try:
            with requests.get(
                f"https://api.telegram.org/file/bot{self.token}/{file_path}",
                stream=True,
                timeout=(5, 15),
            ) as response:
                response.raise_for_status()
                count = 0
                with destination.open("wb") as output:
                    for chunk in response.iter_content(65536):
                        count += len(chunk)
                        if count > max_bytes:
                            raise TelegramTransportError("Voice file too large")
                        output.write(chunk)
        except requests.RequestException:
            raise TelegramTransportError("Voice download failed") from None
