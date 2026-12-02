"""Windows WASAPI dual-channel recorder (Microphone Left + System Loopback Right)."""

from __future__ import annotations

import array
import queue
import threading
import wave
from datetime import datetime
from pathlib import Path
from typing import Any

from zabit.recorders.base import RecordingSession, default_recording_path


def downmix_to_mono_int16(raw_pcm: bytes, channels: int) -> array.array:
    """Convert interleaved 16-bit PCM bytes with N channels into mono array('h')."""
    samples = array.array("h")
    samples.frombytes(raw_pcm)
    if channels <= 1:
        return samples
    frame_count = len(samples) // channels
    mono = array.array("h", [0] * frame_count)
    for i in range(frame_count):
        base = i * channels
        total = 0
        for ch in range(channels):
            total += samples[base + ch]
        mono[i] = int(total / channels)
    return mono


def resample_mono_int16(samples: array.array, src_rate: int, dst_rate: int) -> array.array:
    """Linearly resample mono 16-bit PCM from src_rate to dst_rate (stdlib-only, Py3.13+ safe)."""
    if src_rate == dst_rate or not samples:
        return samples
    ratio = src_rate / dst_rate
    out_len = max(1, int(len(samples) / ratio))
    out = array.array("h", [0] * out_len)
    max_idx = len(samples) - 1
    for i in range(out_len):
        pos = i * ratio
        idx = int(pos)
        frac = pos - idx
        s0 = samples[idx]
        s1 = samples[idx + 1] if idx < max_idx else s0
        val = int(s0 + (s1 - s0) * frac)
        out[i] = max(-32768, min(32767, val))
    return out


def interleave_stereo_pcm(left: array.array, right: array.array) -> bytes:
    """Interleave two mono int16 arrays into a stereo 16-bit PCM byte buffer (zero-pads shorter)."""
    n = max(len(left), len(right))
    stereo = array.array("h", [0] * (n * 2))
    for i in range(n):
        stereo[2 * i] = left[i] if i < len(left) else 0
        stereo[2 * i + 1] = right[i] if i < len(right) else 0
    return stereo.tobytes()


