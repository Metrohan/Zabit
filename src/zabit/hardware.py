"""Hardware and environment detection for automatic Whisper profile selection."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from dataclasses import dataclass
from zabit import _proc
from zabit._tools import find_tool


@dataclass(frozen=True, slots=True)
class GpuInfo:
    name: str
    vram_mb: int


@dataclass(frozen=True, slots=True)
class HardwareReport:
    os_name: str
    cpu_cores: int
    gpu: GpuInfo | None
    ffmpeg_path: str | None
    ffprobe_path: str | None
    claude_path: str | None
    recommended_profile: str
    recommended_compute_type: str


def detect_nvidia_gpu() -> GpuInfo | None:
    """Detect the first NVIDIA GPU and its VRAM (MB) via nvidia-smi."""
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        return None
    try:
        proc = _proc.run(
            [
                nvidia_smi,
                "--query-gpu=name,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    if proc.returncode != 0:
        return None

    for line in proc.stdout.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 2:
            name = parts[0]
            try:
                vram_mb = int(float(parts[1]))
            except ValueError:
                continue
            return GpuInfo(name=name, vram_mb=vram_mb)
    return None


def recommend_profile_for_gpu(gpu: GpuInfo | None) -> tuple[str, str]:
    """Return (profile_name, compute_type) tailored to detected hardware."""
    if gpu is None:
        return ("cpu-fast", "int8")
    if gpu.vram_mb >= 7500:
        return ("gpu-fast", "float16")
    if gpu.vram_mb >= 4000:
        return ("gpu-fast", "int8_float16")
    return ("cpu-fast", "int8")


def detect_hardware(claude_command: str = "claude") -> HardwareReport:
    """Collect OS, CPU, NVIDIA GPU, and external tool availability."""
    gpu = detect_nvidia_gpu()
    profile, compute_type = recommend_profile_for_gpu(gpu)
    return HardwareReport(
        os_name=platform.system().lower(),
        cpu_cores=os.cpu_count() or 1,
        gpu=gpu,
        ffmpeg_path=find_tool("ffmpeg"),
        ffprobe_path=find_tool("ffprobe"),
        claude_path=shutil.which(claude_command),
        recommended_profile=profile,
        recommended_compute_type=compute_type,
    )
