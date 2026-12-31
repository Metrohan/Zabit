"""Cross-platform audio device enumeration and short signal-level testing."""

from __future__ import annotations

import array
import math
import platform
import re
import shutil
import subprocess
import threading
import time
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


TEST_TONE_HZ = 440.0
TEST_TONE_PEAK = 3277
"""-20 dBFS: clearly audible, not startling in a headset."""
TONE_SHARE_FLOOR = 0.05
"""Share of the captured energy that must sit at the test tone.

An output with nothing playing hands back stale buffer contents instead of
silence (measured on idle AirPods: broadband noise peaking at -0.7 dBFS), so a
level alone proves nothing. Broadband noise puts about a thousandth of its
energy at any one frequency; the tone under loud music still clears a twentieth.
"""


def tone_pcm16(rate: int, seconds: float, channels: int) -> array.array:
    """The test tone on every channel, faded in and out so it does not click."""
    total = int(rate * seconds)
    fade = max(1, rate // 50)
    out = array.array("h")
    for i in range(total):
        gain = min(1.0, i / fade, (total - 1 - i) / fade)
        value = int(TEST_TONE_PEAK * gain * math.sin(2 * math.pi * TEST_TONE_HZ * i / rate))
        out.extend([value] * channels)
    return out


def tone_share(samples: array.array, rate: int, hz: float = TEST_TONE_HZ) -> float:
    """How much of the energy of `samples` sits at `hz`, from 0 to 1."""
    total = sum(s * s for s in samples)
    if not total:
        return 0.0
    coeff = 2 * math.cos(2 * math.pi * hz / rate)
    # Tenth-of-a-second pieces, each measured on its own. Measured on 30 Dec: one
    # pass over the whole capture gave 0.13 to 0.50 for a clean tone, because the
    # loopback hands the audio over in packets and the phase does not carry
    # across them.
    block = max(1, rate // 10)
    at_tone = 0.0
    for start in range(0, len(samples), block):
        piece = samples[start : start + block]
        s1 = s2 = 0.0
        for s in piece:
            s1, s2 = s + coeff * s1 - s2, s1
        at_tone += 2 * (s1 * s1 + s2 * s2 - coeff * s1 * s2) / len(piece)
    return max(0.0, min(1.0, at_tone / total))


def _find_output_pair(pa: Any, wasapi_type: int, monitor_id: str | None) -> tuple[dict[str, Any], dict[str, Any]]:
    """The loopback device with this name and the output it listens to.

    Without a name it is the default output, the one a recording puts in the
    main channel when nothing is chosen.
    """
    wasapi = pa.get_host_api_info_by_type(wasapi_type)
    outputs = [
        dev
        for dev in (pa.get_device_info_by_index(i) for i in range(pa.get_device_count()))
        if dev.get("hostApi") == wasapi["index"]
        and int(dev.get("maxOutputChannels", 0)) > 0
        and not dev.get("isLoopbackDevice")
    ]
    loopbacks = list(pa.get_loopback_device_info_generator())
    wanted = (monitor_id or "").strip().casefold()
    if wanted:
        loop = next((d for d in loopbacks if wanted in str(d["name"]).casefold()), None)
        if loop is None:
            raise RuntimeError(f"Ses çıkışı bulunamadı: {monitor_id}")
        out = next((d for d in outputs if str(d["name"]) in str(loop["name"])), None)
    else:
        out = pa.get_device_info_by_index(int(wasapi["defaultOutputDevice"]))
        loop = next((d for d in loopbacks if str(out["name"]) in str(d["name"])), None)
    if out is None or loop is None:
        raise RuntimeError(f"Ses çıkışı bulunamadı: {monitor_id or 'varsayılan çıkış'}")
    return out, loop


def _test_output_windows(monitor_id: str | None, duration: float) -> dict[str, float | int | str | bool]:
    """Play the test tone on an output and listen for it on that output's loopback."""
    try:
        import pyaudiowpatch as pyaudio
    except ImportError as exc:
        raise RuntimeError('pyaudiowpatch kurulu değil: pip install -e ".[windows]"') from exc

    with portaudio():
        pa = pyaudio.PyAudio()
        streams: list[Any] = []
        try:
            out_dev, loop_dev = _find_output_pair(pa, pyaudio.paWASAPI, monitor_id)
            out_rate, out_ch = int(out_dev["defaultSampleRate"]), min(2, int(out_dev["maxOutputChannels"]))
            rate, channels = int(loop_dev["defaultSampleRate"]), int(loop_dev["maxInputChannels"])
            frames = max(1, rate // 10)
            capture = pa.open(
                format=pyaudio.paInt16,
                channels=channels,
                rate=rate,
                input=True,
                input_device_index=int(loop_dev["index"]),
                frames_per_buffer=frames,
            )
            streams.append(capture)
            player = pa.open(
                format=pyaudio.paInt16,
                channels=out_ch,
                rate=out_rate,
                output=True,
                output_device_index=int(out_dev["index"]),
            )
            streams.append(player)
        except BaseException:
            for s in streams:
                s.close()
            pa.terminate()
            raise

    tone = tone_pcm16(out_rate, duration, out_ch).tobytes()
    played = threading.Thread(target=lambda: player.write(tone), daemon=True)
    heard = array.array("h")
    try:
        played.start()
        # A loopback read blocks for as long as nothing plays, so a broken output
        # would hang the panel. Take only what has already arrived.
        deadline = time.monotonic() + duration + 0.5
        while time.monotonic() < deadline:
            ready = capture.get_read_available()
            if ready <= 0:
                time.sleep(0.01)
                continue
            heard.frombytes(capture.read(ready, exception_on_overflow=False))
        played.join(timeout=2.0)
    finally:
        with portaudio():
            for s in streams:
                s.close()
            pa.terminate()
    first = heard[::channels]
    result: dict[str, float | int | str | bool] = dict(levels_from_pcm16(first))
    share = tone_share(first, rate)
    result["tone_share"] = round(share, 3)
    result["has_signal"] = bool(result["has_signal"]) and share >= TONE_SHARE_FLOOR
    result["source"] = str(loop_dev["name"])
    return result


def _find_linux_output_pair(monitor_id: str | None) -> tuple[str, str]:
    """Resolve (sink_name, monitor_source) on Linux via pactl."""
    pactl = shutil.which("pactl")
    if not pactl:
        raise RuntimeError("pactl bulunamadı.")

    def _run(*args: str) -> str:
        proc = _proc.run([pactl, *args], capture_output=True, text=True, timeout=5, check=False)
        return proc.stdout.strip() if proc.returncode == 0 else ""

    short_sources = _run("list", "short", "sources")
    default_sink = _run("get-default-sink")
    _, monitors = parse_pactl_sources(short_sources, default_sink=default_sink)

    wanted = (monitor_id or "").strip()
    if wanted:
        exact = next((m.id for m in monitors if m.id == wanted), None)
        if exact is None:
            wanted_cf = wanted.casefold()
            exact = next((m.id for m in monitors if wanted_cf in m.id.casefold()), None)
        if exact is None:
            raise RuntimeError(f"Ses çıkışı bulunamadı: {monitor_id}")
        monitor_source = exact
        sink_name = monitor_source.removesuffix(".monitor")
        return sink_name, monitor_source

    if not default_sink:
        raise RuntimeError("Ses çıkışı bulunamadı: varsayılan çıkış")
    monitor_source = f"{default_sink}.monitor"
    if monitors and all(m.id != monitor_source for m in monitors):
        raise RuntimeError(f"Ses çıkışı bulunamadı: {monitor_source}")
    return default_sink, monitor_source


def _test_output_linux(monitor_id: str | None, duration: float) -> dict[str, float | int | str | bool]:
    """Play a 440 Hz test tone to a PipeWire/PulseAudio sink and capture its monitor."""
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg bulunamadı.")

    sink_name, monitor_source = _find_linux_output_pair(monitor_id)
    rate = 48000
    tone = tone_pcm16(rate, duration, 2).tobytes()

    capture_cmd = [
        ffmpeg,
        "-y",
        "-v",
        "error",
        "-t",
        f"{duration + 0.5:.2f}",
        "-f",
        "pulse",
        "-i",
        monitor_source,
        "-ac",
        "1",
        "-ar",
        str(rate),
        "-f",
        "s16le",
        "pipe:1",
    ]
    paplay = shutil.which("paplay")
    pw_cat = shutil.which("pw-cat")
    if paplay:
        play_cmd = [
            paplay,
            f"--device={sink_name}",
            "--raw",
            "--format=s16le",
            f"--rate={rate}",
            "--channels=2",
        ]
    elif pw_cat:
        play_cmd = [
            pw_cat,
            "--playback",
            f"--target={sink_name}",
            f"--rate={rate}",
            "--channels=2",
            "--format=s16",
            "-",
        ]
    else:
        play_cmd = [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "s16le",
            "-ar",
            str(rate),
            "-ac",
            "2",
            "-i",
            "pipe:0",
            "-f",
            "pulse",
            sink_name,
        ]

    cap = _proc.popen(capture_cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    raw = b""
    try:
        time.sleep(0.15)
        player = _proc.popen(play_cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            player.communicate(input=tone, timeout=max(6.0, duration + 4.0))
        except subprocess.TimeoutExpired:
            player.kill()
            player.communicate()
        raw, _ = cap.communicate(timeout=max(8.0, duration + 5.0))
    except subprocess.TimeoutExpired:
        cap.kill()
        raw, _ = cap.communicate()
    finally:
        if cap.poll() is None:
            cap.kill()
            cap.wait()

    usable = len(raw) - (len(raw) % 2)
    heard = array.array("h")
    if usable > 0:
        heard.frombytes(raw[:usable])
    result: dict[str, float | int | str | bool] = dict(levels_from_pcm16(heard))
    share = tone_share(heard, rate)
    result["tone_share"] = round(share, 3)
    result["has_signal"] = bool(result["has_signal"]) and share >= TONE_SHARE_FLOOR
    result["source"] = monitor_source
    return result


def test_output_device(monitor_id: str | None = None, *, duration: float = 2.0) -> dict[str, float | int | str | bool]:
    """Play a tone on the chosen output and report whether a recording would hear it."""
    clamped = max(0.5, min(5.0, duration))
    system = platform.system().lower()
    if system == "windows":
        return _test_output_windows(monitor_id, clamped)
    if system == "linux":
        return _test_output_linux(monitor_id, clamped)
    raise RuntimeError("Hoparlör denemesi bu platformda desteklenmiyor.")


test_output_device.__test__ = False  # not a pytest test, whatever its name says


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
