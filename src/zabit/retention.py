"""Automatic retention cleanup for processed audio recordings."""

from __future__ import annotations

import time
from pathlib import Path

AUDIO_EXTENSIONS = {".wav", ".m4a", ".mp3", ".mp4", ".mkv", ".ogg", ".flac"}


def cleanup_old_recordings(recordings_dir: Path, retention_days: int, *, now: float | None = None) -> list[Path]:
    """Delete audio recordings (and their .transcript.txt caches) older than `retention_days`.

    If `retention_days <= 0`, cleanup is disabled and nothing is deleted.
    """
    if retention_days <= 0 or not recordings_dir.is_dir():
        return []

    cutoff = (now if now is not None else time.time()) - (retention_days * 86400.0)
    removed: list[Path] = []

    for entry in recordings_dir.iterdir():
        if not entry.is_file():
            continue
        if entry.suffix.lower() not in AUDIO_EXTENSIONS:
            continue
        try:
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        if mtime < cutoff:
            try:
                entry.unlink()
                removed.append(entry)
            except OSError:
                continue
            cache = entry.with_suffix(entry.suffix + ".transcript.txt")
            if cache.exists():
                try:
                    cache.unlink()
                    removed.append(cache)
                except OSError:
                    pass
    return removed
