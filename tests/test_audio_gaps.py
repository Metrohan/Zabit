"""A second missing from a recording must leave a line saying where it went."""

import queue
import sys
import time
import types
from datetime import datetime
from pathlib import Path

import pytest

from zabit.config import AppConfig, GeneralConfig
from zabit.controller import PipelineController
from zabit.recorders.base import RecordingSession
from zabit.recorders.gaps import GapLog
from zabit.recorders.windows_wasapi import WindowsWASAPIRecorder

SPK = "Spk [Loopback]"


def _feed(log: GapLog, pattern: str, arm: str = "sys", start: int = 0) -> None:
    """`x` sound, `.` nothing delivered, `0` delivered zeros; 0.1 s each."""
    for i, c in enumerate(pattern, start=start):
        log.chunk(arm, i * 0.1, 0.1, missing=c == ".", zeros=c == "0")


def test_a_hole_is_named_with_its_place_length_and_cause():
    log = GapLog()
    _feed(log, "x" * 80 + "." * 4 + "0" * 10 + "x")
    assert log.take() == [
        "ses boslugu: sys, kayitta 00:00:08, 1.4 sn (aygit veri vermedi 0.4, bos ses verdi 1.0)"
    ]
    assert log.take() == [], "taken once"


@pytest.mark.parametrize(
    "pattern",
    ["x..x", "." * 10 + "x", "x" + "." * 10, "x" + "0" * 400 + "x"],
    ids=["a breath", "before the first sound", "after the last", "nothing playing"],
)
def test_what_is_not_a_hole_is_not_reported(pattern):
    log = GapLog()
    _feed(log, pattern)
    assert log.take() == []


def test_three_chunks_are_enough_and_arms_are_kept_apart():
    log = GapLog()
    _feed(log, "x...x", "a")
    _feed(log, "xxxxx", "b")
    assert len(log.take()) == 1


def test_one_recording_cannot_fill_the_log():
    log = GapLog()
    _feed(log, "x..." * 300)
    lines = log.take()
    assert len(lines) == GapLog.LIMIT + 1 and "yazilmayacak" in lines[-1]


def test_thrown_away_audio_is_added_up():
    rec = WindowsWASAPIRecorder()

    class _Stream:
        reads = 0

        def read(self, frames, exception_on_overflow=False):
            self.reads += 1
            if self.reads == 4:
                rec._stop_event.set()
            return b"\x00\x10" * frames

        def stop_stream(self): ...

        def close(self): ...

    full: queue.Queue = queue.Queue(maxsize=1)
    rec._read_loop(_Stream(), 1600, 1, 16000, full, [0, 0, 0], name="mic")
    assert rec.gaps.take() == ["ses atildi: mic, 0.3 sn, yazici yetisemedi"]


def test_a_reader_that_was_not_run_is_told_from_one_that_waits():
    class _Stream:
        def __init__(self, blocks: float, empty: int):
            self.blocks, self.empty = blocks, empty

        def get_read_available(self):
            self.empty -= 1
            return 0 if self.empty >= 0 else 1600

        def read(self, frames, exception_on_overflow=False):
            time.sleep(self.blocks)
            return b"\x00\x10" * frames

    rec = WindowsWASAPIRecorder()
    waits = _Stream(0, empty=40)  # 0.4 s without data, polled all along
    for _ in range(2):
        rec._read_chunk(waits, 1600, "sys")
    assert rec.gaps.take() == []

    held = _Stream(0.3, empty=0)
    for _ in range(2):
        rec._read_chunk(held, 1600, "sys")
    [line] = rec.gaps.take()
    assert line.startswith("okuyucu gec kaldi: sys")


