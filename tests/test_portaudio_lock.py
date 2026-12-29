"""PortAudio is entered by one thread at a time; two at once kill the process."""

import sys
import threading
import time
import types

import pytest

from zabit import _portaudio, audio_devices


class _Pa:
    inside = 0
    overlaps = 0

    def __init__(self):
        type(self).inside += 1
        type(self).overlaps += type(self).inside > 1
        time.sleep(0.01)

    def terminate(self):
        time.sleep(0.01)
        type(self).inside -= 1

    def get_host_api_info_by_type(self, _kind):
        return {"index": 0, "defaultInputDevice": 0, "defaultOutputDevice": -1}

    def get_device_count(self):
        return 1

    def get_device_info_by_index(self, _index):
        return {"index": 0, "hostApi": 0, "maxInputChannels": 1, "name": "Mic A", "defaultSampleRate": 16000}


@pytest.fixture
def windows(monkeypatch):
    _Pa.inside = _Pa.overlaps = 0
    fake = types.ModuleType("pyaudiowpatch")
    fake.PyAudio, fake.paWASAPI, fake.paInt16 = _Pa, 13, 8
    monkeypatch.setitem(sys.modules, "pyaudiowpatch", fake)
    monkeypatch.setattr(audio_devices.platform, "system", lambda: "Windows")


def test_two_pages_listing_devices_at_once_take_turns(windows):
    found = []
    threads = [
        threading.Thread(target=lambda: found.append(audio_devices.list_audio_devices())) for _ in range(6)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert len(found) == 6 and all(f["microphones"][0]["id"] == "Mic A" for f in found)
    assert _Pa.overlaps == 0 and _Pa.inside == 0


def test_a_recording_waits_for_the_listing_to_finish(windows, monkeypatch):
    from zabit.recorders.windows_wasapi import WindowsWASAPIRecorder

    started = threading.Event()
    monkeypatch.setattr(WindowsWASAPIRecorder, "_start", lambda _self, _path: started.set())
    recorder = WindowsWASAPIRecorder()
    with _portaudio.portaudio():
        thread = threading.Thread(target=recorder.start)
        thread.start()
        assert not started.wait(0.1)
    thread.join(5)
    assert started.is_set()


def test_a_driver_that_hangs_is_reported_instead_of_hanging_everyone():
    held, release = threading.Event(), threading.Event()

    def hang():
        with _portaudio.portaudio():
            held.set()
            release.wait(5)

    thread = threading.Thread(target=hang)
    thread.start()
    held.wait(5)
    try:
        with pytest.raises(RuntimeError, match="yanıt vermiyor"):
            with _portaudio.portaudio(timeout=0.05):
                pass
    finally:
        release.set()
        thread.join(5)
