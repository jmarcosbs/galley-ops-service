"""Transcribe Telegram voice notes with Amazon Transcribe streaming."""

from __future__ import annotations

import asyncio
from pathlib import Path

from amazon_transcribe.client import TranscribeStreamingClient
from amazon_transcribe.handlers import TranscriptResultStreamHandler
from amazon_transcribe.model import TranscriptEvent
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


class _TranscriptHandler(TranscriptResultStreamHandler):
    def __init__(self, output_stream):
        super().__init__(output_stream)
        self.transcripts: list[str] = []

    async def handle_transcript_event(self, transcript_event: TranscriptEvent):
        for result in transcript_event.transcript.results:
            if not result.is_partial and result.alternatives:
                text = result.alternatives[0].transcript.strip()
                if text:
                    self.transcripts.append(text)


async def _stream_ogg_opus(path: Path, sample_rate: int) -> str:
    client = TranscribeStreamingClient(region=settings.AWS_REGION)
    stream = await client.start_stream_transcription(
        language_code="pt-BR",
        media_sample_rate_hz=sample_rate,
        media_encoding="ogg-opus",
    )
    handler = _TranscriptHandler(stream.output_stream)

    async def send_audio():
        with path.open("rb") as audio_file:
            while chunk := audio_file.read(4096):
                await stream.input_stream.send_audio_event(audio_chunk=chunk)
        await stream.input_stream.end_stream()

    await asyncio.gather(send_audio(), handler.handle_events())
    return " ".join(handler.transcripts).strip()


def transcribe_audio(path: Path, mime_type: str) -> str:
    if mime_type != "audio/ogg":
        raise ImproperlyConfigured("Amazon Transcribe espera áudio Telegram Ogg/Opus")
    return asyncio.run(_stream_ogg_opus(path, sample_rate=48000))
