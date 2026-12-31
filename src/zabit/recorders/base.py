"""Common Recorder protocol and recording path helpers."""

from __future__ import annotations

import math

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from zabit.config import default_data_dir
from zabit.vault_writer import slugify


@dataclass(frozen=True, slots=True)
class RecordingSession:
    """Metadata for an active or completed recording session."""

    output_path: Path
    backend: str
    started_at: datetime
    channels: int


class Recorder(Protocol):
    """Protocol implemented by all audio recorder backends."""

    @property
    def is_recording(self) -> bool:
        ...

    def start(self, output_path: Path | None = None) -> RecordingSession:
        """Start recording audio and return session handle."""
        ...

    def stop(self) -> Path:
        """Stop recording cleanly and return the finalized audio file path."""
        ...


def default_recording_path(
    title: str | None = None, ext: str = ".wav", data_dir: Path | None = None
) -> Path:
    """Build a timestamped recording file path outside the notes vault.

    `data_dir` is the configured data directory. Without it the OS default is
    used, which is what a caller holding no config gets; a caller that has one
    must pass it, or the audio lands in a different folder from the transcript
    and summary written for the same meeting.
    """
    rec_dir = (data_dir or default_data_dir()) / "recordings"
    rec_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    suffix = f"-{slugify(title, max_len=40)}" if title else ""
    if not ext.startswith("."):
        ext = f".{ext}"
    return rec_dir / f"{ts}{suffix}{ext}"


def _finite_db(db: float | None) -> float | None:
    """dBFS as a number JSON can carry; None for "no signal at all".

    json.dumps writes -inf as `-Infinity`, which is not JSON: the browser's
    parser throws, and one silent channel would freeze the whole panel.
    """
    return db if db is not None and math.isfinite(db) else None


def channel_meters(recorder: Any) -> dict[str, dict[str, float | bool | None]]:
    """Per-channel numbers for a live meter: peak dBFS, RMS dBFS and verdict.

    The text report answers "what happened"; a meter answers "is it working
    right now", and that is the question somebody asks while the meeting is
    still going. Both read the same two measurements, so the bar and the
    sentence can never disagree.
    """
    peaks = getattr(recorder, "channel_peaks", None) or {}
    if not peaks:
        return {}
    threshold = int(getattr(recorder, "SILENCE_PEAK", 150))
    weak_rms = float(getattr(recorder, "WEAK_RMS_DB", -50.0))
    rms_map = getattr(recorder, "channel_rms_db", None) or {}

    canli = getattr(recorder, "live_levels", None) or {}

    olcumler: dict[str, dict[str, float | bool | None]] = {}
    for key, peak in peaks.items():
        tepe_db = float("-inf") if peak <= 0 else 20 * math.log10(peak / 32767)
        rms = rms_map.get(key)
        sessiz = peak < threshold
        zayif = (not sessiz) and rms is not None and rms < weak_rms
        son_tepe, son_rms = canli.get(key, (0, None))
        olcumler[key] = {
            "peak_db": _finite_db(tepe_db),
            "rms_db": _finite_db(rms),
            "has_rms": rms is not None,
            "silent": sessiz,
            "weak": bool(zayif),
            "weak_rms_db": weak_rms,
            # The last second. The four above cover the whole recording and
            # carry the verdict; these two are what the bar moves with.
            "live_peak_db": _finite_db(20 * math.log10(son_tepe / 32767)) if son_tepe > 0 else None,
            "live_rms_db": _finite_db(son_rms),
        }
    return olcumler


def describe_channel_levels(recorder: Any) -> str:
    """Report per-channel peaks, naming any channel that stayed silent.

    This exists for a failure that leaves no trace otherwise: the recording
    runs, the file is the expected size, and the other party is simply not in
    it. Measured once on Windows: a 3-minute meeting whose system channel
    peaked at about -81 dBFS, because the loopback followed the default output
    device while the user listened on a headset. Nothing raised, and the
    transcript came back as a monologue.

    A peak above the silence threshold is not the same as a usable channel.
    Measured on 28 Dec during a live meeting: the microphone channel peaked at
    -17,8 dBFS, comfortably "not silent", while its RMS sat at -60 dBFS; one
    minute of it transcribed to 12 words against the system channel's 119. So
    the peak answers "did anything arrive" and the RMS answers "is there enough
    of it", and both are reported.

    Returns an empty string for recorders that do not measure levels.
    """
    peaks = getattr(recorder, "channel_peaks", None) or {}
    if not peaks:
        return ""
    threshold = int(getattr(recorder, "SILENCE_PEAK", 150))
    weak_rms = float(getattr(recorder, "WEAK_RMS_DB", -50.0))
    rms_map = getattr(recorder, "channel_rms_db", None) or {}
    labels = {"mic": "mikrofon", "system": "sistem sesi"}
    parts: list[str] = []
    silent: list[str] = []
    weak: list[str] = []
    for key, peak in peaks.items():
        label = labels.get(key, key)
        level = "-inf" if peak <= 0 else f"{20 * math.log10(peak / 32767):.0f}"
        rms = rms_map.get(key)
        if rms is not None and rms > float("-inf"):
            parts.append(f"{label} tepe {level} / ort {rms:.0f} dBFS")
        else:
            parts.append(f"{label} {level} dBFS")
        if peak < threshold:
            silent.append(label)
        elif rms is not None and rms < weak_rms:
            weak.append(f"{label} (ort {rms:.0f} dBFS)")
    line = "Kanal seviyeleri: " + ", ".join(parts)
    per_device = getattr(recorder, "loopback_peaks", None) or {}
    if len(per_device) > 1:
        # Every output device is captured and summed, so the "system" peak above is
        # the loudest of them. Listing each one separately shows which output the
        # audio actually came through, without calling the idle ones a fault: an
        # unused output is silent by definition and must not raise a warning.
        detail = ", ".join(
            f"{name}: {'-inf' if peak <= 0 else format(20 * math.log10(peak / 32767), '.0f')} dBFS"
            for name, peak in per_device.items()
        )
        line += "\n      Yakalanan cikislar: " + detail
    fallback = getattr(recorder, "mic_fallback", None)
    if fallback:
        line += "\n[UYARI] " + str(fallback)
    output_fallback = getattr(recorder, "loopback_fallback", None)
    if output_fallback:
        line += "\n[UYARI] " + str(output_fallback)
    problem = getattr(recorder, "health_problem", None)
    if problem:
        # The recording has a gap; the note has to say which channel lost time.
        line += "\n[UYARI] " + str(problem)
    if silent:
        line += (
            "\n[UYARI] Sessiz kalan kanal: "
            + ", ".join(silent)
            + ". Bu kanal kayda hic girmedi. Yanlis aygit secilmis olabilir; "
            "config'de [recorder] monitor_device (sistem sesi) ya da mic_device ile "
            "dogru aygiti sabitleyebilirsin."
        )
    if weak:
        line += (
            "\n[UYARI] Cok zayif kanal: "
            + ", ".join(weak)
            + ". Ses geliyor ama konusma cikarmaya yetmeyebilir: Windows'ta o aygitin "
            "seviyesini yukselt, ya da mikrofon kulaklikta degilse dizustunun "
            "mikrofonundan uzak kalmadigini kontrol et."
        )
    return line
