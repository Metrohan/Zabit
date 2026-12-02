"""Tests for dual-channel merging, formatting, and OpenAI-compatible API transcriber."""

from pathlib import Path

import httpx
import pytest

from zabit.models import Segment
from zabit.transcribers.base import (
    format_timestamp,
    format_transcript,
    merge_channel_segments,
)
from zabit.transcribers.openai_api import OpenAIWhisperAPITranscriber


def test_format_timestamp_minutes_and_hours():
    assert format_timestamp(0) == "00:00"
    assert format_timestamp(75.9) == "01:15"
    assert format_timestamp(3665) == "01:01:05"


def test_merge_channel_segments_chronological():
    left = [
        Segment(start=1.0, end=3.0, text="Merhaba, başlayalım mı?"),
        Segment(start=10.5, end=12.0, text="Tamam, bunu ben alıyorum."),
    ]
    right = [
        Segment(start=4.0, end=8.0, text="Evet, bugünkü gündem iki madde."),
        Segment(start=11.0, end=13.0, text="   "),
    ]
    merged = merge_channel_segments(left, right, self_name="Alice", other_name="Other")
    assert len(merged) == 3
    assert [s.speaker for s in merged] == ["Alice", "Other", "Alice"]
    formatted = format_transcript(merged)
    assert "[00:01] Alice: Merhaba, başlayalım mı?" in formatted
    assert "[00:04] Other: Evet, bugünkü gündem iki madde." in formatted
    assert "[00:10] Alice: Tamam, bunu ben alıyorum." in formatted


def test_openai_api_transcriber_parses_verbose_json(tmp_path: Path):
    sample = tmp_path / "clip.wav"
    sample.write_bytes(b"RIFF0000WAVEfmt ")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/audio/transcriptions")
        assert request.headers["Authorization"] == "Bearer test-key"
        return httpx.Response(
            200,
            json={
                "segments": [
                    {"start": 0.5, "end": 2.1, "text": "Merhaba ekip"},
                    {"start": 2.5, "end": 4.0, "text": "Deploy bugün 18'de"},
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    tr = OpenAIWhisperAPITranscriber(
        base_url="https://api.example.com/v1",
        model="whisper-large-v3-turbo",
        api_key="test-key",
        client=client,
    )
    segs = tr.transcribe_file(sample, language="tr")
    assert len(segs) == 2
    assert segs[0].text == "Merhaba ekip"
    assert segs[1].start == pytest.approx(2.5)


def test_openai_api_transcriber_missing_key_raises(tmp_path: Path, monkeypatch):
    sample = tmp_path / "clip.wav"
    sample.write_bytes(b"data")
    monkeypatch.delenv("MISSING_TEST_KEY", raising=False)
    tr = OpenAIWhisperAPITranscriber(
        base_url="https://api.groq.com/openai/v1",
        api_key_env="MISSING_TEST_KEY",
    )
    with pytest.raises(RuntimeError, match="MISSING_TEST_KEY"):
        tr.transcribe_file(sample)
