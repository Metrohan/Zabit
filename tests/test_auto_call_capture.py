"""Tests for unattended capture: Windows mic detection, release grace, auto start/stop, health."""

from datetime import datetime
from pathlib import Path

from zabit.call_detector import (
    CallDetector,
    _windows_entry_label,
    parse_windows_consent_entries,
)
from zabit.config import AppConfig, GeneralConfig, RecorderConfig, VaultConfig
from zabit.controller import PipelineController, PipelineState
from zabit.daemon import MeetingDaemon
from zabit.models import ActionItem, Segment, SummaryResult
from zabit.recorders.base import RecordingSession


# --- Windows consent store -------------------------------------------------

def test_windows_entry_label_unpacks_hash_separated_paths():
    label, hay = _windows_entry_label(
        "C:#Program Files#WindowsApps#MSTeams#ms-teams.exe"
    )
    assert label == "ms-teams.exe"
    assert "program files" in hay


def test_parse_windows_consent_entries_reads_zero_stop_as_in_use():
    """Only LastUsedTimeStop == 0 means "holding the microphone right now"."""
    entries = [
        ("MSTeams_8wekyb3d8bbwe", 0),
        ("C:#Program Files#Google#Chrome#Application#chrome.exe", 0),
        ("Zoom.exe", 133800000000000000),  # used earlier today, not now
    ]
    assert parse_windows_consent_entries(entries) == [
        "MSTeams_8wekyb3d8bbwe",
        "chrome.exe",
    ]


def test_parse_windows_consent_entries_ignores_our_own_capture():
    """Zabıt holds the microphone while recording; it must not detect itself."""
    entries = [
        ("C:#Zabit#.venv#Scripts#python.exe", 0),
        ("C:#Users#me#AppData#Local#...#ffmpeg.exe", 0),
    ]
    assert parse_windows_consent_entries(entries) == []


# --- release grace ---------------------------------------------------------

def test_release_grace_keeps_recording_through_a_short_dropout():
    det = CallDetector(sustained_seconds=5.0, release_seconds=90.0)
    assert det.update(["teams"], now=0.0).started_app is None
    assert det.update(["teams"], now=6.0).started_app == "teams"
    det.mark_recording_call("teams")

    # Device switch: the app lets the mic go for a few seconds and takes it back.
    assert det.update([], now=10.0).ended_app is None
    assert det.pending_release_app == "teams"
    assert det.update(["teams"], now=14.0).ended_app is None
    assert det.pending_release_app is None

    # Real end: released and stays released past the window.
    assert det.update([], now=100.0).ended_app is None
    assert det.update([], now=150.0).ended_app is None
    assert det.update([], now=191.0).ended_app == "teams"


def test_zero_grace_keeps_the_old_immediate_end_signal():
    det = CallDetector(sustained_seconds=2.0, release_seconds=0.0)
    det.update(["zoom"], now=0.0)
    det.update(["zoom"], now=3.0)
    det.mark_recording_call("zoom")
    assert det.update([], now=4.0).ended_app == "zoom"


# --- daemon: start without asking, stop when the mic stays released ---------

class _FakeRecorder:
    def __init__(self, wav_path: Path):
        self._wav_path = wav_path
        self.is_recording = False
        self.health_problem = None

    def start(self, output_path: Path | None = None) -> RecordingSession:
        self.is_recording = True
        return RecordingSession(
            output_path=self._wav_path,
            backend="fake",
            started_at=datetime.now(),
            channels=2,
        )

    def stop(self) -> Path:
        self.is_recording = False
        self._wav_path.write_bytes(b"RIFF0000WAVE")
        return self._wav_path


class _FakeNotifier:
    def __init__(self, approve: bool = True):
        self.approve = approve
        self.infos: list[tuple[str, str]] = []
        self.prompts: list[str] = []

    def info(self, title: str, body: str) -> None:
        self.infos.append((title, body))

    def prompt_start_recording(self, meeting_title: str, time_label: str) -> bool:
        self.prompts.append(f"{meeting_title}@{time_label}")
        return self.approve


def _controller(tmp_path: Path, notifier, cfg: AppConfig, recorder: _FakeRecorder):
    return PipelineController(
        cfg,
        notifier=notifier,
        recorder_factory=lambda _c: recorder,
        transcribe_fn=lambda _r, _p, _l, _s: [
            Segment(start=0.0, end=2.0, text="Genel sekreterlik notu.", speaker="Emre")
        ],
        summarize_fn=lambda _tr, _meta, _proj: SummaryResult(
            project="demo-proje",
            summary_markdown="## Yonetici Ozeti\n- Karar alindi.",
            my_tasks=[ActionItem(title="Zabiti kur", owner="Emre", deadline="2026-12-17")],
        ),
    )


