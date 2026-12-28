"""Factory for selectable cross-platform audio recorders (native / obs)."""

from __future__ import annotations

import platform

from zabit.config import RecorderConfig
from zabit.recorders.base import (
    Recorder,
    RecordingSession,
    default_recording_path,
    channel_meters,
    describe_channel_levels,
)
from zabit.recorders.linux_pipewire import LinuxPipeWireRecorder
from zabit.recorders.obs_ws import OBSWebSocketRecorder
from zabit.recorders.windows_wasapi import WindowsWASAPIRecorder


def create_recorder(cfg: RecorderConfig, *, os_name: str | None = None) -> Recorder:
    """Instantiate the configured audio recorder backend."""
    backend = cfg.backend.lower().strip()
    if backend == "obs":
        return OBSWebSocketRecorder(
            host=cfg.obs_host,
            port=cfg.obs_port,
            password=cfg.obs_password,
        )
    if backend == "native":
        target_os = (os_name or platform.system()).lower()
        if target_os == "linux":
            return LinuxPipeWireRecorder(
                mic_source=cfg.mic_device or None,
                monitor_source=cfg.monitor_device or None,
            )
        if target_os == "windows":
            return WindowsWASAPIRecorder(
                mic_hint=cfg.mic_device or None,
                loopback_hint=cfg.monitor_device or None,
            )
        raise RuntimeError(
            f"Native ses kaydı şu an Linux ve Windows destekliyor (algılanan: {target_os}). "
            "Alternatif olarak recorder.backend = 'obs' kullanabilirsin."
        )
    raise ValueError(f"Desteklenmeyen recorder backend: {cfg.backend!r} ('native' veya 'obs' olmalı)")


__all__ = [
    "LinuxPipeWireRecorder",
    "OBSWebSocketRecorder",
    "Recorder",
    "RecordingSession",
    "WindowsWASAPIRecorder",
    "create_recorder",
    "default_recording_path",
    "channel_meters",
    "describe_channel_levels",
]
