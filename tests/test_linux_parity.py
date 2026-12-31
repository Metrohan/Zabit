"""Linux feature parity tests: speaker test, pinned device fallback, and controller wiring."""

from __future__ import annotations

import array
import random
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from zabit import audio_devices
from zabit.config import AppConfig
from zabit.controller import PipelineController, PipelineState
from zabit.recorders import describe_channel_levels
from zabit.recorders import linux_pipewire


_PACTL_SOURCES = (
    "0\talsa_output.pci-0000_00_1f.3.analog-stereo.monitor\tPipeWire\ts32le 2ch 48000Hz\tIDLE\n"
    "1\talsa_input.pci-0000_00_1f.3.analog-stereo\tPipeWire\ts32le 2ch 48000Hz\tSUSPENDED\n"
    "2\tbluez_output.AA_BB.1.monitor\tPipeWire\ts16le 2ch 48000Hz\tIDLE\n"
)


def _fake_pactl_run(default_sink: str = "alsa_output.pci-0000_00_1f.3.analog-stereo", sources: str = _PACTL_SOURCES):
    def _run(cmd, **_kwargs):
        args = cmd[1:]
        if args == ["list", "short", "sources"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=sources, stderr="")
        if args == ["get-default-sink"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=f"{default_sink}\n", stderr="")
        if args == ["get-default-source"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="alsa_input.pci-0000_00_1f.3.analog-stereo\n", stderr="")
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")

    return _run


class _FakePopen:
    def __init__(self, stdout_bytes: bytes = b""):
        self._stdout = stdout_bytes
        self._code: int | None = None
        self.received: bytes | None = None

    def communicate(self, input: bytes | None = None, timeout: float | None = None):
        self.received = input
        self._code = 0
        return (self._stdout, b"")

    def poll(self):
        return self._code

    def kill(self):
        self._code = -9

    def wait(self, timeout=None):
        self._code = 0
        return 0


def test_linux_output_test_detects_440hz_tone(monkeypatch):
    monkeypatch.setattr(audio_devices.platform, "system", lambda: "Linux")
    monkeypatch.setattr(audio_devices, "find_tool", lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None)
    monkeypatch.setattr(
        audio_devices.shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name in {"pactl", "paplay"} else None,
    )
    monkeypatch.setattr(audio_devices._proc, "run", _fake_pactl_run())
    monkeypatch.setattr(audio_devices.time, "sleep", lambda _s: None)

    captured_tone = audio_devices.tone_pcm16(48000, 0.5, 1).tobytes()
    seen_cmds: list[list[str]] = []

    def _fake_popen(cmd, **_kwargs):
        seen_cmds.append(list(cmd))
        if cmd[0].endswith("ffmpeg"):
            return _FakePopen(stdout_bytes=captured_tone)
        return _FakePopen()

    monkeypatch.setattr(audio_devices._proc, "popen", _fake_popen)

    result = audio_devices.test_output_device(None, duration=0.5)
    assert result["has_signal"] is True
    assert float(result["tone_share"]) >= 0.8
    assert result["source"] == "alsa_output.pci-0000_00_1f.3.analog-stereo.monitor"
    assert any("--device=alsa_output.pci-0000_00_1f.3.analog-stereo" in c for c in seen_cmds)


def test_linux_output_test_rejects_broadband_noise(monkeypatch):
    monkeypatch.setattr(audio_devices.platform, "system", lambda: "Linux")
    monkeypatch.setattr(audio_devices, "find_tool", lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None)
    monkeypatch.setattr(
        audio_devices.shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name in {"pactl", "pw-cat"} else None,
    )
    monkeypatch.setattr(audio_devices._proc, "run", _fake_pactl_run())
    monkeypatch.setattr(audio_devices.time, "sleep", lambda _s: None)

    rng = random.Random(42)
    noise = array.array("h", (rng.randint(-12000, 12000) for _ in range(24000))).tobytes()

    def _fake_popen(cmd, **_kwargs):
        if cmd[0].endswith("ffmpeg"):
            return _FakePopen(stdout_bytes=noise)
        return _FakePopen()

    monkeypatch.setattr(audio_devices._proc, "popen", _fake_popen)

    result = audio_devices.test_output_device("bluez_output.AA_BB.1.monitor", duration=0.5)
    assert result["has_signal"] is False
    assert float(result["tone_share"]) < audio_devices.TONE_SHARE_FLOOR
    assert result["source"] == "bluez_output.AA_BB.1.monitor"