def _cfg(tmp_path: Path, **recorder_kwargs) -> AppConfig:
    (tmp_path / "Projects" / "demo-proje").mkdir(parents=True)
    return AppConfig(
        general=GeneralConfig(self_name="Emre", language="tr", surface_when_ready="note"),
        vault=VaultConfig(path=tmp_path, auto_sync=False),
        recorder=RecorderConfig(**recorder_kwargs),
    )


def test_daemon_starts_recording_without_asking(tmp_path: Path):
    cfg = _cfg(tmp_path, auto_start_calls=True, call_detect_seconds=2)
    notifier = _FakeNotifier()
    controller = _controller(tmp_path, notifier, cfg, _FakeRecorder(tmp_path / "rec.wav"))
    daemon = MeetingDaemon(cfg, controller=controller, watcher=object())  # type: ignore[arg-type]

    # Sustained window not reached yet: nothing happens.
    assert daemon.call_watch_once(apps=["MSTeams_8wekyb3d8bbwe"]) == "degisiklik yok"
    assert controller.state == PipelineState.IDLE

    daemon._call_detector.sustained_seconds = 0.0
    assert daemon.call_watch_once(apps=["MSTeams_8wekyb3d8bbwe"]) == "baslatildi"
    assert controller.state == PipelineState.RECORDING
    assert notifier.prompts == []  # the whole point: it did not ask


def test_daemon_asks_first_when_auto_start_is_off(tmp_path: Path):
    cfg = _cfg(tmp_path, auto_start_calls=False, call_detect_seconds=2)
    notifier = _FakeNotifier(approve=True)
    controller = _controller(tmp_path, notifier, cfg, _FakeRecorder(tmp_path / "rec.wav"))
    daemon = MeetingDaemon(cfg, controller=controller, watcher=object())  # type: ignore[arg-type]
    daemon._call_detector.sustained_seconds = 0.0

    assert daemon.call_watch_once(apps=["Zoom.exe"]) == "baslatildi"
    assert notifier.prompts == ["Aktif Çağrı (Zoom.exe)@şimdi"]


def test_daemon_stops_and_writes_the_note_when_the_call_ends(tmp_path: Path, opened_documents):
    cfg = _cfg(
        tmp_path,
        auto_start_calls=True,
        auto_stop_calls=True,
        call_detect_seconds=2,
        call_release_seconds=10,
    )
    notifier = _FakeNotifier()
    controller = _controller(tmp_path, notifier, cfg, _FakeRecorder(tmp_path / "rec.wav"))
    daemon = MeetingDaemon(cfg, controller=controller, watcher=object())  # type: ignore[arg-type]
    daemon._call_detector.sustained_seconds = 0.0

    assert daemon.call_watch_once(apps=["MSTeams_8wekyb3d8bbwe"]) == "baslatildi"
    assert controller.state == PipelineState.RECORDING

    # Released, but still inside the grace window.
    assert daemon.call_watch_once(apps=[]) == "degisiklik yok"
    assert controller.state == PipelineState.RECORDING

    daemon._call_detector.release_seconds = 0.0
    assert daemon.call_watch_once(apps=[]) == "durduruldu"

    # "Stopped" is not "note written": the pipeline runs on its own thread.
    assert daemon.last_processing_thread is not None
    daemon.last_processing_thread.join(timeout=30)
    assert controller.state == PipelineState.IDLE
    assert controller.last_error is None
    assert controller.last_report is not None
    assert controller.last_report.note_path.exists()
    assert opened_documents == [controller.last_report.note_path]
    titles = [t for t, _ in notifier.infos]
    assert "Çağrı Bitti, Kayıt Durduruluyor" in titles
    assert "Toplantı Notu Hazır" in titles


def test_surface_when_ready_notification_opens_nothing(tmp_path: Path, opened_documents):
    cfg = _cfg(tmp_path)
    cfg.general.surface_when_ready = "notification"
    controller = _controller(tmp_path, _FakeNotifier(), cfg, _FakeRecorder(tmp_path / "r.wav"))
    assert controller.surface_note(tmp_path / "note.md") is False
    assert opened_documents == []


# --- health: a dead capture arm must be reported while recording ------------

