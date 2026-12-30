"""Windows WASAPI dual-channel recorder (Mic Left + default output Right), plus a file per extra output."""

from __future__ import annotations

import array
import math
import queue
import struct
import threading
import time
import wave
from datetime import datetime
from collections import deque
from pathlib import Path
from typing import Any, Callable

from zabit._portaudio import portaudio
from zabit.recorders.base import RecordingSession, default_recording_path
from zabit.recorders.gaps import GapLog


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


def downmix_float32_to_mono_int16(raw_pcm: bytes, channels: int) -> array.array:
    """Convert interleaved 32-bit float PCM into mono int16, clamping on the way.

    The WASAPI shared mixer works in 32-bit float, and some endpoints hand that
    format straight to a loopback capture. Reading those bytes as int16 does not
    fail: it returns the float bit patterns as samples, which measure as loud,
    stationary broadband noise. That is how a real meeting looked like garbage
    once. Measured on the same AirPods loopback while speech was playing: read as
    float32 the window RMS moved between -67 and -13 dBFS (speech), read as int16
    it sat between -33 and -14 with no dynamics at all (noise).
    """
    count = len(raw_pcm) // 4
    if count == 0:
        return array.array("h")
    vals = struct.unpack(f"<{count}f", raw_pcm[: count * 4])
    if channels > 1:
        frames = count // channels
        out = array.array("h", [0] * frames)
        for i in range(frames):
            base = i * channels
            total = 0.0
            for ch in range(channels):
                total += vals[base + ch]
            s = int(total / channels * 32767.0)
            out[i] = 32767 if s > 32767 else (-32768 if s < -32768 else s)
        return out
    out = array.array("h", [0] * count)
    for i, v in enumerate(vals):
        s = int(v * 32767.0)
        out[i] = 32767 if s > 32767 else (-32768 if s < -32768 else s)
    return out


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


def _pick_device(
    pa: Any,
    hint: str,
    *,
    inputs_only: bool = False,
    loopback_only: bool = False,
    host_api: int | None = None,
) -> Any:
    """Return the first device whose name contains `hint`, else None.

    Windows lists every microphone once per sound API under the same name, and
    the WASAPI one comes last. Measured on 29 Dec: a microphone picked by name
    opened as its DirectSound twin, which delivered six seconds of pure zeros
    while the WASAPI one heard the room. `host_api` puts that API first.
    """
    needle = hint.casefold()
    if loopback_only:
        candidates = list(pa.get_loopback_device_info_generator())
    else:
        candidates = [pa.get_device_info_by_index(i) for i in range(pa.get_device_count())]
        if host_api is not None:
            candidates.sort(key=lambda d: d.get("hostApi") != host_api)
    for dev in candidates:
        if inputs_only and int(dev.get("maxInputChannels", 0)) < 1:
            continue
        if needle in str(dev["name"]).casefold():
            return dev
    return None


def _loopback_names(pa: Any) -> list[str]:
    """Names of every loopback device, for error messages."""
    return [str(d["name"]) for d in pa.get_loopback_device_info_generator()]


def side_file_for(target: Path, ordinal: int) -> Path:
    """Path of the extra WAV that carries output device number `ordinal`."""
    return target.with_name(f"{target.stem}.cikis{ordinal}{target.suffix or '.wav'}")


