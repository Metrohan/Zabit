"""Tests for v0.2.0 native UX features: audio devices, call detection, live notes, team share, toggle."""

from datetime import datetime
from pathlib import Path

import httpx

from zabit.audio_devices import parse_pactl_sources, parse_volumedetect_output
from zabit.call_detector import CallDetector, parse_pactl_source_outputs
from zabit.config import AppConfig, VaultConfig
from zabit.controller import PipelineController
from zabit.desktop_app import toggle_running_daemon
from zabit.models import MeetingMetadata, Segment, SummaryResult
from zabit.recorders.base import RecordingSession
from zabit.summarizer import build_summary_prompt
from zabit.web_ui import WebUIServer


def test_parse_pactl_sources_splits_mics_and_monitors():
    sample = (
        "42\talsa_input.pci-mic\tPipeWire\ts32le 2ch 48000Hz\tSUSPENDED\n"
        "43\talsa_output.pci-spk.monitor\tPipeWire\tfloat32le 2ch 48000Hz\tRUNNING\n"
    )
    mics, mons = parse_pactl_sources(
        sample,
        default_source="alsa_input.pci-mic",
        default_sink="alsa_output.pci-spk",
    )
    assert len(mics) == 1 and mics[0].is_default is True
    assert len(mons) == 1 and mons[0].is_default is True


def test_parse_volumedetect_output_maps_db_to_level():
    loud = "[Parsed_volumedetect_0] mean_volume: -18.5 dB\nmax_volume: -6.0 dB\n"
    res = parse_volumedetect_output(loud)
    assert res["max_db"] == -6.0
    assert res["has_signal"] is True
    assert res["level_pct"] == 90

    silent = "[Parsed_volumedetect_0] mean_volume: -91.0 dB\nmax_volume: -91.0 dB\n"
    res2 = parse_volumedetect_output(silent)
    assert res2["has_signal"] is False
    assert res2["level_pct"] == 0


def test_parse_pactl_source_outputs_detects_calls_and_ignores_ffmpeg():
    sample = """
Source Output #10
\tCorked: no
\tProperties:
\t\tapplication.name = "ffmpeg"
\t\tapplication.process.binary = "ffmpeg"

Source Output #11
\tCorked: no
\tProperties:
\t\tapplication.name = "Chromium"
\t\tapplication.process.binary = "chromium-browser"

Source Output #12
\tCorked: yes
\tProperties:
\t\tapplication.name = "Discord"
"""
    apps = parse_pactl_source_outputs(sample)
    assert apps == ["Chromium"]


def test_call_detector_sustained_trigger_cooldown_and_end():
    det = CallDetector(sustained_seconds=5.0, cooldown_seconds=600.0)
    assert det.update(["Chromium"], now=100.0).started_app is None
    assert det.update(["Chromium"], now=103.0).started_app is None
    sig = det.update(["Chromium"], now=106.0)
    assert sig.started_app == "Chromium"

    # Cooldown prevents immediate re-trigger
    assert det.update(["Chromium"], now=115.0).started_app is None

    # Track active call and detect call end when app releases mic
    det.mark_recording_call("Chromium")
    end_sig = det.update([], now=200.0)
    assert end_sig.ended_app == "Chromium"


def test_live_notes_injected_into_summary_prompt():
    meta = MeetingMetadata(
        title="Sprint Sync",
        date="2026-12-04",
        user_notes="- Ship v0.2.0 today\n- Confirm Windows test",
    )
    prompt = build_summary_prompt("[00:01] Alice: Hi", meta, language="en")
    assert "<user_notes>" in prompt
    assert "Ship v0.2.0 today" in prompt


class _StubRecorder:
    def __init__(self, out: Path):
        self._out = out
        self.is_recording = False

    def start(self, output_path: Path | None = None) -> RecordingSession:
        self.is_recording = True
        return RecordingSession(output_path=self._out, backend="stub", started_at=datetime.now(), channels=2)

    def stop(self) -> Path:
        self.is_recording = False
        self._out.write_bytes(b"RIFF0000WAVE")
        return self._out


class _QuietNotifier:
    def info(self, title: str, body: str) -> None:
        return

    def prompt_start_recording(self, meeting_title: str, time_label: str) -> bool:
        return False


def test_live_notes_team_share_and_hotkey_toggle(tmp_path: Path):
    cfg = AppConfig(vault=VaultConfig(path=tmp_path / "vault", auto_sync=False))
    captured_notes: list[str] = []

    def fake_summarize(_tr, meta: MeetingMetadata, _projects):
        captured_notes.append(meta.user_notes)
        return SummaryResult(
            project="inbox",
            summary_markdown="## Executive Summary\n- Shipped v0.2.0.",
            provider_used="claude",
        )

    ctrl = PipelineController(
        cfg,
        notifier=_QuietNotifier(),
        recorder_factory=lambda _c: _StubRecorder(tmp_path / "rec.wav"),
        transcribe_fn=lambda _r, _p, _l, _s: [Segment(0.0, 2.0, "All done.", "Alice")],
        summarize_fn=fake_summarize,
    )
    cfg_path = tmp_path / "config.toml"
    srv = WebUIServer(ctrl, config_path=cfg_path, port=0)
    base_url = srv.start().rstrip("/")

    try:
        # 1. Global hotkey toggle starts recording via runtime.json
        assert toggle_running_daemon(tmp_path, title="Hotkey Call") == "started"
        assert ctrl.state.value == "recording"

        # 2. Save live notes via /api/notes
        r_notes = httpx.post(
            f"{base_url}/api/notes",
            headers={"X-CSRF-Token": srv.csrf_token},
            json={"notes": "- Important deadline Friday"},
            timeout=5.0,
        )
        assert r_notes.status_code == 200
        assert ctrl.live_notes == "- Important deadline Friday"

        # 3. Stop synchronously and verify notes + team share text
        ctrl.stop_and_process(background=False)
        assert captured_notes == ["- Important deadline Friday"]
        assert "Shipped v0.2.0." in ctrl.last_summary_markdown
        assert "*Executive Summary*" in ctrl.last_share_text
    finally:
        srv.stop()
    assert not (tmp_path / "runtime.json").exists()
