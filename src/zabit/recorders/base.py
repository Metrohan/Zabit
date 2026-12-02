"""Common Recorder protocol and recording path helpers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from zabit.config import default_data_dir
from zabit.vault_writer import slugify


@dataclass(frozen=True, slots=True)
class RecordingSession:
    """Metadata for an active or completed recording session."""

    output_path: Path
    backend: str
    started_at: datetime
    channels: int


class Recorder(Protocol):
    """Protocol implemented by all audio recorder backends."""

    @property
    def is_recording(self) -> bool:
        ...

    def start(self, output_path: Path | None = None) -> RecordingSession:
        """Start recording audio and return session handle."""
        ...

    def stop(self) -> Path:
        """Stop recording cleanly and return the finalized audio file path."""
        ...


def default_recording_path(title: str | None = None, ext: str = ".wav") -> Path:
    """Build a timestamped recording file path outside the notes vault."""
    rec_dir = default_data_dir() / "recordings"
    rec_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    suffix = f"-{slugify(title, max_len=40)}" if title else ""
    if not ext.startswith("."):
        ext = f".{ext}"
    return rec_dir / f"{ts}{suffix}{ext}"
