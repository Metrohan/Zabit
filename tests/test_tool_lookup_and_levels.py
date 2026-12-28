"""Tests for external tool discovery and per-channel level reporting.

Both exist because of failures that produced no error at all: ffmpeg installed
but invisible to the running process (speaker separation silently dropped), and
a recorded channel that stayed silent for a whole meeting (the note came back
as a monologue).
"""

import os

import pytest

from zabit import _tools
from zabit.recorders.base import describe_channel_levels
from zabit.recorders.windows_wasapi import _resolve_loopbacks


class _Recorder:
    SILENCE_PEAK = 150

    def __init__(self, peaks):
        self.channel_peaks = peaks


class _FakePyAudio:
    """Minimal stand-in for pyaudiowpatch's PyAudio object."""

    def __init__(self, loopbacks):
        self._loopbacks = loopbacks

    def get_loopback_device_info_generator(self):
        return iter(self._loopbacks)


def test_find_tool_uses_path_when_available(monkeypatch):
    monkeypatch.setattr(_tools.shutil, "which", lambda name: f"/usr/bin/{name}")
    assert _tools.find_tool("ffmpeg") == "/usr/bin/ffmpeg"


def test_find_tool_gives_up_off_windows(monkeypatch):
    monkeypatch.setattr(_tools.shutil, "which", lambda name: None)
    monkeypatch.setattr(_tools.sys, "platform", "linux")
    assert _tools.find_tool("ffmpeg") is None


def test_find_tool_finds_winget_layout_whose_folder_is_not_named_after_the_tool(
    tmp_path, monkeypatch
):
    """ffprobe ships inside a package folder called Gyan.FFmpeg_...

    Filtering package folders by the executable's own name finds ffmpeg and
    misses ffprobe, which is the one the channel probe needs. Measured: the
    probe returned 1 channel and speaker separation was dropped.
    """
    packages = tmp_path / "Packages"
    bin_dir = packages / "Gyan.FFmpeg_Microsoft.Winget.Source" / "ffmpeg-9.1-full_build" / "bin"
    bin_dir.mkdir(parents=True)
    exe = bin_dir / "ffprobe.exe"
    exe.write_text("", encoding="utf-8")

    monkeypatch.setattr(_tools.shutil, "which", lambda name: None)
    monkeypatch.setattr(_tools.sys, "platform", "win32")
    monkeypatch.setattr(_tools, "_WINDOWS_EXTRA_DIRS", (str(packages),))
    monkeypatch.setenv("PATH", "/pre/existing")

    assert _tools.find_tool("ffprobe") == str(exe)
    assert str(bin_dir) in os.environ["PATH"], "found dir must reach child processes too"


def test_find_tool_returns_none_when_nothing_is_installed(tmp_path, monkeypatch):
    monkeypatch.setattr(_tools.shutil, "which", lambda name: None)
    monkeypatch.setattr(_tools.sys, "platform", "win32")
    monkeypatch.setattr(_tools, "_WINDOWS_EXTRA_DIRS", (str(tmp_path / "Packages"),))
    assert _tools.find_tool("ffprobe") is None


def test_describe_channel_levels_names_the_silent_channel():
    report = describe_channel_levels(_Recorder({"mic": 12400, "system": 3}))
    assert "[UYARI]" in report
    assert "sistem sesi" in report
    assert "monitor_device" in report, "the report must say how to fix it"


def test_describe_channel_levels_stays_quiet_when_both_channels_carry_audio():
    report = describe_channel_levels(_Recorder({"mic": 12400, "system": 8000}))
    assert "[UYARI]" not in report
    assert "mikrofon" in report


def test_describe_channel_levels_is_empty_for_recorders_that_do_not_measure():
    class _NoLevels:
        pass

    assert describe_channel_levels(_NoLevels()) == ""