class WindowsWASAPIRecorder:
    """Captures Windows default mic (Left) and WASAPI loopback speaker (Right) via pyaudiowpatch."""

    def __init__(self, *, sample_rate: int = 16000, chunk_ms: int = 100) -> None:
        self.sample_rate = sample_rate
        self.chunk_ms = chunk_ms
        self._stop_event = threading.Event()
        self._writer_thread: threading.Thread | None = None
        self._mic_thread: threading.Thread | None = None
        self._sys_thread: threading.Thread | None = None
        self._output_path: Path | None = None
        self._error: Exception | None = None

    @property
    def is_recording(self) -> bool:
        return self._writer_thread is not None and self._writer_thread.is_alive()

    def start(self, output_path: Path | None = None) -> RecordingSession:
        if self.is_recording:
            raise RuntimeError("Kayıt zaten devam ediyor.")

        try:
            import pyaudiowpatch as pyaudio
        except ImportError as exc:
            raise RuntimeError(
                'Windows ses kaydı için pyaudiowpatch kurulu olmalı: pip install -e ".[windows]"'
            ) from exc

        target = output_path or default_recording_path(ext=".wav")
        target.parent.mkdir(parents=True, exist_ok=True)

        pa = pyaudio.PyAudio()
        wasapi_info = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        default_mic = pa.get_device_info_by_index(int(wasapi_info["defaultInputDevice"]))
        default_speakers = pa.get_device_info_by_index(int(wasapi_info["defaultOutputDevice"]))

        loopback_dev = default_speakers
        if not loopback_dev.get("isLoopbackDevice"):
            for dev in pa.get_loopback_device_info_generator():
                if default_speakers["name"] in dev["name"]:
                    loopback_dev = dev
                    break

        mic_rate = int(default_mic["defaultSampleRate"])
        mic_ch = max(1, min(2, int(default_mic["maxInputChannels"])))
        sys_rate = int(loopback_dev["defaultSampleRate"])
        sys_ch = max(1, min(2, int(loopback_dev["maxInputChannels"])))

        mic_frames = max(256, int(mic_rate * self.chunk_ms / 1000))
        sys_frames = max(256, int(sys_rate * self.chunk_ms / 1000))

        mic_q: queue.Queue[array.array] = queue.Queue(maxsize=64)
        sys_q: queue.Queue[array.array] = queue.Queue(maxsize=64)
        self._stop_event.clear()
        self._error = None

        mic_stream = pa.open(
            format=pyaudio.paInt16,
            channels=mic_ch,
            rate=mic_rate,
            input=True,
            input_device_index=int(default_mic["index"]),
            frames_per_buffer=mic_frames,
        )
        sys_stream = pa.open(
            format=pyaudio.paInt16,
            channels=sys_ch,
            rate=sys_rate,
            input=True,
            input_device_index=int(loopback_dev["index"]),
            frames_per_buffer=sys_frames,
        )

        def _reader(stream: Any, frames: int, ch: int, rate: int, out_q: queue.Queue[array.array]) -> None:
            try:
                while not self._stop_event.is_set():
                    raw = stream.read(frames, exception_on_overflow=False)
                    mono = downmix_to_mono_int16(raw, ch)
                    resampled = resample_mono_int16(mono, rate, self.sample_rate)
                    try:
                        out_q.put_nowait(resampled)
                    except queue.Full:
                        pass
            except Exception as exc:  # pragma: no cover - hardware error path
                self._error = exc
            finally:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass

        def _writer() -> None:
            empty = array.array("h", [0] * int(self.sample_rate * self.chunk_ms / 1000))
            try:
                with wave.open(str(target), "wb") as wf:
                    wf.setnchannels(2)
                    wf.setsampwidth(2)
                    wf.setframerate(self.sample_rate)
                    while not self._stop_event.is_set() or not mic_q.empty() or not sys_q.empty():
                        try:
                            left = mic_q.get(timeout=0.15)
                        except queue.Empty:
                            left = None
                        try:
                            right = sys_q.get_nowait()
                        except queue.Empty:
                            right = None
                        if left is None and right is None:
                            continue
                        wf.writeframes(
                            interleave_stereo_pcm(
                                left if left is not None else empty,
                                right if right is not None else empty,
                            )
                        )
            except Exception as exc:  # pragma: no cover
                self._error = exc
            finally:
                try:
                    pa.terminate()
                except Exception:
                    pass

        self._output_path = target
        self._mic_thread = threading.Thread(
            target=_reader,
            args=(mic_stream, mic_frames, mic_ch, mic_rate, mic_q),
            daemon=True,
        )
        self._sys_thread = threading.Thread(
            target=_reader,
            args=(sys_stream, sys_frames, sys_ch, sys_rate, sys_q),
            daemon=True,
        )
        self._writer_thread = threading.Thread(target=_writer, daemon=True)

        self._mic_thread.start()
        self._sys_thread.start()
        self._writer_thread.start()

        return RecordingSession(
            output_path=target,
            backend="native-windows-wasapi",
            started_at=datetime.now(),
            channels=2,
        )

    def stop(self) -> Path:
        if self._output_path is None:
            raise RuntimeError("Aktif bir kayıt yok.")

        output = self._output_path
        self._stop_event.set()
        for t in (self._mic_thread, self._sys_thread, self._writer_thread):
            if t is not None:
                t.join(timeout=5.0)
        self._mic_thread = None
        self._sys_thread = None
        self._writer_thread = None
        self._output_path = None

        if self._error is not None:
            raise RuntimeError(f"WASAPI kayıt hatası: {self._error}") from self._error
        if not output.exists() or output.stat().st_size == 0:
            raise RuntimeError(f"Kayıt dosyası oluşturulamadı: {output}")
        return output
