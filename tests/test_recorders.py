"""Tests for recorder factory, Linux PipeWire command builder, Windows PCM helpers, and OBS WS."""

import array
from pathlib import Path
from types import SimpleNamespace

import pytest

from zabit.config import RecorderConfig
from zabit.recorders import (
    LinuxPipeWireRecorder,
    OBSWebSocketRecorder,
    WindowsWASAPIRecorder,
    create_recorder,
)
from zabit.recorders.linux_pipewire import build_ffmpeg_command
from zabit.recorders.windows_wasapi import (
    downmix_to_mono_int16,
    interleave_stereo_pcm,
    resample_mono_int16,
)


def test_create_recorder_selects_platform_and_obs():
    assert isinstance(create_recorder(RecorderConfig(backend="native"), os_name="linux"), LinuxPipeWireRecorder)
    assert isinstance(create_recorder(RecorderConfig(backend="native"), os_name="windows"), WindowsWASAPIRecorder)
    assert isinstance(create_recorder(RecorderConfig(backend="obs"), os_name="linux"), OBSWebSocketRecorder)

    with pytest.raises(ValueError, match="Desteklenmeyen recorder"):
        create_recorder(RecorderConfig(backend="invalid"))


def test_linux_ffmpeg_command_dual_channel_and_mono_fallback(tmp_path: Path):
    out = tmp_path / "test.wav"
    cmd_dual, ch_dual = build_ffmpeg_command(
        out,
        mic_source="alsa_input.mic",
        monitor_source="alsa_output.spk.monitor",
    )
    assert ch_dual == 2
    assert "alsa_input.mic" in cmd_dual
    assert "alsa_output.spk.monitor" in cmd_dual
    assert "amerge=inputs=2" in " ".join(cmd_dual)

    cmd_mono, ch_mono = build_ffmpeg_command(out, mic_source="alsa_input.mic", monitor_source=None)
    assert ch_mono == 1
    assert "-ac" in cmd_mono and "1" in cmd_mono


def test_windows_pcm_downmix_resample_and_interleave():
    # Stereo input: L=100, R=300 -> mono average = 200
    stereo_in = array.array("h", [100, 300, -200, -400]).tobytes()
    mono = downmix_to_mono_int16(stereo_in, channels=2)
    assert list(mono) == [200, -300]

    # Resample 48kHz -> 16kHz (ratio 3:1)
    src = array.array("h", [0, 100, 200, 300, 400, 500])
    resampled = resample_mono_int16(src, src_rate=48000, dst_rate=16000)
    assert len(resampled) == 2

    # Interleave left=[10, 20], right=[30] -> [10, 30, 20, 0]
    interleaved = interleave_stereo_pcm(array.array("h", [10, 20]), array.array("h", [30]))
    unpacked = array.array("h")
    unpacked.frombytes(interleaved)
    assert list(unpacked) == [10, 30, 20, 0]


def test_obs_websocket_recorder_start_and_stop(tmp_path: Path):
    obs_file = tmp_path / "2026-12-02_21-10-00.mp4"

    class FakeOBSClient:
        def __init__(self, **_kwargs):
            self.active = False

        def get_record_status(self):
            return SimpleNamespace(output_active=self.active)

        def start_record(self):
            self.active = True

        def stop_record(self):
            self.active = False
            obs_file.write_bytes(b"fake-mp4-data")
            return SimpleNamespace(output_path=str(obs_file))

    rec = OBSWebSocketRecorder(client_factory=FakeOBSClient)
    session = rec.start()
    assert rec.is_recording is True
    assert session.backend == "obs-websocket"

    result_path = rec.stop()
    assert rec.is_recording is False
    assert result_path == obs_file
    assert result_path.exists()


def test_linux_pipewire_live_meters_from_wav_tail(tmp_path: Path):
    import time
    import wave

    from zabit.recorders import channel_meters

    wav_path = tmp_path / "live.wav"
    # Stereo: Left (mic) loud ~-6 dBFS, Right (system) silent
    pcm = array.array("h")
    for _ in range(1600):
        pcm.append(16384)
        pcm.append(0)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(pcm.tobytes())

    rec = LinuxPipeWireRecorder()
    rec._channels = 2
    rec._channel_names = ("mic", "system")
    rec._totals = {"mic": [0, 0, 0], "system": [0, 0, 0]}
    rec._recent = {}
    rec._meter_stop.clear()
    rec._read_wav_tail(wav_path)

    meters = channel_meters(rec)
    assert set(meters) == {"mic", "system"}
    assert meters["mic"]["silent"] is False
    assert meters["mic"]["live_rms_db"] == pytest.approx(-6.0, abs=0.2)
    assert meters["system"]["silent"] is True
    assert meters["system"]["live_rms_db"] is None

    # Old chunks fall out of the live window so the bar drops on silence
    rec._recent = {}
    rec._ingest_pcm(pcm.tobytes(), now=time.monotonic() - 5.0)
    assert rec.live_levels["mic"] == (0, None)


def test_linux_pipewire_live_meters_mono(tmp_path: Path):
    from zabit.recorders import channel_meters

    rec = LinuxPipeWireRecorder()
    rec._channels = 1
    rec._channel_names = ("mic",)
    rec._totals = {"mic": [0, 0, 0]}
    rec._recent = {}
    rec._meter_stop.clear()

    pcm = array.array("h", [8192, -8192] * 400).tobytes()
    rec._ingest_pcm(pcm)

    meters = channel_meters(rec)
    assert list(meters) == ["mic"]
    assert meters["mic"]["silent"] is False
    assert meters["mic"]["live_rms_db"] == pytest.approx(-12.0, abs=0.2)