def test_resolve_loopbacks_puts_the_default_output_first():
    speakers = {"name": "Speakers (Intel Smart Sound)", "isLoopbackDevice": False}
    pa = _FakePyAudio(
        [
            {"name": "Headphones (AirPods Pro) [Loopback]"},
            {"name": "Speakers (Intel Smart Sound) [Loopback]"},
        ]
    )
    assert _resolve_loopbacks(pa, speakers, None)[0]["name"] == "Speakers (Intel Smart Sound) [Loopback]"


def test_resolve_loopbacks_honours_a_hint_by_pinning_one_device():
    """The user may listen on a device that is not the Windows default output.

    Recording the default one then captures silence with nothing raised, which
    is the failure this hint exists for.
    """
    speakers = {"name": "Speakers (Intel Smart Sound)", "isLoopbackDevice": False}
    pa = _FakePyAudio(
        [
            {"name": "Headphones (AirPods Pro) [Loopback]"},
            {"name": "Speakers (Intel Smart Sound) [Loopback]"},
        ]
    )
    assert _resolve_loopbacks(pa, speakers, "AirPods")[0]["name"] == "Headphones (AirPods Pro) [Loopback]"


def test_resolve_loopbacks_raises_on_a_hint_that_matches_nothing():
    """A typo must not silently record the wrong device for a whole meeting."""
    speakers = {"name": "Speakers", "isLoopbackDevice": False}
    pa = _FakePyAudio([{"name": "Headphones (AirPods Pro) [Loopback]"}])
    with pytest.raises(RuntimeError) as exc:
        _resolve_loopbacks(pa, speakers, "Yok Boyle Aygit")
    assert "AirPods" in str(exc.value), "the error must list what is available"


def test_real_recorder_threshold_calls_the_measured_failure_silent():
    """The shipped threshold, not a stub's, must flag the channel that failed.

    Measured on a 3-minute meeting: the system channel peaked at 3 of 32767
    (about -81 dBFS) while the mic peaked at 12400 (about -8 dBFS). A threshold
    that does not separate those two numbers would let the same meeting through
    silently again.
    """
    from zabit.recorders.windows_wasapi import WindowsWASAPIRecorder

    recorder = WindowsWASAPIRecorder()
    recorder.channel_peaks = {"mic": 12400, "system": 3}
    report = describe_channel_levels(recorder)

    assert "[UYARI]" in report
    warning = report.split("[UYARI]", 1)[1]
    assert "sistem sesi" in warning
    assert "mikrofon" not in warning, "a channel that carried audio must not be flagged"


# --- a channel that is not silent but still carries no speech ---------------
#
# Measured on 28 December 2026, during a live meeting: the microphone channel
# peaked at -17,8 dBFS, comfortably above the silence threshold, while its RMS
# sat at -60 dBFS. One minute of that channel transcribed to 12 words; the same
# minute of the system channel gave 119. The peak alone called it healthy.


def _wasapi_with_levels(mic_peak, mic_rms_db, sys_peak, sys_rms_db):
    """Recorder whose live boxes hold the given peak and RMS, as a reader would."""
    import math

    from zabit.recorders.windows_wasapi import WindowsWASAPIRecorder

    def _box(peak, rms_db, samples=16000):
        if rms_db is None:
            return [peak, 0, 0]  # peak counted, RMS never measured
        amplitude = 32768 * (10 ** (rms_db / 20))
        return [peak, int(amplitude * amplitude * samples), samples]

    rec = WindowsWASAPIRecorder()
    rec._peak_mic[:] = _box(mic_peak, mic_rms_db)
    rec._sys_peaks = [_box(sys_peak, sys_rms_db)]
    rec._sys_names = ["Headphones (AirPods Pro) [Loopback]"]
    return rec


def test_weak_channel_is_flagged_even_though_it_is_not_silent():
    rec = _wasapi_with_levels(mic_peak=4221, mic_rms_db=-60.0, sys_peak=16000, sys_rms_db=-22.0)
    report = describe_channel_levels(rec)

    assert "ort -60 dBFS" in report, "the RMS must be reported, not only the peak"
    assert "Sessiz kalan kanal" not in report, "the channel did carry audio"
    warning = report.split("[UYARI]", 1)[1]
    assert "Cok zayif kanal" in warning
    assert "mikrofon" in warning
    assert "sistem sesi" not in warning, "a healthy channel must not be flagged"