def _resolve_loopbacks(pa: Any, default_speakers: Any, hint: str | None) -> list[Any]:
    """Devices to capture system audio from.

    Without a hint this captures EVERY loopback device, not only the default
    output's. The reason was measured twice: loopback follows the Windows default
    output device, so a meeting heard on a headset while the default is still the
    built-in speakers records a silent channel and nothing raises. Capturing every
    output and summing them removes the guess about which device the user listens
    on. The default output's loopback is placed first so it stays the one named
    where a single device is shown.

    The extra devices are NOT mixed into the main channel. Summing them was tried
    and measured first: an output endpoint with nothing playing through it returns
    stale buffer contents, not silence. The idle AirPods loopback peaked at -0.7
    dBFS of broadband noise (zero crossing rate 0.13) while the speaker loopback
    carried the clean 440 Hz test tone (0.051). Summed, that noise would bury the
    meeting. Each extra output therefore gets its own file and the main stereo
    file keeps the default output, so a wrong guess costs a file to discard
    instead of the recording.

    A hint pins exactly one device, and a hint matching nothing raises instead of
    falling back, so a typo cannot silently record the wrong device for a whole
    meeting.
    """
    every = list(pa.get_loopback_device_info_generator())

    if hint:
        dev = _pick_device(pa, hint, loopback_only=True)
        if dev is None:
            raise RuntimeError(
                f"monitor_device olarak {hint!r} verildi ama eslesen aygit yok. "
                f"Mevcut loopback aygitlari: {', '.join(_loopback_names(pa)) or '(hic yok)'}"
            )
        # The hint names the MAIN channel, it does not throw the others away. Both
        # jobs are needed at once: put the device the user listens on into the
        # stereo file, and still keep every other output in case the audio comes
        # out somewhere else.
        rest = [d for d in every if str(d["name"]) != str(dev["name"])]
        return [dev, *rest]

    if not every:
        return [default_speakers]

    default_name = str(default_speakers["name"])
    ordered: list[Any] = []
    seen: set[str] = set()
    for dev in every:
        name = str(dev["name"])
        if default_name in name and name not in seen:
            ordered.append(dev)
            seen.add(name)
    for dev in every:
        name = str(dev["name"])
        if name not in seen:
            ordered.append(dev)
            seen.add(name)
    return ordered


