"""Every output device is captured, so no headset can hide the other party.

The failure these tests pin was measured twice on the same machine: WASAPI
loopback follows the Windows *default output* device, so a meeting listened to
on a headset while the default was still the built-in speakers recorded a
silent system channel, at the right file size and duration, with nothing
raised. Guessing is no longer fatal: every output device is recorded, the default
one into the main stereo file and each other one into its own file. They are
deliberately not summed, because an output with nothing playing through it
returns stale buffer noise rather than silence (measured: idle AirPods loopback
at -0.7 dBFS broadband, against a clean -18 dBFS tone on the active speakers).
"""

from __future__ import annotations

import pathlib

import pytest

from zabit.recorders.base import describe_channel_levels
from zabit.recorders.windows_wasapi import _resolve_loopbacks, side_file_for


class _FakePA:
    """Minimal stand-in for pyaudiowpatch.PyAudio device enumeration."""

    def __init__(self, loopbacks: list[dict]) -> None:
        self._loopbacks = loopbacks

    def get_loopback_device_info_generator(self):
        return iter(self._loopbacks)

    def get_device_count(self) -> int:
        return len(self._loopbacks)

    def get_device_info_by_index(self, index: int) -> dict:
        return self._loopbacks[index]


def _dev(index: int, name: str) -> dict:
    return {"index": index, "name": name, "maxInputChannels": 2, "defaultSampleRate": 48000}


HEADSET = _dev(16, "Headphones (AirPods Pro) [Loopback]")
SPEAKERS = _dev(17, "Speakers (Intel Smart Sound Technology for MIPI SoundWire Audio) [Loopback]")
DEFAULT_SPEAKERS = {"index": 7, "name": "Speakers (Intel Smart Sound Technology for MIPI SoundWire Audio)"}


def test_side_file_sits_next_to_the_recording_and_is_numbered():
    main = pathlib.Path("kayitlar") / "toplanti-2026-12-10.wav"
    assert side_file_for(main, 2) == pathlib.Path("kayitlar") / "toplanti-2026-12-10.cikis2.wav"
    assert side_file_for(main, 3).name == "toplanti-2026-12-10.cikis3.wav"


def test_side_file_keeps_an_extension_even_without_one_on_the_target():
    assert side_file_for(pathlib.Path("kayit"), 2).name == "kayit.cikis2.wav"


def test_every_loopback_device_is_captured_not_only_the_default():
    devices = _resolve_loopbacks(_FakePA([HEADSET, SPEAKERS]), DEFAULT_SPEAKERS, None)
    assert [d["index"] for d in devices] == [17, 16], "default output first, then the rest"


def test_no_device_is_listed_twice():
    devices = _resolve_loopbacks(_FakePA([SPEAKERS, SPEAKERS, HEADSET]), DEFAULT_SPEAKERS, None)
    assert [d["index"] for d in devices] == [17, 16]


def test_a_hint_names_the_main_channel_and_keeps_the_rest():
    """The hint chooses which output lands in the stereo file, not which ones exist.

    Both jobs are needed at once: record the device the user listens on as the
    main channel, and still keep every other output, because which one carries
    the meeting cannot be verified while it is being recorded.
    """
    devices = _resolve_loopbacks(_FakePA([HEADSET, SPEAKERS]), DEFAULT_SPEAKERS, "AirPods")
    assert [d["index"] for d in devices] == [16, 17]


def test_a_hint_that_matches_nothing_raises_and_lists_what_exists():
    with pytest.raises(RuntimeError) as err:
        _resolve_loopbacks(_FakePA([HEADSET, SPEAKERS]), DEFAULT_SPEAKERS, "Yoklukta")
    assert "AirPods" in str(err.value)


def test_falls_back_to_the_default_output_when_no_loopback_exists():
    devices = _resolve_loopbacks(_FakePA([]), DEFAULT_SPEAKERS, None)
    assert devices == [DEFAULT_SPEAKERS]


class _Recorder:
    SILENCE_PEAK = 150

    def __init__(self, peaks: dict, loopbacks: dict) -> None:
        self.channel_peaks = peaks
        self.loopback_peaks = loopbacks


def test_an_idle_output_is_listed_but_never_called_a_fault():
    report = describe_channel_levels(
        _Recorder(
            {"mic": 12400, "system": 8000},
            {"Speakers": 8000, "AirPods": 2},
        )
    )
    assert "Yakalanan cikislar" in report
    assert "AirPods" in report
    assert "UYARI" not in report, "an unused output is silent by definition"


def test_warning_still_fires_when_no_output_carried_audio():
    report = describe_channel_levels(
        _Recorder({"mic": 12400, "system": 3}, {"Speakers": 3, "AirPods": 1})
    )
    assert "UYARI" in report
    assert "sistem sesi" in report