def test_a_working_microphone_is_not_called_weak():
    """-39,5 dBFS RMS is the measured level of a mic that produced 75 segments."""
    rec = _wasapi_with_levels(mic_peak=32000, mic_rms_db=-39.5, sys_peak=16000, sys_rms_db=-22.0)
    assert "[UYARI]" not in describe_channel_levels(rec)


def test_an_unmeasured_rms_is_not_read_as_weak():
    """No RMS behind a peak means "not measured", not "too quiet"."""
    rec = _wasapi_with_levels(mic_peak=12400, mic_rms_db=None, sys_peak=9000, sys_rms_db=None)
    report = describe_channel_levels(rec)
    assert "Cok zayif" not in report
    assert "ort" not in report, "an unmeasured channel must not print an RMS"


def test_reader_accumulates_rms_as_it_reads():
    """The RMS has to come from the audio, not from a later pass over the file."""
    import array
    import queue
    import threading
    import time

    from zabit.recorders.windows_wasapi import WindowsWASAPIRecorder

    class _Tone:
        def __init__(self, amplitude: int):
            self.payload = array.array("h", [amplitude, -amplitude] * 80).tobytes()

        def read(self, frames, exception_on_overflow=False):
            time.sleep(0.001)
            return self.payload

        def stop_stream(self):
            pass

        def close(self):
            pass

    rec = WindowsWASAPIRecorder()
    rec._stop_event.clear()
    # The mic box itself, so channel_rms_db reads what the reader wrote.
    kutu = rec._peak_mic
    out_q: queue.Queue[array.array] = queue.Queue(maxsize=256)
    th = threading.Thread(
        target=rec._read_loop,
        args=(_Tone(3277), 160, 1, rec.sample_rate, out_q, kutu),
        kwargs={"name": "mic"},
        daemon=True,
    )
    th.start()
    time.sleep(0.3)
    rec._stop_event.set()
    th.join(timeout=5)

    assert kutu[2] > 0, "hic ornek sayilmadi"
    # A square wave at amplitude 3277 has RMS 3277, i.e. about -20 dBFS.
    assert -21.0 < rec.channel_rms_db["mic"] < -19.0


# --- a vault that bans the em dash (28 Dec, defect 23) ----------------------
#
# Measured in this vault: every note Zabit wrote tripped its commit hook (three
# em dashes in a real meeting's note, two in a verification note), so the user
# could not commit without editing by hand. Saying it in the prompt is the only
# place it can be fixed: replacing the character afterwards changes the meaning
# of the sentence, which is exactly what that hook warns about.


def _prompt(dil: str, *, avoid: bool) -> str:
    from zabit.summarizer import MeetingMetadata, build_summary_prompt

    return build_summary_prompt(
        "[00:00] Emre: Karar alindi.",
        MeetingMetadata(title="Deneme", date="2026-12-28"),
        self_name="Emre",
        language=dil,
        avoid_em_dash=avoid,
    )


def test_the_em_dash_rule_reaches_the_prompt_in_both_languages():
    for dil in ("tr", "en"):
        acik = _prompt(dil, avoid=True)
        assert "—" in acik, f"{dil}: kural, yasakladigi karakteri gostermeli"
        assert ("KULLANMA" in acik) or ("Do NOT use" in acik), f"{dil}: kural yazilmadi"


def test_the_rule_is_absent_unless_the_vault_asks_for_it():
    for dil in ("tr", "en"):
        kapali = _prompt(dil, avoid=False)
        assert "KULLANMA" not in kapali
        assert "Do NOT use the em dash" not in kapali


