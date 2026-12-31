"""Linux PipeWire / PulseAudio dual-channel recorder powered by ffmpeg."""

from __future__ import annotations

import array
import math
import shutil
import signal
import subprocess
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from zabit.recorders.base import RecordingSession, default_recording_path
from zabit import _proc
from zabit._tools import find_tool

_WAV_HEADER_BYTES = 44


def list_linux_audio_sources() -> list[str]:
    """Return available PipeWire/PulseAudio source names via `pactl list short sources`."""
    pactl = shutil.which("pactl")
    if not pactl:
        return []
    proc = _proc.run(
        [pactl, "list", "short", "sources"],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    if proc.returncode != 0:
        return []
    names: list[str] = []
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[1].strip():
            names.append(parts[1].strip())
    return names


def detect_linux_audio_sources() -> tuple[str | None, str | None]:
    """Detect (default_mic_source, default_sink_monitor) via pactl."""
    pactl = shutil.which("pactl")
    if not pactl:
        return ("default", None)

    def _run(*args: str) -> str:
        proc = _proc.run(
            [pactl, *args],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return proc.stdout.strip() if proc.returncode == 0 else ""

    mic = _run("get-default-source") or "default"
    sink = _run("get-default-sink")
    monitor = f"{sink}.monitor" if sink else None

    # Verify monitor actually exists in pactl sources list
    if monitor:
        sources_out = _run("list", "short", "sources")
        if sources_out and monitor not in sources_out:
            monitor = None

    # Avoid recording monitor twice if default-source itself is a monitor
    if mic.endswith(".monitor"):
        return (None, mic)

    return (mic, monitor)


def build_ffmpeg_command(
    output_path: Path,
    *,
    mic_source: str | None,
    monitor_source: str | None,
    ffmpeg_path: str = "ffmpeg",
    sample_rate: int = 16000,
) -> tuple[list[str], int]:
    """Build ffmpeg PulseAudio/PipeWire capture command and return (cmd, channels)."""
    if mic_source and monitor_source:
        cmd = [
            ffmpeg_path,
            "-y",
            "-v",
            "error",
            "-f",
            "pulse",
            "-i",
            mic_source,
            "-f",
            "pulse",
            "-i",
            monitor_source,
            "-filter_complex",
            "[0:a]aformat=channel_layouts=mono[mic];[1:a]aformat=channel_layouts=mono[sys];[mic][sys]amerge=inputs=2[out]",
            "-map",
            "[out]",
            "-ar",
            str(sample_rate),
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            "-flush_packets",
            "1",
            str(output_path),
        ]
        return (cmd, 2)

    single_source = mic_source or monitor_source or "default"
    cmd = [
        ffmpeg_path,
        "-y",
        "-v",
        "error",
        "-f",
        "pulse",
        "-i",
        single_source,
        "-ar",
        str(sample_rate),
        "-ac",
        "1",
        "-c:a",
        "pcm_s16le",
        "-flush_packets",
        "1",
        str(output_path),
    ]
    return (cmd, 1)


def _rms_db(box: list[int]) -> float | None:
    """RMS in dBFS from [peak, sum_of_squares, sample_count]."""
    if box[2] == 0:
        return None
    if box[1] <= 0:
        return float("-inf")
    rms = math.sqrt(box[1] / box[2])
    if rms <= 0:
        return float("-inf")
    return 20.0 * math.log10(rms / 32768.0)


class LinuxPipeWireRecorder:
    """Captures microphone (Left) + system audio monitor (Right) via PipeWire/PulseAudio."""

    SILENCE_PEAK = 150
    WEAK_RMS_DB = -50.0
    LIVE_WINDOW_SECONDS = 1.0
    METER_POLL_SECONDS = 0.1

    def __init__(
        self,
        *,
        mic_source: str | None = None,
        monitor_source: str | None = None,
        sample_rate: int = 16000,
    ) -> None:
        self._explicit_mic = mic_source
        self._explicit_monitor = monitor_source
        self.loopback_hint: str | None = monitor_source
        self.selected_mic: str | None = None
        self.selected_loopback: str | None = None
        self.mic_fallback: str | None = None
        self.loopback_fallback: str | None = None
        self.sample_rate = sample_rate
        self._proc: subprocess.Popen[bytes] | None = None
        self._output_path: Path | None = None
        self._channels: int = 1
        self._channel_names: tuple[str, ...] = ("mic",)
        self._meter_lock = threading.Lock()
        self._meter_stop = threading.Event()
        self._meter_thread: threading.Thread | None = None
        self._meter_offset: int = _WAV_HEADER_BYTES
        self._totals: dict[str, list[int]] = {}
        self._recent: dict[str, deque[tuple[float, int, int, int]]] = {}

    @property
    def is_recording(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def channel_peaks(self) -> dict[str, int]:
        with self._meter_lock:
            return {name: box[0] for name, box in self._totals.items()}

    @property
    def channel_rms_db(self) -> dict[str, float]:
        with self._meter_lock:
            out: dict[str, float] = {}
            for name, box in self._totals.items():
                rms = _rms_db(box)
                if rms is not None:
                    out[name] = rms
            return out

    @property
    def live_levels(self) -> dict[str, tuple[int, float | None]]:
        if self._meter_stop.is_set():
            return {}
        cutoff = time.monotonic() - self.LIVE_WINDOW_SECONDS
        with self._meter_lock:
            out: dict[str, tuple[int, float | None]] = {}
            for name in self._channel_names:
                window = [entry for entry in self._recent.get(name, ()) if entry[0] >= cutoff]
                box = [
                    max((entry[1] for entry in window), default=0),
                    sum(entry[2] for entry in window),
                    sum(entry[3] for entry in window),
                ]
                out[name] = (box[0], _rms_db(box))
            return out

    def _ingest_pcm(self, raw: bytes, *, now: float | None = None) -> None:
        """Update cumulative and live channel meters from interleaved s16le PCM."""
        frame_bytes = self._channels * 2
        usable = len(raw) - (len(raw) % frame_bytes)
        if usable <= 0:
            return
        samples = array.array("h")
        samples.frombytes(raw[:usable])
        ts = time.monotonic() if now is None else now
        cutoff = ts - (self.LIVE_WINDOW_SECONDS * 2.0)

        with self._meter_lock:
            for ch_idx, name in enumerate(self._channel_names):
                ch_samples = samples[ch_idx :: self._channels]
                if not ch_samples:
                    continue
                peak = 0
                sum_sq = 0
                for s in ch_samples:
                    a = -s if s < 0 else s
                    if a > peak:
                        peak = a
                    sum_sq += s * s
                count = len(ch_samples)
                box = self._totals.setdefault(name, [0, 0, 0])
                if peak > box[0]:
                    box[0] = peak
                box[1] += sum_sq
                box[2] += count
                q = self._recent.setdefault(name, deque())
                q.append((ts, peak, sum_sq, count))
                while q and q[0][0] < cutoff:
                    q.popleft()

    def _read_wav_tail(self, path: Path) -> None:
        """Read newly written PCM frames past the 44-byte WAV header."""
        try:
            size = path.stat().st_size
        except OSError:
            return
        if size <= self._meter_offset:
            return
        frame_bytes = self._channels * 2
        available = size - self._meter_offset
        to_read = available - (available % frame_bytes)
        if to_read <= 0:
            return
        try:
            with open(path, "rb") as fh:
                fh.seek(self._meter_offset)
                raw = fh.read(to_read)
        except OSError:
            return
        self._meter_offset += len(raw)
        self._ingest_pcm(raw)

    def _meter_loop(self, path: Path) -> None:
        while not self._meter_stop.wait(self.METER_POLL_SECONDS):
            self._read_wav_tail(path)

    def start(self, output_path: Path | None = None) -> RecordingSession:
        if self.is_recording:
            raise RuntimeError("Kayıt zaten devam ediyor.")

        ffmpeg = find_tool("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("ffmpeg bulunamadı; Linux ses kaydı için ffmpeg kurulu olmalı.")

        target = output_path or default_recording_path(ext=".wav")
        target.parent.mkdir(parents=True, exist_ok=True)

        self.mic_fallback = None
        self.loopback_fallback = None
        auto_mic, auto_monitor = detect_linux_audio_sources()
        available = list_linux_audio_sources()

        mic = self._explicit_mic or auto_mic
        if self._explicit_mic and available and self._explicit_mic not in available:
            self.mic_fallback = (
                f"mic_device olarak {self._explicit_mic!r} verildi ama o mikrofon su an yok; "
                f"varsayilan mikrofona dusuldu: {auto_mic or '(yok)'}."
            )
            mic = auto_mic

        monitor = self._explicit_monitor or auto_monitor
        if self._explicit_monitor and available and self._explicit_monitor not in available:
            self.loopback_fallback = (
                f"monitor_device olarak {self._explicit_monitor!r} verildi ama o cikis su an yok; "
                f"varsayilan cikisa dusuldu: {auto_monitor or '(yok)'}."
            )
            monitor = auto_monitor

        self.selected_mic = mic
        self.selected_loopback = monitor

        cmd, channels = build_ffmpeg_command(
            target,
            mic_source=mic,
            monitor_source=monitor,
            ffmpeg_path=ffmpeg,
            sample_rate=self.sample_rate,
        )

        self._channels = channels
        if channels == 2:
            self._channel_names = ("mic", "system")
        elif monitor and not mic:
            self._channel_names = ("system",)
        else:
            self._channel_names = ("mic",)
        with self._meter_lock:
            self._totals = {name: [0, 0, 0] for name in self._channel_names}
            self._recent = {name: deque() for name in self._channel_names}
        self._meter_offset = _WAV_HEADER_BYTES
        self._meter_stop.clear()

        self._proc = _proc.popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        self._output_path = target
        self._meter_thread = threading.Thread(
            target=self._meter_loop,
            args=(target,),
            name="zabit-linux-meter",
            daemon=True,
        )
        self._meter_thread.start()
        return RecordingSession(
            output_path=target,
            backend="native-linux-pipewire",
            started_at=datetime.now(),
            channels=channels,
        )

    def stop(self) -> Path:
        if self._proc is None or self._output_path is None:
            raise RuntimeError("Aktif bir kayıt yok.")

        proc = self._proc
        output = self._output_path
        self._proc = None
        self._output_path = None

        self._meter_stop.set()
        if self._meter_thread is not None:
            self._meter_thread.join(timeout=2.0)
            self._meter_thread = None

        if proc.poll() is None:
            # Ask ffmpeg to finalize WAV header cleanly via 'q' on stdin
            try:
                if proc.stdin is not None:
                    proc.stdin.write(b"q\n")
                    proc.stdin.flush()
                    proc.stdin.close()
            except OSError:
                pass

            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=5)

        stderr_text = ""
        if proc.stderr is not None:
            try:
                stderr_text = proc.stderr.read().decode("utf-8", errors="replace").strip()
            finally:
                proc.stderr.close()

        if not output.exists() or output.stat().st_size == 0:
            raise RuntimeError(f"Kayıt dosyası oluşturulamadı: {stderr_text or output}")
        self._read_wav_tail(output)
        return output
