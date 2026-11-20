from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from ai.transcription import transcribe_audio


@override_settings(
    AI_MODEL="test", GOOGLE_CLOUD_PROJECT="test-project", GOOGLE_CLOUD_LOCATION="global"
)
class TranscriptionTests(SimpleTestCase):
    @patch("ai.transcription.genai.Client")
    def test_audio_is_transcribed_as_data_not_tools(self, client):
        client.return_value.models.generate_content.return_value.text = (
            "Mesa 12, uma batata"
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "voice.ogg"
            path.write_bytes(b"ogg")
            self.assertEqual(transcribe_audio(path, "audio/ogg"), "Mesa 12, uma batata")
        self.assertEqual(
            client.return_value.models.generate_content.call_args.kwargs["model"],
            "test",
        )