class WindowsWASAPIRecorder:
    """Captures the Windows mic (Left) + default output loopback (Right), and every other output to its own file."""

    SILENCE_PEAK = 150
    # Above the silence threshold but below this RMS: audio arrives and carries
    # almost no speech. The two reference points measured on this machine are a
    # working microphone at -39,5 dBFS (75 segments from a five-minute call) and
    # a weak one at -60 dBFS (12 words a minute).
    WEAK_RMS_DB = -50.0
    """Peak |sample| below which a 16-bit channel counts as silent (about -47 dBFS)."""

    STALL_SECONDS = 10.0
    """Seconds without a single frame reaching the file before the recording counts as stalled."""

    LIVE_WINDOW_SECONDS = 1.0
    """How far back the live meter looks: long enough to be steady, short enough to follow speech."""

    def __init__(
        self,
        *,
        sample_rate: int = 16000,
        chunk_ms: int = 100,
        mic_hint: str | None = None,
        loopback_hint: str | None = None,
    ) -> None:
        self.sample_rate = sample_rate
        self.chunk_ms = chunk_ms
        self.mic_hint = mic_hint
        self.loopback_hint = loopback_hint
        self.selected_mic: str | None = None
        self.selected_loopback: str | None = None
        self.selected_loopbacks: list[str] = []
        self.skipped_loopbacks: dict[str, str] = {}
        self.loopback_formats: dict[str, str] = {}
        self.side_files: dict[str, Path] = {}
        self.mic_fallback: str | None = None
        self.loopback_fallback: str | None = None
        # Filled by stop() (and by tests) to freeze the final numbers. While
        # these are empty the properties below report the live boxes, so the
        # panel can answer "is my microphone coming through?" during a recording
        # rather than only after it.
        self._frozen_peaks: dict[str, int] = {}
        self._frozen_loopback_peaks: dict[str, int] = {}
        # [peak, sum of squares, sample count]: the peak alone cannot tell a
        # channel carrying speech from one carrying a single click. The live
        # recording measured on 28 Dec peaked at -17,8 dBFS and still gave 12
        # words a minute against the other channel's 119, because its RMS was
        # -60 dBFS. The running sum is what makes RMS available without keeping
        # any audio in memory.
        self._peak_mic = [0, 0, 0]
        self._sys_peaks: list[list[int]] = []
        self._sys_names: list[str] = []
        # The last chunks of each arm as (when, peak, sum of squares, samples).
        # The boxes above only ever accumulate, so an hour into a meeting they
        # barely move: they answer "was this channel any good", never "is
        # anything coming in right now".
        self._recent: dict[str, deque[tuple[float, int, int, int]]] = {}
        self._stop_event = threading.Event()
        self._writer_thread: threading.Thread | None = None
        self._mic_thread: threading.Thread | None = None
        self._sys_threads: list[threading.Thread] = []
        self._side_threads: list[threading.Thread] = []
        self._pa: Any = None
        self._output_path: Path | None = None
        self._error: Exception | None = None
        self.dead_readers: dict[str, str] = {}
        self.recovered_readers: dict[str, int] = {}
        # Arms that will not be retried any more. `dead_readers` also names an
        # arm that is down right now and about to come back.
        self._lost_readers: set[str] = set()
        # Reopening is bounded on purpose: an endpoint that is really gone
        # (unplugged dock, removed device) must not keep a thread spinning for
        # the rest of the meeting.
        self.reader_retry_limit = 5
        self.reader_retry_delay = 1.0
        self.frames_written = 0
        self._last_write = 0.0
        self.gaps = GapLog()
        self._last_poll: dict[str, float] = {}

    @property
    def is_recording(self) -> bool:
        return self._writer_thread is not None and self._writer_thread.is_alive()

    READER_LATE_SECONDS = 0.25
    AHEAD_CHUNKS = 2
    """The other side may wait this many chunks for the microphone, no more."""
    """A reader polls every 10 ms; this long between two polls means it was not run."""

    def _read_chunk(self, stream: Any, frames: int, label: str = "") -> bytes | None:
        """One full chunk from the stream, or None once stopping has begun.

        A loopback device delivers nothing while nothing plays, and a blocking
        read() then waits for as long as the silence lasts, deaf to the stop
        event. Measured on 28 Dec with three idle outputs: stop() took 30.7
        seconds, ten per reader, and then had to leak PortAudio because the
        readers were still inside it. So only what has already arrived is read,
        and the wait happens here, where stopping can end it.
        """
        available = getattr(stream, "get_read_available", None)
        if available is None:
            return stream.read(frames, exception_on_overflow=False)
        parts: list[bytes] = []
        missing = frames
        while missing > 0:
            now = time.monotonic()
            idle = now - self._last_poll.get(label, now)
            self._last_poll[label] = now
            if idle >= self.READER_LATE_SECONDS:
                self.gaps.late(label, idle)
            ready = min(missing, available())
            if ready > 0:
                parts.append(stream.read(ready, exception_on_overflow=False))
                missing -= ready
            elif self._stop_event.wait(0.01):
                return None
        return b"".join(parts)

    def _read_loop(
        self,
        stream: Any,
        frames: int,
        ch: int,
        rate: int,
        out_q: queue.Queue[array.array],
        peak_box: list[int],
        as_float: bool = False,
        name: str = "",
        reopen: Callable[[], Any] | None = None,
    ) -> None:
        """Pull frames from one capture arm until stop, reopening it if it dies.

        A dead arm used to be the end of that channel for the whole meeting: the
        name landed in `dead_readers`, the writer kept looping over an empty
        queue and the file simply stopped growing on that side. Naming it was
        the 16 Dec fix; reopening it is this one. A sleeping machine, a device
        switch or a renegotiating Bluetooth endpoint all end the stream the same
        way, and all three come back.
        """
        label = name or "bilinmeyen"
        son = self._recent.setdefault(label, deque(maxlen=64))
        denemeler = 0
        try:
            while not self._stop_event.is_set():
                try:
                    while not self._stop_event.is_set():
                        raw = self._read_chunk(stream, frames, label)
                        if raw is None:
                            return
                        mono = (
                            downmix_float32_to_mono_int16(raw, ch)
                            if as_float
                            else downmix_to_mono_int16(raw, ch)
                        )
                        resampled = resample_mono_int16(mono, rate, self.sample_rate)
                        if resampled:
                            peak = max(max(resampled), -min(resampled))
                            if peak > peak_box[0]:
                                peak_box[0] = peak
                            kareler = sum(x * x for x in resampled)
                            peak_box[1] += kareler
                            peak_box[2] += len(resampled)
                            son.append((time.monotonic(), peak, kareler, len(resampled)))
                        try:
                            out_q.put_nowait(resampled)
                        except queue.Full:
                            self.gaps.dropped(label, len(resampled) / self.sample_rate)
                    return
                except Exception as exc:  # pragma: no cover - hardware error path
                    # Not `_error`: that fails the whole recording in stop(),
                    # and the other arms, or this one reopened, still record.
                    self.dead_readers[label] = str(exc)
                    try:
                        stream.stop_stream()
                        with portaudio():
                            stream.close()
                    except Exception:
                        pass
                    if reopen is None or self._stop_event.is_set():
                        self._lost_readers.add(label)
                        return
                    # Retry inside this handler, not by falling back into the
                    # read loop: a closed stream raises again immediately and
                    # that second exception used to overwrite the reopen error,
                    # so why the arm never came back was unreadable.
                    taze = None
                    while denemeler < self.reader_retry_limit and not self._stop_event.is_set():
                        denemeler += 1
                        # Backing off matters: a device that just disappeared is
                        # not back a millisecond later, and a tight retry loop
                        # would burn a core for the rest of the meeting.
                        if self._stop_event.wait(min(self.reader_retry_delay * denemeler, 5.0)):
                            return
                        try:
                            taze = reopen()
                        except Exception as rexc:
                            self.dead_readers[label] = (
                                f"{exc} | yeniden acma {denemeler}: {rexc}"
                            )
                            taze = None
                            continue
                        break
                    if taze is None:
                        self._lost_readers.add(label)
                        return
                    stream = taze
                    self.recovered_readers[label] = denemeler
                    # The time it was down is reported as a lost arm already.
                    self._last_poll.pop(label, None)
                    self.dead_readers.pop(label, None)
        finally:
            try:
                stream.stop_stream()
                with portaudio():
                    stream.close()
            except Exception:
                pass

    def start(self, output_path: Path | None = None) -> RecordingSession:
        with portaudio():
            return self._start(output_path)

    def _start(self, output_path: Path | None) -> RecordingSession:
        if self.is_recording:
            raise RuntimeError("Kayit zaten devam ediyor.")

        try:
            import pyaudiowpatch as pyaudio
        except ImportError as exc:
            raise RuntimeError(
                'Windows ses kaydi icin pyaudiowpatch kurulu olmali: pip install -e ".[windows]"'
            ) from exc

        target = output_path or default_recording_path(ext=".wav")
        target.parent.mkdir(parents=True, exist_ok=True)

        pa = pyaudio.PyAudio()
        self._pa = pa
        wasapi_info = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        default_mic = pa.get_device_info_by_index(int(wasapi_info["defaultInputDevice"]))
        default_speakers = pa.get_device_info_by_index(int(wasapi_info["defaultOutputDevice"]))

        self.mic_fallback = None
        if self.mic_hint:
            picked = _pick_device(
                pa, self.mic_hint, inputs_only=True, host_api=wasapi_info.get("index")
            )
            if picked is None:
                # Falling back is the right call: a pinned mic that disappeared
                # (unplugged dock, renamed endpoint, a headset that took the
                # name) must not cost the whole meeting. Doing it quietly is
                # not: the fallback is exactly the device the pin was there to
                # avoid, and with a Bluetooth headset connected that is its
                # hands-free mic. The loopback hint raises here; this one says
                # so in the CLI, in the notification and inside the note.
                names = [
                    str(pa.get_device_info_by_index(i)["name"])
                    for i in range(pa.get_device_count())
                    if int(pa.get_device_info_by_index(i).get("maxInputChannels", 0)) >= 1
                ]
                self.mic_fallback = (
                    f"mic_device olarak {self.mic_hint!r} verildi ama eslesen giris aygiti yok; "
                    f"varsayilan mikrofona dusuldu: {str(default_mic['name'])}. "
                    f"Mevcut girisler: {', '.join(names) or '(hic yok)'}"
                )
            else:
                default_mic = picked

        # A pinned output that is not there right now is almost always a headset
        # left in its case, not a typo, and refusing to record costs the whole
        # meeting. Without a hint every output is captured, so falling back loses
        # nothing; the fallback is said out loud in the panel and in the note.
        self.loopback_fallback = None
        loopback_hint = self.loopback_hint
        if loopback_hint and _pick_device(pa, loopback_hint, loopback_only=True) is None:
            self.loopback_fallback = (
                f"monitor_device olarak {loopback_hint!r} verildi ama o cikis su an yok; "
                f"varsayilan cikisa dusuldu: {str(default_speakers['name'])}. "
                f"Mevcut cikislar: {', '.join(_loopback_names(pa)) or '(hic yok)'}"
            )
            loopback_hint = None
        loopback_devs = _resolve_loopbacks(pa, default_speakers, loopback_hint)

        self.selected_mic = str(default_mic["name"])

        mic_rate = int(default_mic["defaultSampleRate"])
        mic_ch = max(1, min(2, int(default_mic["maxInputChannels"])))
        mic_frames = max(256, int(mic_rate * self.chunk_ms / 1000))

        mic_q: queue.Queue[array.array] = queue.Queue(maxsize=64)
        self._stop_event.clear()
        self._error = None
        self._peak_mic[0] = 0
        self._peak_mic[1] = 0
        self._peak_mic[2] = 0
        self._sys_peaks = []
        self._sys_names = []
        self._recent = {}
        self._frozen_peaks = {}
        self._frozen_loopback_peaks = {}
        self.skipped_loopbacks = {}
        self.loopback_formats = {}
        self.side_files = {}
        self.dead_readers = {}
        self.recovered_readers = {}
        self._lost_readers = set()
        self.frames_written = 0
        self._last_write = time.monotonic()
        self.gaps = GapLog()
        self._last_poll = {}

        mic_stream = pa.open(
            format=pyaudio.paInt16,
            channels=mic_ch,
            rate=mic_rate,
            input=True,
            input_device_index=int(default_mic["index"]),
            frames_per_buffer=mic_frames,
        )

        sys_specs: list[tuple[Any, int, int, int, queue.Queue[array.array], list[int]]] = []
        sys_queues: list[queue.Queue[array.array]] = []
        sys_devices: list[int] = []
        for dev in loopback_devs:
            name = str(dev["name"])
            rate = int(dev["defaultSampleRate"])
            ch = max(1, min(2, int(dev["maxInputChannels"])))
            frames = max(256, int(rate * self.chunk_ms / 1000))
            # float32 first: that is the WASAPI shared mix format, and an endpoint
            # that hands it over reads as noise when asked for int16.
            stream = None
            as_float = False
            opened_error: Exception | None = None
            for fmt, is_float in ((pyaudio.paFloat32, True), (pyaudio.paInt16, False)):
                try:
                    stream = pa.open(
                        format=fmt,
                        channels=ch,
                        rate=rate,
                        input=True,
                        input_device_index=int(dev["index"]),
                        frames_per_buffer=frames,
                    )
                    as_float = is_float
                    break
                except Exception as exc:  # pragma: no cover - hardware error path
                    opened_error = exc
            if stream is None:
                # One unavailable output device must not cost the whole meeting.
                self.skipped_loopbacks[name] = str(opened_error)
                continue
            q: queue.Queue[array.array] = queue.Queue(maxsize=64)
            peak_box = [0, 0, 0]
            sys_specs.append((stream, frames, ch, rate, q, peak_box, as_float))
            sys_devices.append(int(dev["index"]))
            self.loopback_formats[name] = "float32" if as_float else "int16"
            sys_queues.append(q)
            self._sys_peaks.append(peak_box)
            self._sys_names.append(name)

        if not sys_specs:
            for closer in (mic_stream,):
                try:
                    closer.stop_stream()
                    closer.close()
                except Exception:
                    pass
            try:
                pa.terminate()
            except Exception:
                pass
            self._pa = None
            detail = "; ".join(f"{k}: {v}" for k, v in self.skipped_loopbacks.items()) or "(aygit yok)"
            raise RuntimeError(f"Hicbir sistem sesi (loopback) aygiti acilamadi. Denenenler: {detail}")

        self.selected_loopbacks = list(self._sys_names)
        # The main channel carries one device, so name one device. The extras are
        # reported as their own files; joining them here read as if the main
        # channel held all of them.
        self.selected_loopback = self._sys_names[0]

        def _writer() -> None:
            empty = array.array("h", [0] * int(self.sample_rate * self.chunk_ms / 1000))
            main_q = sys_queues[0]
            main_name = self._sys_names[0]
            began: float | None = None
            stopped: float | None = None
            idle_since: float | None = None
            try:
                with wave.open(str(target), "wb") as wf:
                    wf.setnchannels(2)
                    wf.setsampwidth(2)
                    wf.setframerate(self.sample_rate)
                    while True:
                        draining = self._stop_event.is_set()
                        if draining and stopped is None:
                            stopped = time.monotonic()
                        try:
                            # The microphone used to set the pace: one chunk of
                            # it, one of the other side. Measured on 30 Dec, this
                            # laptop's microphone hands over 96 to 99 percent of
                            # real time, so the other side piled up behind it,
                            # sat six seconds late in the file and then lost a
                            # tenth of a second every few seconds for the rest
                            # of a 50 minute meeting. When the other side is
                            # ahead, it is written now and the microphone gets
                            # silence for what it has not delivered.
                            if main_q.qsize() > self.AHEAD_CHUNKS:
                                left = mic_q.get_nowait()
                            else:
                                left = mic_q.get(timeout=0.15)
                        except queue.Empty:
                            left = None
                        try:
                            right = main_q.get_nowait()
                        except queue.Empty:
                            right = None
                        if left is None and right is None:
                            if draining and mic_q.empty() and main_q.empty():
                                break
                            if self._main_sources_dead():
                                # Neither side can ever deliver another frame, so
                                # looping on is writing nothing for as long as
                                # the meeting lasts. Leave; stop() keeps what was
                                # recorded and raises only if that is nothing.
                                break
                            if idle_since is None:
                                idle_since = time.monotonic() - 0.15  # the wait above
                            continue
                        now = time.monotonic()
                        at = wf.tell() / self.sample_rate
                        if began is None:
                            began = now
                        elif idle_since is not None:
                            self.gaps.halted(at, now - idle_since)
                        idle_since = None
                        length = len(left if left is not None else right) / self.sample_rate
                        self.gaps.chunk("mic", at, length, missing=left is None)
                        self.gaps.chunk(
                            main_name,
                            at,
                            length,
                            missing=right is None,
                            zeros=right is not None and not any(right),
                        )
                        wf.writeframes(
                            interleave_stereo_pcm(
                                left if left is not None else empty,
                                right if right is not None else empty,
                            )
                        )
                        self.frames_written += 1
                        self._last_write = time.monotonic()
                    if began is not None:
                        self.gaps.finish(
                            wf.tell() / self.sample_rate, (stopped or time.monotonic()) - began
                        )
            except Exception as exc:  # pragma: no cover
                self._error = exc

        def _side_writer(out_q: "queue.Queue[array.array]", path: Path) -> None:
            """Write one extra output device to its own mono WAV.

            This is the net under a guess that cannot be verified while recording:
            loopback follows the Windows default output, and the user may be
            listening somewhere else. The extra file is cheap (about 2 MB a minute)
            and lets the meeting be recovered from the right device afterwards.
            """
            try:
                with wave.open(str(path), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(self.sample_rate)
                    while True:
                        draining = self._stop_event.is_set()
                        try:
                            chunk = out_q.get(timeout=0.15)
                        except queue.Empty:
                            if draining and out_q.empty():
                                break
                            continue
                        wf.writeframes(chunk.tobytes())
            except Exception as exc:  # pragma: no cover
                self._error = exc

        def _make_reopen(dev_index: int, fmt: int, channels: int, rate_hz: int, frames_n: int):
            """Reopen one capture arm with the parameters it was opened with.

            Serialised with every other PortAudio call and refused once stopping has begun: the
            terminate race that corrupted the heap on 10 Dec was exactly a
            PortAudio call made while another thread was tearing the engine down.
            """

            def _reopen() -> Any:
                with portaudio():
                    if self._stop_event.is_set() or self._pa is None:
                        return None
                    return self._pa.open(
                        format=fmt,
                        channels=channels,
                        rate=rate_hz,
                        input=True,
                        input_device_index=dev_index,
                        frames_per_buffer=frames_n,
                    )

            return _reopen

        self._output_path = target
        self._mic_thread = threading.Thread(
            target=self._read_loop,
            args=(mic_stream, mic_frames, mic_ch, mic_rate, mic_q, self._peak_mic),
            kwargs={
                "name": "mic",
                "reopen": _make_reopen(
                    int(default_mic["index"]), pyaudio.paInt16, mic_ch, mic_rate, mic_frames
                ),
            },
            name="zabit-mic",
            daemon=True,
        )
        self._sys_threads = [
            threading.Thread(
                target=self._read_loop,
                args=spec,
                kwargs={
                    "name": self._sys_names[i],
                    "reopen": _make_reopen(
                        sys_devices[i],
                        pyaudio.paFloat32 if spec[6] else pyaudio.paInt16,
                        spec[2],
                        spec[3],
                        spec[1],
                    ),
                },
                name=f"zabit-sys-{i}",
                daemon=True,
            )
            for i, spec in enumerate(sys_specs)
        ]
        self._writer_thread = threading.Thread(target=_writer, name="zabit-writer", daemon=True)

        self._side_threads = []
        for i, spec in enumerate(sys_specs[1:], start=2):
            path = side_file_for(target, i)
            self.side_files[self._sys_names[i - 1]] = path
            self._side_threads.append(
                threading.Thread(
                    target=_side_writer,
                    args=(spec[4], path),
                    name=f"zabit-side-{i}",
                    daemon=True,
                )
            )

        self._mic_thread.start()
        for th in self._sys_threads:
            th.start()
        self._writer_thread.start()
        for th in self._side_threads:
            th.start()

        return RecordingSession(
            output_path=target,
            backend="native-windows-wasapi",
            started_at=datetime.now(),
            channels=2,
        )

    @staticmethod
    def _rms_db(box: list[int]) -> float | None:
        """RMS of one capture arm in dBFS; None when it was never measured.

        "Not measured" and "measured as silence" must stay apart: a frozen peak
        with no RMS behind it (a test, or a recorder that only counts peaks)
        would otherwise read as -inf and have its channel called too quiet.
        """
        if len(box) < 3 or box[2] <= 0:
            return None
        if box[1] <= 0:
            return float("-inf")
        rms = math.sqrt(box[1] / box[2])
        if rms <= 0:
            return float("-inf")
        return 20.0 * math.log10(rms / 32768.0)

    @property
    def channel_peaks(self) -> dict[str, int]:
        """Peak sample per channel: frozen after stop(), live while recording."""
        if self._frozen_peaks:
            return self._frozen_peaks
        return {
            "mic": self._peak_mic[0],
            "system": self._sys_peaks[0][0] if self._sys_peaks else 0,
        }

    @channel_peaks.setter
    def channel_peaks(self, value: dict[str, int]) -> None:
        self._frozen_peaks = value

    @property
    def channel_rms_db(self) -> dict[str, float]:
        """RMS per channel in dBFS. This is the number that says "too quiet".

        A channel appears here only if it was actually measured.
        """
        olculen: dict[str, float] = {}
        mic = self._rms_db(self._peak_mic)
        if mic is not None:
            olculen["mic"] = mic
        if self._sys_peaks:
            system = self._rms_db(self._sys_peaks[0])
            if system is not None:
                olculen["system"] = system
        return olculen

    @property
    def live_levels(self) -> dict[str, tuple[int, float | None]]:
        """Peak and RMS dBFS of the last moment, per channel, while recording.

        Selected by time and not by count: a loopback device delivers nothing at
        all while nothing plays, so "the last ten chunks" would leave the bar
        standing at the last thing anybody said.
        """
        if self._stop_event.is_set():
            return {}
        kollar = {"mic": "mic"}
        if self._sys_names:
            kollar["system"] = self._sys_names[0]
        esik = time.monotonic() - self.LIVE_WINDOW_SECONDS
        sonuc: dict[str, tuple[int, float | None]] = {}
        for kanal, ad in kollar.items():
            # list() first: the capture thread appends while this reads.
            pencere = [k for k in list(self._recent.get(ad, ())) if k[0] >= esik]
            kutu = [
                max((k[1] for k in pencere), default=0),
                sum(k[2] for k in pencere),
                sum(k[3] for k in pencere),
            ]
            sonuc[kanal] = (kutu[0], self._rms_db(kutu))
        return sonuc

    @property
    def loopback_peaks(self) -> dict[str, int]:
        if self._frozen_loopback_peaks:
            return self._frozen_loopback_peaks
        return {name: box[0] for name, box in zip(self._sys_names, self._sys_peaks)}

    @loopback_peaks.setter
    def loopback_peaks(self, value: dict[str, int]) -> None:
        self._frozen_loopback_peaks = value

    def _main_sources_dead(self) -> bool:
        """True when neither the mic nor the main loopback can deliver another frame.

        An arm still being reopened does not count. After a sleep both are down
        at once, and leaving then ended the file although both came back.
        """
        if "mic" not in self._lost_readers:
            return False
        main = self._sys_names[0] if self._sys_names else None
        return bool(main) and main in self._lost_readers

    @property
    def health_problem(self) -> str | None:
        """What is wrong with the running recording, in one sentence, or None.

        This exists to be polled while recording. The failure it reports is
        invisible from the outside: same process, same state, same notification
        history, only a file that stopped growing.
        """
        if self.dead_readers:
            detail = "; ".join(f"{k}: {v}" for k, v in self.dead_readers.items())
            return f"Kayit kolu dustu ({detail})"
        if self.recovered_readers:
            # Recovered is not the same as healthy: the meeting has a gap where
            # the arm was down, and whoever reads the note should know which
            # channel lost time rather than wonder why a sentence is missing.
            detail = "; ".join(
                f"{k}: {v}. denemede geri geldi" for k, v in self.recovered_readers.items()
            )
            return f"Kayit kolu dusup kurtarildi ({detail})"
        if self.is_recording and self._last_write:
            idle = time.monotonic() - self._last_write
            if idle > self.STALL_SECONDS:
                return f"Kayit {int(idle)} saniyedir dosyaya hic yazmadi"
        return None

    def _discard_silent_side_files(self) -> list[Path]:
        """Delete the extra output files that caught nothing.

        Windows exposes one loopback device per output, so a machine with a
        headset, speakers and a monitor produces two extra WAVs on every single
        recording, each a 44-byte header and nothing else. They are never
        useful (a device that caught no audio has nothing to transcribe) and
        they accumulate a pair per meeting next to the real recordings.

        The peaks frozen just above say which device actually carried sound, so
        this reads the measurement rather than the file size: a device can be
        quiet without being empty, and a file can be large and silent.
        """
        atilan: list[Path] = []
        for ad, yol in list(self.side_files.items()):
            tepe = self._frozen_loopback_peaks.get(ad, 0)
            if tepe >= self.SILENCE_PEAK:
                continue
            # Retried, because the handle is not always free the instant the
            # writer thread is joined: measured 28 Dec, the same deletion
            # worked in two runs and silently failed in a third. Whatever still
            # escapes is swept by `discard_empty_side_files` on a later run, so
            # a locked file costs a few kilobytes and not a leak.
            for deneme in range(3):
                try:
                    if yol.exists():
                        yol.unlink()
                        atilan.append(yol)
                    self.side_files.pop(ad, None)
                    break
                except OSError:
                    if deneme == 2:
                        break
                    time.sleep(0.15)
        return atilan

    def stop(self) -> Path:
        if self._output_path is None:
            raise RuntimeError("Aktif bir kayit yok.")

        output = self._output_path
        self._stop_event.set()

        stuck: list[str] = []
        for t in (self._mic_thread, *self._sys_threads, self._writer_thread, *self._side_threads):
            if t is None:
                continue
            t.join(timeout=10.0)
            if t.is_alive():
                stuck.append(t.name)

        self._mic_thread = None
        self._sys_threads = []
        self._writer_thread = None
        self._side_threads = []
        self._output_path = None
        # "system" is the main channel only, which is the default output's
        # loopback. The extra devices live in their own files and must not make the
        # main channel look healthy when it is silent.
        self._frozen_peaks = {
            "mic": self._peak_mic[0],
            "system": self._sys_peaks[0][0] if self._sys_peaks else 0,
        }
        self._frozen_loopback_peaks = {
            name: box[0] for name, box in zip(self._sys_names, self._sys_peaks)
        }
        self._discard_silent_side_files()

        # PortAudio is torn down only after every reader has left stream.read().
        # Terminating while a reader is still inside native code corrupted the
        # process heap: STATUS_HEAP_CORRUPTION (0xC0000374), measured on Windows 11
        # in three runs of three. The old code called pa.terminate() from the
        # writer thread, which by design finishes before the readers. When a thread
        # is stuck the handle is leaked on purpose: a leak is cheaper than a
        # corrupted heap, and the process is about to exit anyway.
        if self._pa is not None and not stuck:
            try:
                with portaudio():
                    self._pa.terminate()
            except Exception:
                pass
            self._pa = None

        if self._error is not None:
            raise RuntimeError(f"WASAPI kayit hatasi: {self._error}") from self._error
        if self.frames_written == 0 and self.dead_readers:
            raise RuntimeError(f"WASAPI kayit hatasi: {self.health_problem}")
        if not output.exists() or output.stat().st_size == 0:
            raise RuntimeError(f"Kayit dosyasi olusturulamadi: {output}")
        return output
