"""Factory for selectable Whisper transcription backends."""

from __future__ import annotations

from zabit.config import ResolvedWhisper
from zabit.transcribers.base import Transcriber, format_transcript, transcribe_audio
from zabit.transcribers.local_whisper import LocalWhisperTranscriber
from zabit.transcribers.openai_api import OpenAIWhisperAPITranscriber


def create_transcriber(resolved: ResolvedWhisper) -> Transcriber:
    """Instantiate the configured transcription backend."""
    if resolved.backend == "local":
        return LocalWhisperTranscriber(
            model=resolved.model,
            device=resolved.device,
            compute_type=resolved.compute_type,
            vad_filter=resolved.vad_filter,
            offline=resolved.offline,
        )
    if resolved.backend == "api":
        return OpenAIWhisperAPITranscriber(
            base_url=resolved.api_base_url,
            model=resolved.api_model,
            api_key_env=resolved.api_key_env,
        )
    raise ValueError(f"Desteklenmeyen Whisper backend: {resolved.backend!r} ('local' veya 'api' olmalı)")


__all__ = [
    "LocalWhisperTranscriber",
    "OpenAIWhisperAPITranscriber",
    "Transcriber",
    "create_transcriber",
    "format_transcript",
    "transcribe_audio",
]