def test_recording_health_is_reported_once(tmp_path: Path):
    cfg = _cfg(tmp_path)
    notifier = _FakeNotifier()
    recorder = _FakeRecorder(tmp_path / "rec.wav")
    controller = _controller(tmp_path, notifier, cfg, recorder)

    assert controller.check_recording_health() is None  # idle
    controller.start_recording(title="Toplanti")
    assert controller.check_recording_health() is None  # healthy

    recorder.health_problem = "Kayit kolu dustu (mic: cihaz kayboldu)"
    assert controller.check_recording_health() == "Kayit kolu dustu (mic: cihaz kayboldu)"
    assert ("Kayit Sorunu", "Kayit kolu dustu (mic: cihaz kayboldu)") in notifier.infos
    # Warned once; a toast every three seconds is noise, not information.
    assert controller.check_recording_health() is None


# --- a pinned mic that vanished must not fall back quietly ------------------

def test_describe_channel_levels_names_a_silent_mic_fallback():
    """The fallback device is the one the pin existed to avoid, so it is named."""
    from zabit.recorders.base import describe_channel_levels

    class _Rec:
        SILENCE_PEAK = 150
        channel_peaks = {"mic": 9000, "system": 12000}
        loopback_peaks = {"Speakers": 12000}
        mic_fallback = (
            "mic_device olarak 'Microphone Array' verildi ama eslesen giris aygiti yok; "
            "varsayilan mikrofona dusuldu: Headset (AirPods Pro)"
        )

    text = describe_channel_levels(_Rec())
    assert "[UYARI]" in text
    assert "Headset (AirPods Pro)" in text
    # No channel was silent, so the only warning is the fallback one.
    assert "Sessiz kalan kanal" not in text


def test_describe_channel_levels_names_a_missing_pinned_output():
    """A headset left in its case must not cost the meeting, and must not pass unsaid."""
    from zabit.recorders.base import describe_channel_levels

    class _Rec:
        SILENCE_PEAK = 150
        channel_peaks = {"mic": 9000, "system": 12000}
        loopback_peaks = {"Speakers": 12000}
        loopback_fallback = (
            "monitor_device olarak 'AirPods' verildi ama o cikis su an yok; "
            "varsayilan cikisa dusuldu: Speakers (Realtek)"
        )

    text = describe_channel_levels(_Rec())
    assert "[UYARI]" in text
    assert "Speakers (Realtek)" in text


def test_controller_reports_the_output_it_fell_back_to(tmp_path: Path):
    cfg = _cfg(tmp_path)
    rec = _FakeRecorder(tmp_path / "r.wav")
    controller = _controller(tmp_path, _FakeNotifier(), cfg, rec)
    assert controller.output_fallback is None
    controller.start_recording()
    try:
        assert controller.output_fallback is None, "a recorder that found its device says nothing"
        rec.loopback_hint = "AirPods"
        rec.loopback_fallback = "dusuldu"
        rec.selected_loopback = "Speakers (Realtek) [Loopback]"
        assert controller.output_fallback == {
            "wanted": "AirPods",
            "used": "Speakers (Realtek) [Loopback]",
        }
    finally:
        controller.cancel_recording()
    assert controller.output_fallback is None


def test_call_watch_leaves_a_heartbeat(tmp_path: Path):
    """The watch must be observable from outside: a dead thread looks identical."""
    cfg = _cfg(tmp_path, auto_start_calls=True)
    controller = _controller(tmp_path, _FakeNotifier(), cfg, _FakeRecorder(tmp_path / "r.wav"))
    daemon = MeetingDaemon(cfg, controller=controller, watcher=object())  # type: ignore[arg-type]

    assert daemon.call_checks == 0
    assert daemon.last_call_check == 0.0

    daemon.call_watch_once(apps=["chrome.exe"])
    assert daemon.call_checks == 1
    assert daemon.last_call_check > 0
    assert daemon.last_seen_apps == ["chrome.exe"]

    daemon.call_watch_once(apps=[])
    assert daemon.call_checks == 2
    assert daemon.last_seen_apps == []


def test_disabled_watch_leaves_no_heartbeat(tmp_path: Path):
    """auto_detect_calls = false must read as "off", not as "alive and quiet"."""
    cfg = _cfg(tmp_path, auto_detect_calls=False)
    controller = _controller(tmp_path, _FakeNotifier(), cfg, _FakeRecorder(tmp_path / "r.wav"))
    daemon = MeetingDaemon(cfg, controller=controller, watcher=object())  # type: ignore[arg-type]

    assert daemon.call_watch_once(apps=["Zoom.exe"]) == "kapali"
    assert daemon.call_checks == 0