def test_linux_output_test_raises_when_pinned_monitor_missing(monkeypatch):
    monkeypatch.setattr(audio_devices.platform, "system", lambda: "Linux")
    monkeypatch.setattr(audio_devices, "find_tool", lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None)
    monkeypatch.setattr(audio_devices.shutil, "which", lambda name: "/usr/bin/pactl" if name == "pactl" else None)
    monkeypatch.setattr(audio_devices._proc, "run", _fake_pactl_run())

    with pytest.raises(RuntimeError, match="Ses çıkışı bulunamadı"):
        audio_devices.test_output_device("nonexistent_headset.monitor", duration=0.5)


def test_linux_recorder_falls_back_when_pinned_monitor_missing(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(linux_pipewire, "find_tool", lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None)
    monkeypatch.setattr(linux_pipewire.shutil, "which", lambda name: "/usr/bin/pactl" if name == "pactl" else None)
    monkeypatch.setattr(linux_pipewire._proc, "run", _fake_pactl_run())

    started_cmds: list[list[str]] = []
    fake_proc = MagicMock()
    fake_proc.poll.return_value = None

    def _fake_popen(cmd, **_kwargs):
        started_cmds.append(list(cmd))
        return fake_proc

    monkeypatch.setattr(linux_pipewire._proc, "popen", _fake_popen)

    rec = linux_pipewire.LinuxPipeWireRecorder(
        monitor_source="missing_headset.monitor",
    )
    out_wav = tmp_path / "meeting.wav"
    session = rec.start(out_wav)
    try:
        assert session.channels == 2
        assert rec.loopback_fallback is not None
        assert "missing_headset.monitor" in rec.loopback_fallback
        assert rec.selected_loopback == "alsa_output.pci-0000_00_1f.3.analog-stereo.monitor"
        assert "alsa_output.pci-0000_00_1f.3.analog-stereo.monitor" in started_cmds[0]

        # Controller exposes the same panel strip payload as Windows
        ctrl = PipelineController(AppConfig())
        ctrl._state = PipelineState.RECORDING
        ctrl._recorder = rec
        assert ctrl.output_fallback == {
            "wanted": "missing_headset.monitor",
            "used": "alsa_output.pci-0000_00_1f.3.analog-stereo.monitor",
        }

        # Note level line carries the fallback warning
        rec._ingest_pcm(array.array("h", [4000, 4000] * 160).tobytes())
        summary = describe_channel_levels(rec)
        assert "[UYARI]" in summary
        assert "missing_headset.monitor" in summary
    finally:
        rec._meter_stop.set()
        if rec._meter_thread is not None:
            rec._meter_thread.join(timeout=2.0)


def test_linux_recorder_falls_back_when_pinned_mic_missing(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(linux_pipewire, "find_tool", lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None)
    monkeypatch.setattr(linux_pipewire.shutil, "which", lambda name: "/usr/bin/pactl" if name == "pactl" else None)
    monkeypatch.setattr(linux_pipewire._proc, "run", _fake_pactl_run())

    fake_proc = MagicMock()
    fake_proc.poll.return_value = None
    monkeypatch.setattr(linux_pipewire._proc, "popen", lambda cmd, **_kw: fake_proc)

    rec = linux_pipewire.LinuxPipeWireRecorder(
        mic_source="missing_usb_mic",
        monitor_source="bluez_output.AA_BB.1.monitor",
    )
    rec.start(tmp_path / "meeting.wav")
    try:
        assert rec.mic_fallback is not None
        assert "missing_usb_mic" in rec.mic_fallback
        assert rec.selected_mic == "alsa_input.pci-0000_00_1f.3.analog-stereo"
        assert rec.loopback_fallback is None
        assert rec.selected_loopback == "bluez_output.AA_BB.1.monitor"
    finally:
        rec._meter_stop.set()
        if rec._meter_thread is not None:
            rec._meter_thread.join(timeout=2.0)
