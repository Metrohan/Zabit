"""Cross-platform audio device enumeration and short signal-level testing."""

from __future__ import annotations

import array
import math
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any

from zabit._portaudio import portaudio
from zabit import _proc
from zabit._tools import find_tool

_MAX_VOL_RE = re.compile(r"max_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", re.IGNORECASE)
_MEAN_VOL_RE = re.compile(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class AudioDevice:
    id: str
    label: str
    kind: str  # "mic" | "monitor"
    is_default: bool = False


def parse_pactl_sources(
    short_output: str,
    *,
    default_source: str = "",
    default_sink: str = "",
) -> tuple[list[AudioDevice], list[AudioDevice]]:
    """Parse `pactl list short sources` into (microphones, monitors)."""
    mics: list[AudioDevice] = []
    monitors: list[AudioDevice] = []
    default_monitor = f"{default_sink}.monitor" if default_sink else ""

    for line in short_output.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        name = parts[1].strip()
        if not name:
            continue
        short_label = name.split(".")[-1].replace("_", " ")
        if name.endswith(".monitor"):
            monitors.append(
                AudioDevice(
                    id=name,
                    label=f"{short_label} ({name[:38]}...)" if len(name) > 42 else name,
                    kind="monitor",
                    is_default=(name == default_monitor),
                )
            )
        else:
            mics.append(
                AudioDevice(
                    id=name,
                    label=f"{short_label} ({name[:38]}...)" if len(name) > 42 else name,
                    kind="mic",
                    is_default=(name == default_source),
                )
            )
    return (mics, monitors)


def list_audio_devices() -> dict[str, list[dict[str, object]]]:
    """List available microphones and system monitors on Linux or Windows."""
    system = platform.system().lower()
    if system == "linux":
        pactl = shutil.which("pactl")
        if not pactl:
            return {"microphones": [], "monitors": []}

        def _run(*args: str) -> str:
            proc = _proc.run([pactl, *args], capture_output=True, text=True, timeout=5, check=False)
            return proc.stdout.strip() if proc.returncode == 0 else ""

        mics, mons = parse_pactl_sources(
            _run("list", "short", "sources"),
            default_source=_run("get-default-source"),
            default_sink=_run("get-default-sink"),
        )
        return {
            "microphones": [
                {"id": d.id, "label": d.label, "is_default": d.is_default} for d in mics
            ],
            "monitors": [
                {"id": d.id, "label": d.label, "is_default": d.is_default} for d in mons
            ],
        }

    if system == "windows":
        try:
            import pyaudiowpatch as pyaudio
        except ImportError:
            return {"microphones": [], "monitors": []}

        with portaudio():
            pa = pyaudio.PyAudio()
            mics_out: list[dict[str, object]] = []
            mons_out: list[dict[str, object]] = []
            try:
                wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
                def_in = int(wasapi["defaultInputDevice"])
                def_out = int(wasapi["defaultOutputDevice"])
                for idx in range(pa.get_device_count()):
                    dev = pa.get_device_info_by_index(idx)
                    if dev.get("hostApi") != wasapi["index"]:
                        continue
                    if dev.get("isLoopbackDevice"):
                        mons_out.append({"id": str(dev["name"]), "label": str(dev["name"]), "is_default": False})
                    elif int(dev.get("maxInputChannels", 0)) > 0:
                        # The name and not the index: the recorder looks a device up
                        # by name, so an index saved here never matched anything and
                        # the recording fell back to the default microphone.
                        mics_out.append({"id": str(dev["name"]), "label": str(dev["name"]), "is_default": idx == def_in})
                if mons_out and def_out >= 0:
                    def_out_name = str(pa.get_device_info_by_index(def_out)["name"])
                    for m in mons_out:
                        if def_out_name in str(m["label"]):
                            m["is_default"] = True
                            break
            finally:
                pa.terminate()
        return {"microphones": mics_out, "monitors": mons_out}

    return {"microphones": [], "monitors": []}


def parse_volumedetect_output(stderr_text: str) -> dict[str, float | int]:
    """Parse ffmpeg volumedetect stderr into dB values and a 0-100 visual meter."""
    max_match = _MAX_VOL_RE.search(stderr_text)
    mean_match = _MEAN_VOL_RE.search(stderr_text)
    max_db = float(max_match.group(1)) if max_match else -91.0
    mean_db = float(mean_match.group(1)) if mean_match else -91.0
    # Map -60 dB .. 0 dB linearly to 0 .. 100
    level_pct = int(max(0.0, min(100.0, (max_db + 60.0) / 60.0 * 100.0)))
    return {
        "max_db": round(max_db, 1),
        "mean_db": round(mean_db, 1),
        "level_pct": level_pct,
        "has_signal": max_db > -55.0,
    }


def levels_from_pcm16(samples: array.array) -> dict[str, float | int | bool]:
    """Peak and mean of 16-bit samples, in the same shape volumedetect gives."""
    peak = max((abs(s) for s in samples), default=0)
    mean = math.sqrt(sum(s * s for s in samples) / len(samples)) if samples else 0.0
    max_db, mean_db = (20 * math.log10(v / 32768) if v > 0 else -91.0 for v in (peak, mean))
    return {
        "max_db": round(max_db, 1),
        "mean_db": round(mean_db, 1),
        "level_pct": int(max(0.0, min(100.0, (max_db + 60.0) / 60.0 * 100.0))),
        "has_signal": max_db > -55.0,
    }


def _find_microphone(pa: Any, wasapi_type: int, source_id: str | None) -> dict[str, Any]:
    """The WASAPI microphone with this name, or the default one for no name."""
    wasapi = pa.get_host_api_info_by_type(wasapi_type)
    wanted = (source_id or "").strip().casefold()
    if not wanted:
        return pa.get_device_info_by_index(int(wasapi["defaultInputDevice"]))
    for idx in range(pa.get_device_count()):
        dev = pa.get_device_info_by_index(idx)
        if (
            dev.get("hostApi") == wasapi["index"]
            and int(dev.get("maxInputChannels", 0)) > 0
            and wanted in str(dev["name"]).casefold()
        ):
            return dev
    raise RuntimeError(f"Mikrofon bulunamadı: {source_id}")


def _measure_windows(source_id: str | None, duration: float) -> dict[str, float | int | str]:
    """Listen to a microphone through WASAPI for a moment."""
    try:
        import pyaudiowpatch as pyaudio
    except ImportError as exc:
        raise RuntimeError('pyaudiowpatch kurulu değil: pip install -e ".[windows]"') from exc

    with portaudio():
        pa = pyaudio.PyAudio()
        try:
            dev = _find_microphone(pa, pyaudio.paWASAPI, source_id)
            rate = int(dev["defaultSampleRate"])
            frames = max(1, rate // 10)
            stream = pa.open(
                format=pyaudio.paInt16,
                channels=int(dev["maxInputChannels"]),
                rate=rate,
                input=True,
                input_device_index=int(dev["index"]),
                frames_per_buffer=frames,
            )
        except BaseException:
            pa.terminate()
            raise
    samples = array.array("h")
    try:
        for _ in range(int(max(0.5, min(5.0, duration)) * 10)):
            samples.frombytes(stream.read(frames, exception_on_overflow=False))
    finally:
        with portaudio():
            stream.close()
            pa.terminate()
    result: dict[str, float | int | str] = dict(levels_from_pcm16(samples))
    result["source"] = str(dev["name"])
    return result


def measure_audio_level(source_id: str | None = None, *, duration: float = 2.0) -> dict[str, float | int | str]:
    """Sample audio for `duration` seconds and return signal level metrics."""
    system = platform.system().lower()
    if system == "windows":
        return _measure_windows(source_id, duration)
    if system != "linux":
        return {"max_db": -91.0, "mean_db": -91.0, "level_pct": 0, "has_signal": False, "note": "Linux PulseAudio/PipeWire test"}

    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg bulunamadı.")

    target = (source_id or "").strip() or "default"
    proc = _proc.run(
        [
            ffmpeg,
            "-y",
            "-t",
            str(max(0.5, min(5.0, duration))),
            "-f",
            "pulse",
            "-i",
            target,
            "-af",
            "volumedetect",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        timeout=max(8, int(duration) + 6),
        check=False,
    )
    result: dict[str, float | int | str] = dict(parse_volumedetect_output(proc.stderr))
    result["source"] = target
    return result