def test_the_setting_survives_a_config_round_trip(tmp_path):
    """Written to TOML and read back: a setting nobody can save is no setting."""
    import tomli_w

    from zabit.config import load_config, save_config

    yol = tmp_path / "config.toml"
    yol.write_text(
        tomli_w.dumps({"vault": {"path": str(tmp_path), "avoid_em_dash": True}}),
        encoding="utf-8",
    )
    cfg = load_config(yol)
    assert cfg.vault.avoid_em_dash is True

    # And back out again, through the panel's own save path.
    save_config(cfg, yol)
    assert load_config(yol).vault.avoid_em_dash is True

    yol.write_text(tomli_w.dumps({"vault": {"path": str(tmp_path)}}), encoding="utf-8")
    assert load_config(yol).vault.avoid_em_dash is False


# --- numbers for the live meter (28 Dec) -----------------------------------


def test_meters_and_text_report_read_the_same_measurements():
    """A bar that disagrees with the sentence beside it is worse than no bar."""
    from zabit.recorders.base import channel_meters

    rec = _wasapi_with_levels(mic_peak=4221, mic_rms_db=-60.0, sys_peak=16000, sys_rms_db=-22.0)
    olcumler = channel_meters(rec)
    rapor = describe_channel_levels(rec)

    assert olcumler["mic"]["weak"] is True
    assert olcumler["system"]["weak"] is False
    assert olcumler["mic"]["silent"] is False
    assert round(olcumler["mic"]["rms_db"]) == -60
    assert round(olcumler["system"]["peak_db"]) == -6
    # The verdict the bar colours by is the verdict the sentence states.
    assert "Cok zayif kanal: mikrofon" in rapor
    assert "sistem sesi" not in rapor.split("[UYARI]", 1)[1]


def test_a_silent_channel_is_reported_as_silent_not_weak():
    from zabit.recorders.base import channel_meters

    rec = _wasapi_with_levels(mic_peak=12400, mic_rms_db=-30.0, sys_peak=3, sys_rms_db=-81.0)
    olcumler = channel_meters(rec)
    assert olcumler["system"]["silent"] is True
    assert olcumler["system"]["weak"] is False, "sessiz kanal ayrica zayif sayilmamali"


def test_meters_say_silent_when_nothing_was_measured():
    """A fresh recorder reads as silent, and a recorder-less object as nothing."""
    from zabit.recorders.base import channel_meters
    from zabit.recorders.windows_wasapi import WindowsWASAPIRecorder

    bos = channel_meters(WindowsWASAPIRecorder())
    assert bos["mic"]["silent"] is True
    assert bos["mic"]["has_rms"] is False
    assert bos["mic"]["weak"] is False, "olculmemis kanal zayif sayilmamali"
    # An object that measures nothing at all gives no meter to draw.
    assert channel_meters(object()) == {}


def test_a_side_file_that_caught_nothing_is_discarded(tmp_path):
    """Two empty WAVs per meeting, on every machine with more than one output.

    Windows exposes a loopback device per output device, so a laptop with a
    headset, speakers and a monitor writes two 44-byte files on every single
    recording. Measured 28 Dec: both existed next to a real 175 MB recording.
    The one that carried sound must survive; this is decided by the measured
    peak, not by file size, because a device can be quiet without being empty.
    """
    from zabit.recorders.windows_wasapi import WindowsWASAPIRecorder

    rec = WindowsWASAPIRecorder.__new__(WindowsWASAPIRecorder)
    sessiz = tmp_path / "toplanti.cikis2.wav"
    dolu = tmp_path / "toplanti.cikis3.wav"
    for y in (sessiz, dolu):
        y.write_bytes(b"RIFF" + b"\0" * 40)

    rec.side_files = {"Monitor": sessiz, "Hoparlor": dolu}
    rec._frozen_loopback_peaks = {
        "Monitor": 0,
        "Hoparlor": WindowsWASAPIRecorder.SILENCE_PEAK + 500,
    }

    atilan = rec._discard_silent_side_files()

    assert atilan == [sessiz]
    assert not sessiz.exists(), "sessiz yan dosya silinmedi"
    assert dolu.exists(), "ses tasiyan yan dosya silindi"
    assert "Monitor" not in rec.side_files, "silinen dosya listede kaldi"
    assert rec.side_files["Hoparlor"] == dolu


