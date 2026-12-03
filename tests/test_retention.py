"""Tests for automatic audio recording retention cleanup."""

import os
from pathlib import Path

from zabit.retention import cleanup_old_recordings


def test_cleanup_old_recordings_removes_expired_and_keeps_fresh(tmp_path: Path):
    now = 1_800_000_000.0
    old_wav = tmp_path / "old-meeting.wav"
    old_cache = tmp_path / "old-meeting.wav.transcript.txt"
    fresh_wav = tmp_path / "fresh-meeting.wav"
    unrelated = tmp_path / "notes.md"

    for p in (old_wav, old_cache, fresh_wav, unrelated):
        p.write_text("data", encoding="utf-8")

    # 20 days old
    old_ts = now - (20 * 86400)
    os.utime(old_wav, (old_ts, old_ts))
    os.utime(unrelated, (old_ts, old_ts))
    # 2 days old
    fresh_ts = now - (2 * 86400)
    os.utime(fresh_wav, (fresh_ts, fresh_ts))

    removed = cleanup_old_recordings(tmp_path, retention_days=14, now=now)
    assert old_wav in removed
    assert old_cache in removed
    assert not old_wav.exists()
    assert not old_cache.exists()
    assert fresh_wav.exists()
    assert unrelated.exists()


def test_cleanup_old_recordings_disabled_when_zero(tmp_path: Path):
    wav = tmp_path / "ancient.wav"
    wav.write_bytes(b"RIFF")
    os.utime(wav, (1_000_000, 1_000_000))
    removed = cleanup_old_recordings(tmp_path, retention_days=0)
    assert removed == []
    assert wav.exists()
