"""Automatic retention cleanup for processed audio recordings."""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Iterable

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


# A WAV header and nothing after it. Windows reports a loopback device per
# output, so a machine with a headset, speakers and a monitor writes one of
# these per unused output on every recording.
_EMPTY_WAV_BYTES = 128


def is_empty_side_file(path: Path) -> bool:
    """True for an extra-output file (`<recording>.cikisN.wav`) that holds no audio."""
    if not re.search(r"\.cikis\d+\.wav$", path.name):
        return False
    try:
        return path.stat().st_size <= _EMPTY_WAV_BYTES
    except OSError:
        return False


def discard_empty_side_files(
    recordings_dir: Path, *, in_use: Iterable[Path] = ()
) -> list[Path]:
    """Delete extra-output files that hold no audio, whenever they turn up.

    The recorder already drops these when it stops, but the handle is not
    always free at that moment: measured 28 Dec, the same deletion worked in
    two runs and failed silently in a third. This is the second layer, run on
    the next pass, so a file that was locked once does not sit there forever.

    Only `.cikisN.wav` files are considered, and only while they are smaller
    than a WAV header plus a little: a real recording is never touched, even
    when its own channel happened to be silent.

    `in_use` names the main recordings still open. A recording that has just
    started has side files that are nothing but a header so far, and they look
    exactly like the leftovers this removes.
    """
    if not recordings_dir.is_dir():
        return []

    canli = {p.stem for p in in_use}
    atilan: list[Path] = []
    for entry in recordings_dir.iterdir():
        if not entry.is_file() or not is_empty_side_file(entry):
            continue
        if entry.stem.rsplit(".", 1)[0] in canli:
            continue
        try:
            entry.unlink()
            atilan.append(entry)
        except OSError:
            continue  # still locked, or already gone: the next pass sees it
    return atilan