class _Live:
    """A real-time stream following a script of (seconds, 'x' | '.' | '0')."""

    def __init__(self, width: int, script=(), speed: float = 1.0):
        self.width, self.script, self.speed = width, list(script), speed
        self.t0 = time.monotonic()
        self.taken = 0

    def _at(self, t: float) -> str:
        for seconds, kind in self.script:
            if t < seconds:
                return kind
            t -= seconds
        return "x"

    def get_read_available(self) -> int:
        now = time.monotonic() - self.t0
        if self._at(now) == ".":
            self.taken = int(now * 16000 * self.speed)
            return 0
        return max(0, int(now * 16000 * self.speed) - self.taken)

    def read(self, frames, exception_on_overflow=False) -> bytes:
        kind = self._at(self.taken / 16000)
        self.taken += frames
        if kind == "0":
            return bytes(frames * self.width)
        # 0x3E80_3E80 is 0.25 as float32 and an audible int16 pair.
        return b"\x80\x3e" * (frames * self.width // 2)

    def stop_stream(self): ...

    def close(self): ...


@pytest.fixture
def live(monkeypatch):
    def _make(mic=(), system=(), mic_speed: float = 1.0) -> WindowsWASAPIRecorder:
        devices = [
            {"name": "Mic", "index": 0, "defaultSampleRate": 16000, "maxInputChannels": 1},
            {"name": "Spk", "index": 1, "defaultSampleRate": 16000, "maxInputChannels": 0},
            {"name": SPK, "index": 2, "defaultSampleRate": 16000, "maxInputChannels": 1},
        ]

        class _PyAudio:
            def get_host_api_info_by_type(self, _t):
                return {"defaultInputDevice": 0, "defaultOutputDevice": 1}

            def get_device_info_by_index(self, i):
                return devices[i]

            def get_device_count(self):
                return len(devices)

            def get_loopback_device_info_generator(self):
                return iter([devices[2]])

            def open(self, **kw):
                width = 4 if kw["format"] == "float32" else 2
                if kw["input_device_index"] == 0:
                    return _Live(width, mic, mic_speed)
                return _Live(width, system)

            def terminate(self): ...

        fake = types.ModuleType("pyaudiowpatch")
        fake.PyAudio, fake.paWASAPI = _PyAudio, 13
        fake.paFloat32, fake.paInt16 = "float32", "int16"
        monkeypatch.setitem(sys.modules, "pyaudiowpatch", fake)
        return WindowsWASAPIRecorder()

    return _make


def _run(rec: WindowsWASAPIRecorder, path: Path, seconds: float) -> list[str]:
    rec.start(path)
    time.sleep(seconds)
    rec.stop()
    return [line for line in rec.gaps.take() if not line.startswith("okuyucu")]


@pytest.mark.parametrize("kind, cause", [(".", "veri vermedi"), ("0", "bos ses verdi")])
def test_the_recorder_tells_no_data_from_silence(live, tmp_path, kind, cause):
    lines = _run(live(system=[(0.6, "x"), (1.0, kind)]), tmp_path / "a.wav", 2.3)
    [line] = [x for x in lines if x.startswith(f"ses boslugu: {SPK}")]
    seconds = float(line.split(cause)[1].split(",")[0].strip(" )"))
    assert seconds >= 0.6, line


def test_a_healthy_recording_says_nothing(live, tmp_path):
    assert _run(live(), tmp_path / "a.wav", 1.5) == []


def test_time_missing_from_the_file_itself_is_reported(live, tmp_path):
    down = [(0.5, "x"), (1.8, ".")]
    lines = _run(live(mic=down, system=down), tmp_path / "a.wav", 2.9)
    assert any(x.startswith("dosya ilerlemedi") for x in lines), lines
    assert any(x.startswith("kayit suresi kisa") for x in lines), lines


def test_a_slow_microphone_does_not_hold_the_other_side_back(live, tmp_path):
    """Both sides fall silent then speak at the same moment; the file must agree.

    The microphone delivers three quarters of real time here: a chunk every
    133 ms, inside the 150 ms the writer waits, so it never times out. Paced by it, the file kept
    the other side a full second behind by the time anyone spoke, and in a real
    meeting went on to throw that side's audio away once its queue was full.
    """
    import wave
    from array import array

    path = tmp_path / "a.wav"
    # Scripts run in each stream's own delivered time: 3.0 s of this slow
    # microphone and 4.0 s of the other side are the same four seconds of clock.
    rec = live(mic=[(3.0, "0")], system=[(4.0, "0")], mic_speed=0.75)
    rec.start(path)
    time.sleep(5.0)
    rec.stop()
    with wave.open(str(path)) as w:
        pcm = array("h", w.readframes(w.getnframes()))
        seconds = w.getnframes() / w.getframerate()
    first = {side: next(i for i in range(side, len(pcm), 2) if pcm[i]) / 2 / 16000 for side in (0, 1)}
    assert abs(first[0] - first[1]) <= 0.6, first
    assert seconds >= 4.6, "the file fell behind the clock"
    assert not [x for x in rec.gaps.take() if x.startswith("ses atildi")]


class _Quiet:
    def info(self, title: str, body: str) -> None: ...

    def prompt_start_recording(self, meeting_title: str, time_label: str) -> bool:
        return True


def test_gaps_reach_the_days_log_during_and_after_the_recording(tmp_path):
    class _Rec:
        is_recording = True
        health_problem = "Kayit kolu dustu"
        gaps = GapLog()

        def start(self, output_path=None):
            self.path = output_path
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"R" * 4096)
            return RecordingSession(output_path, "fake", datetime.now(), 2)

        def stop(self):
            _feed(self.gaps, "x....x")
            return self.path

    cfg = AppConfig(general=GeneralConfig(data_dir=str(tmp_path / "data")))
    cfg.vault.path = tmp_path / "vault"
    c = PipelineController(
        cfg, notifier=_Quiet(), recorder_factory=lambda _c: _Rec(), transcribe_fn=lambda *_a: []
    )

    def read() -> str:
        return "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "data/logs").glob("*"))

    assert c.start_recording(title="T")
    assert c.check_recording_health()
    # The health warning is given once; the log goes on after it.
    _feed(_Rec.gaps, "x...x")
    c.check_recording_health()
    assert read().count("ses boslugu") == 1
    c.stop_and_process(background=False)
    assert read().count("ses boslugu") == 2