def test_a_side_file_just_above_the_threshold_is_kept(tmp_path):
    """The boundary itself: at the threshold the device counted as audible."""
    from zabit.recorders.windows_wasapi import WindowsWASAPIRecorder

    rec = WindowsWASAPIRecorder.__new__(WindowsWASAPIRecorder)
    sinirda = tmp_path / "toplanti.cikis2.wav"
    sinirda.write_bytes(b"RIFF" + b"\0" * 40)
    rec.side_files = {"Sinirda": sinirda}
    rec._frozen_loopback_peaks = {"Sinirda": WindowsWASAPIRecorder.SILENCE_PEAK}

    assert rec._discard_silent_side_files() == []
    assert sinirda.exists()


def test_the_sweep_drops_empty_side_files_but_spares_real_recordings(tmp_path):
    """Second layer: what the recorder could not delete, a later run does.

    The dangerous mistake here is deleting a real recording, so this checks the
    rule from both sides: a `.cikisN.wav` that is only a header goes, and
    anything else stays, including a `.cikisN.wav` that actually holds audio
    and a main recording that happens to be tiny.
    """
    from zabit.retention import discard_empty_side_files

    bos = tmp_path / "2026-12-28_10-00-00-toplanti.cikis2.wav"
    bos.write_bytes(b"RIFF" + b"\0" * 40)
    dolu_yan = tmp_path / "2026-12-28_10-00-00-toplanti.cikis3.wav"
    dolu_yan.write_bytes(b"RIFF" + b"\0" * 4096)
    ana = tmp_path / "2026-12-28_10-00-00-toplanti.wav"
    ana.write_bytes(b"RIFF" + b"\0" * 40)  # kucuk ama ANA kayit
    transkript = tmp_path / "2026-12-28_10-00-00-toplanti.txt"
    transkript.write_text("x", encoding="utf-8")

    atilan = discard_empty_side_files(tmp_path)

    assert atilan == [bos]
    assert not bos.exists()
    assert dolu_yan.exists(), "ses tasiyan yan dosya silindi"
    assert ana.exists(), "ANA kayit silindi"
    assert transkript.exists()


def test_the_sweep_ignores_a_folder_that_is_not_there(tmp_path):
    from zabit.retention import discard_empty_side_files

    assert discard_empty_side_files(tmp_path / "olmayan") == []


def test_call_detection_against_the_names_this_machine_actually_holds(tmp_path):
    """Keyword matching, measured against real ConsentStore entries.

    These five names were read out of the registry on 28 Dec. Four of them are
    calls. The fifth, TeamSpeak, is not, and it matched "teams" purely because
    matching is by substring: Zabit would have started recording by itself the
    next time it was opened. Nothing caught that, because every test until now
    used names invented to match.
    """
    from zabit.call_detector import CALL_APP_KEYWORDS, IGNORED_APP_KEYWORDS

    def cagri_mi(ad: str) -> bool:
        kucuk = ad.lower()
        if any(ig in kucuk for ig in IGNORED_APP_KEYWORDS):
            return False
        return any(kw in kucuk for kw in CALL_APP_KEYWORDS)

    assert cagri_mi("C:#Users#user#AppData#Roaming#Zoom#bin#Zoom.exe")
    assert cagri_mi("MSTeams_8wekyb3d8bbwe"), "paketli Teams adi eslesmeli"
    assert cagri_mi("C:#Users#user#AppData#Local#Discord#app-1.0.9216#Discord.exe")
    assert cagri_mi("C:#Program Files#Google#Chrome#Application#chrome.exe")

    assert not cagri_mi(
        "C:#Users#user#AppData#Local#Programs#TeamSpeak#TeamSpeak.exe"
    ), "TeamSpeak cagri degil"
    assert not cagri_mi("C:#Program Files#TeamViewer#TeamViewer.exe")
    assert not cagri_mi("C:#Zabit#.venv#Scripts#pythonw.exe zabit"), "Zabit kendini saymamali"
