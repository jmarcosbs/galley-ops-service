from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from telegram.client import TelegramClient, TelegramTransportError


@override_settings(TELEGRAM_TOKEN="123:test")
class ClientTests(SimpleTestCase):
    @patch("telegram.client.requests.post")
    def test_existing_notifications_still_work(self, post):
        response = TelegramClient().send_message("kitchen", "<b>Pedido</b>")
        self.assertIs(response, post.return_value)
        self.assertEqual(post.call_args.kwargs["json"]["text"], "<b>Pedido</b>")

    @patch("telegram.client.requests.get")
    @patch("telegram.client.requests.post")
    def test_download_enforces_stream_limit(self, post, get):
        post.return_value.json.return_value = {
            "ok": True,
            "result": {"file_path": "voice/file.oga"},
        }
        get.return_value.__enter__.return_value.iter_content.return_value = [
            b"123",
            b"456",
        ]
        with (
            TemporaryDirectory() as directory,
            self.assertRaises(TelegramTransportError),
        ):
            TelegramClient().get_voice_file("file", Path(directory) / "voice.oga", 5)

    @patch("telegram.client.requests.post")
    def test_error_does_not_expose_token(self, post):
        import requests

        post.side_effect = requests.Timeout(
            "https://api.telegram.org/bot123:test/token"
        )
        with self.assertRaises(TelegramTransportError) as error:
            TelegramClient().send_private_message(123, "Hi")
        self.assertNotIn("123:test", str(error.exception))

    @patch("telegram.client.requests.post")
    def test_edit_summary_accepts_already_applied_edit(self, post):
        import requests

        post.return_value.json.return_value = {
            "ok": False,
            "description": "Bad Request: message is not modified",
        }
        post.return_value.raise_for_status.side_effect = requests.HTTPError()
        markup = {"inline_keyboard": [[{"text": "Confirmar", "disabled": {}}]]}
        TelegramClient().edit_summary(123, 42, "Confirmado", markup)
        self.assertEqual(post.call_args.args[0].rsplit("/", 1)[-1], "editMessageText")
        self.assertEqual(post.call_args.kwargs["json"]["reply_markup"], markup)
