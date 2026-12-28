"""Transcriber base protocol, dual-channel splitting, and transcript formatting."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Protocol

from zabit.models import Segment
from zabit import _proc
from zabit._tools import find_tool


class Transcriber(Protocol):
    """Protocol implemented by all transcription backends."""

    def transcribe_file(self, audio_path: Path, language: str = "tr") -> list[Segment]:
        """Transcribe a single mono/mixed audio file into timestamped segments."""
        ...


def format_timestamp(seconds: float) -> str:
    """Format seconds as MM:SS or HH:MM:SS."""
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_transcript(segments: list[Segment]) -> str:
    """Render timestamped segments into readable dialogue lines."""
    lines: list[str] = []
    for seg in segments:
        text = seg.text.strip()
        if not text:
            continue
        ts = format_timestamp(seg.start)
        if seg.speaker:
            lines.append(f"[{ts}] {seg.speaker}: {text}")
        else:
            lines.append(f"[{ts}] {text}")
    return "\n".join(lines)


def merge_channel_segments(
    left_segments: list[Segment],
    right_segments: list[Segment],
    self_name: str = "Me",
    other_name: str = "Other",
) -> list[Segment]:
    """Label left/right channel segments and sort chronologically."""
    merged: list[Segment] = []
    for seg in left_segments:
        if seg.text.strip():
            merged.append(Segment(start=seg.start, end=seg.end, text=seg.text.strip(), speaker=self_name))
    for seg in right_segments:
        if seg.text.strip():
            merged.append(Segment(start=seg.start, end=seg.end, text=seg.text.strip(), speaker=other_name))
    merged.sort(key=lambda s: (s.start, s.end))
    return merged


def probe_audio_channels(audio_path: Path) -> int:
    """Return channel count of the first audio stream via ffprobe (defaults to 1)."""
    ffprobe = find_tool("ffprobe")
    if not ffprobe:
        return 1
    proc = _proc.run(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=channels",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return 1
    try:
        return max(1, int(proc.stdout.strip().splitlines()[0]))
    except (IndexError, ValueError):
        return 1


def extract_mono_channel(audio_path: Path, channel_index: int, output_wav: Path) -> Path:
    """Extract a single channel (0=left, 1=right) into a 16 kHz mono WAV for Whisper."""
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg bulunamadı; çift kanal ayrıştırma için ffmpeg gerekir.")
    pan_expr = "mono|c0=FL" if channel_index == 0 else "mono|c0=FR"
    proc = _proc.run(
        [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-i",
            str(audio_path),
            "-af",
            f"pan={pan_expr}",
            "-ar",
            "16000",
            "-ac",
            "1",
            str(output_wav),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg kanal çıkarma başarısız (ch={channel_index}): {proc.stderr.strip()}")
    return output_wav


def transcribe_audio(
    transcriber: Transcriber,
    audio_path: Path,
    *,
    language: str = "en",
    dual_channel: bool = True,
    self_name: str = "Me",
    other_name: str = "Other",
) -> list[Segment]:
    """Transcribe an audio/video file, splitting stereo channels when enabled."""
    if not audio_path.exists():
        raise FileNotFoundError(f"Ses dosyası bulunamadı: {audio_path}")

    channels = probe_audio_channels(audio_path) if dual_channel else 1
    if dual_channel and channels == 2 and find_tool("ffmpeg"):
        with tempfile.TemporaryDirectory(prefix="mp_ch_") as tmp:
            tmp_dir = Path(tmp)
            left_wav = extract_mono_channel(audio_path, 0, tmp_dir / "left.wav")
            right_wav = extract_mono_channel(audio_path, 1, tmp_dir / "right.wav")
            left_segs = transcriber.transcribe_file(left_wav, language=language)
            right_segs = transcriber.transcribe_file(right_wav, language=language)
        return merge_channel_segments(left_segs, right_segs, self_name=self_name, other_name=other_name)

    return transcriber.transcribe_file(audio_path, language=language)
