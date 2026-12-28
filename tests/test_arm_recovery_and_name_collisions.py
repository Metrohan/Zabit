"""A capture arm that came back must still end in a note, and one file's
transcript must never be used for another file with the same name."""

import sys
import time
import types
from pathlib import Path

import pytest

from zabit import datastore
from zabit.config import AppConfig, load_config
from zabit.recorders import describe_channel_levels
from zabit.recorders.windows_wasapi import WindowsWASAPIRecorder

MIC, SPEAKERS, LOOPBACK = 0, 1, 2


class _Stream:
    def __init__(self, chunks: int | None, width: int):
        self.left = chunks
        self.width = width

    def read(self, frames: int, exception_on_overflow: bool = False) -> bytes:
        time.sleep(0.02)
        if self.left is not None:
            if self.left <= 0:
                raise OSError("Stream closed")
            self.left -= 1
        return b"\x00\x10" * (frames * self.width // 2)

    def stop_stream(self) -> None: ...

    def close(self) -> None: ...


@pytest.fixture
def recorder(monkeypatch):
    """A recorder over fake audio. `dies` maps a device to the chunks its first
    stream delivers; `gone` lists the devices that never reopen."""

    def _make(dies: dict[int, int], gone: tuple[int, ...] = ()) -> WindowsWASAPIRecorder:
        devices = [
            {"name": "Mic", "index": MIC, "defaultSampleRate": 16000, "maxInputChannels": 1},
            {"name": "Spk", "index": SPEAKERS, "defaultSampleRate": 16000, "maxInputChannels": 0},
            {"name": "Spk [Loopback]", "index": LOOPBACK, "defaultSampleRate": 16000, "maxInputChannels": 1},
        ]
        opened: set[int] = set()

        class _PyAudio:
            def get_host_api_info_by_type(self, _type):
                return {"defaultInputDevice": MIC, "defaultOutputDevice": SPEAKERS}

            def get_device_info_by_index(self, i):
                return devices[i]

            def get_device_count(self):
                return len(devices)

            def get_loopback_device_info_generator(self):
                return iter([devices[LOOPBACK]])

            def open(self, **kw):
                i = kw["input_device_index"]
                width = 4 if kw["format"] == "float32" else 2
                if i not in opened:
                    opened.add(i)
                    return _Stream(dies.get(i), width)
                if i in gone:
                    raise OSError("no such device")
                return _Stream(None, width)

            def terminate(self): ...

        fake = types.ModuleType("pyaudiowpatch")
        fake.PyAudio, fake.paWASAPI = _PyAudio, 13
        fake.paFloat32, fake.paInt16 = "float32", "int16"
        monkeypatch.setitem(sys.modules, "pyaudiowpatch", fake)
        rec = WindowsWASAPIRecorder()
        # Longer than the writer's 0.15 s wait, so it does see both queues empty.
        rec.reader_retry_delay = 0.3
        rec.reader_retry_limit = 1
        return rec

    return _make


def _wait(condition, seconds: float = 5.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


def test_a_recovered_arm_does_not_fail_the_recording(recorder, tmp_path: Path):
    rec = recorder({MIC: 5})
    rec.start(tmp_path / "a.wav")
    assert _wait(lambda: "mic" in rec.recovered_readers)

    assert rec.stop() == tmp_path / "a.wav"
    # Not hidden either: the gap is named in the text that goes into the note.
    levels = describe_channel_levels(rec)
    assert "[UYARI]" in levels and "kurtarildi" in levels


def test_writing_goes_on_after_both_arms_came_back(recorder, tmp_path: Path):
    """What a sleeping machine does: both streams end at the same moment."""
    rec = recorder({MIC: 5, LOOPBACK: 5})
    rec.start(tmp_path / "a.wav")
    assert _wait(lambda: len(rec.recovered_readers) == 2)
    before = rec.frames_written
    assert _wait(lambda: rec.frames_written > before + 5), "nothing is written after the recovery"
    assert rec.stop().exists()


def test_what_was_recorded_survives_when_both_arms_are_gone(recorder, tmp_path: Path):
    rec = recorder({MIC: 5, LOOPBACK: 5}, gone=(MIC, LOOPBACK))
    rec.start(tmp_path / "a.wav")
    assert _wait(lambda: not rec.is_recording), "the writer waits for arms that gave up"
    assert rec.frames_written > 0
    assert rec.stop().exists()
    assert "Kayit kolu dustu" in describe_channel_levels(rec)


def test_a_recording_with_no_audio_at_all_still_fails(recorder, tmp_path: Path):
    rec = recorder({MIC: 0, LOOPBACK: 0}, gone=(MIC, LOOPBACK))
    rec.start(tmp_path / "a.wav")
    assert _wait(lambda: not rec.is_recording)
    with pytest.raises(RuntimeError, match="WASAPI"):
        rec.stop()


def test_files_with_the_same_name_do_not_share_a_transcript(tmp_path: Path):
    data = tmp_path / "data"
    first, second = tmp_path / "a" / "meeting.wav", tmp_path / "b" / "meeting.wav"
    datastore.write_transcript(first, "first", data)
    note = tmp_path / "note.md"
    note.write_text("first note", encoding="utf-8")
    meta = datastore.load_meeting(first, data)
    datastore.save_meeting(first, meta, data, note_path=note)

    assert not datastore.transcript_path(second, data).exists()
    assert datastore.replaceable_note(second, data) is None
    assert datastore.replaceable_note(first, data) == note


def test_same_name_with_another_extension_is_another_file(tmp_path: Path):
    data = tmp_path / "data"
    assert datastore.transcript_path(tmp_path / "x.wav", data) != datastore.transcript_path(
        tmp_path / "x.mp4", data
    )


def test_a_relative_path_finds_the_same_transcript(tmp_path: Path, monkeypatch):
    data = tmp_path / "data"
    written = datastore.write_transcript(tmp_path / "x.wav", "text", data)
    monkeypatch.chdir(tmp_path)
    assert datastore.transcript_path(Path("x.wav"), data) == written


def test_recording_without_asking_is_opt_in(tmp_path: Path):
    assert AppConfig().recorder.auto_start_calls is False
    path = tmp_path / "config.toml"
    path.write_text("[recorder]\nauto_detect_calls = true\n", encoding="utf-8")
    assert load_config(path).recorder.auto_start_calls is False
