"""A recording that nobody stops, a daemon that nobody notices, an arm that died.

Each test here pins a failure measured on 28 December 2026 while the pipeline was
driven from a terminal alias:

* the tray listener ran inline under the controller's lock, so starting a
  recording froze the panel as well (toggle timed out at 5,8 s, status stopped
  answering; the same daemon with --no-tray answered in 2,6 s);
* a hand-started recording had no upper bound and no owner for its stop, because
  the call watch only stops recordings it started itself;
* a daemon killed while recording left the WAV behind and the summary never ran,
  and nothing said so (a five-minute call recording sat unprocessed for twelve
  days);
* Windows let a second daemon bind the same port, so requests landed on
  whichever process the OS picked.
"""

from __future__ import annotations

import array
import os
import queue
import threading
import time
from datetime import datetime
from pathlib import Path

import pytest

from zabit.config import AppConfig, GeneralConfig, RecorderConfig, VaultConfig
from zabit.controller import PipelineController, PipelineState
from zabit.daemon import MeetingDaemon
from zabit.models import ActionItem, Segment, SummaryResult
from zabit.recorders.base import RecordingSession
from zabit.recorders.windows_wasapi import WindowsWASAPIRecorder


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
    def __init__(self) -> None:
        self.infos: list[tuple[str, str]] = []

    def info(self, title: str, body: str) -> None:
        self.infos.append((title, body))

    def prompt_start_recording(self, meeting_title: str, time_label: str) -> bool:
        return True


def _cfg(tmp_path: Path, **recorder_kwargs) -> AppConfig:
    (tmp_path / "Projects" / "demo-proje").mkdir(parents=True, exist_ok=True)
    return AppConfig(
        general=GeneralConfig(self_name="Emre", language="tr", surface_when_ready="none"),
        vault=VaultConfig(path=tmp_path, auto_sync=False),
        recorder=RecorderConfig(**recorder_kwargs),
    )


def _controller(notifier, cfg: AppConfig, recorder: _FakeRecorder) -> PipelineController:
    return PipelineController(
        cfg,
        notifier=notifier,
        recorder_factory=lambda _c: recorder,
        transcribe_fn=lambda _r, _p, _l, _s: [
            Segment(start=0.0, end=2.0, text="Karar yazildi.", speaker="Emre")
        ],
        summarize_fn=lambda _tr, _meta, _proj: SummaryResult(
            project="demo-proje",
            summary_markdown="## Yonetici Ozeti\n- Karar alindi.",
            my_tasks=[ActionItem(title="Bir is", owner="Emre", deadline="2026-12-29")],
        ),
    )


# --- the tray listener must not freeze the caller (defect 11) ---------------

def test_state_listener_runs_off_the_lock(tmp_path: Path):
    """A listener that blocks must not block `state`, which holds the same lock."""
    cfg = _cfg(tmp_path)
    controller = _controller(_FakeNotifier(), cfg, _FakeRecorder(tmp_path / "rec.wav"))

    icindeyiz = threading.Event()
    birak = threading.Event()
    gorulen: list[PipelineState] = []

    def _yavas_dinleyici(state: PipelineState) -> None:
        gorulen.append(state)
        icindeyiz.set()
        birak.wait(5.0)

    controller._on_state_change = _yavas_dinleyici
    assert controller.start_recording(title="Toplanti") is True

    # The listener is inside its blocking call...
    assert icindeyiz.wait(2.0), "dinleyici hic cagrilmadi"
    # ...and the panel can still read the state: this is the deadlock that was
    # measured with the tray on.
    basladi = time.monotonic()
    assert controller.state == PipelineState.RECORDING
    assert time.monotonic() - basladi < 1.0
    birak.set()
    assert gorulen == [PipelineState.RECORDING]


# --- "is my microphone coming through?" during the recording ----------------

def test_channel_levels_are_reported_while_recording(tmp_path: Path):
    """Levels have to be readable while they can still be acted on.

    The recorder kept running peaks all along, but they only left the process at
    stop(). Measured on 28 Dec during a live meeting: the panel said `recording`
    and nothing else, while the microphone channel was being written at -60 dBFS.
    """
    cfg = _cfg(tmp_path)
    recorder = _FakeRecorder(tmp_path / "rec.wav")
    controller = _controller(_FakeNotifier(), cfg, recorder)

    assert controller.last_channel_levels == "", "kayit yokken rapor olmamali"

    recorder.channel_peaks = {"mic": 12400, "system": 9000}
    recorder.channel_rms_db = {"mic": -32.0, "system": -24.0}
    controller.start_recording(title="Canli Olcum")

    rapor = controller.last_channel_levels
    assert "mikrofon tepe" in rapor
    assert "ort -32 dBFS" in rapor
    assert "ort -24 dBFS" in rapor


def test_live_levels_give_way_to_the_finished_recording(tmp_path: Path, opened_documents):
    """Once the recording ends, the frozen report is what the panel shows."""
    cfg = _cfg(tmp_path)
    recorder = _FakeRecorder(tmp_path / "rec.wav")
    recorder.channel_peaks = {"mic": 12400, "system": 9000}
    recorder.channel_rms_db = {"mic": -32.0, "system": -24.0}
    controller = _controller(_FakeNotifier(), cfg, recorder)

    controller.start_recording(title="Bitecek")
    assert "ort -32 dBFS" in controller.last_channel_levels
    th = controller.stop_and_process()
    if th is not None:
        th.join(timeout=20)
    assert controller.state == PipelineState.IDLE
    # Still reported, now from the stored line rather than the live recorder.
    assert "mikrofon" in controller.last_channel_levels


# --- a recording nobody stops (S2) -----------------------------------------

def test_daemon_stops_a_recording_that_ran_past_the_limit(tmp_path: Path):
    cfg = _cfg(tmp_path, auto_detect_calls=False, max_recording_minutes=120)
    notifier = _FakeNotifier()
    controller = _controller(notifier, cfg, _FakeRecorder(tmp_path / "rec.wav"))
    daemon = MeetingDaemon(cfg, controller=controller, watcher=object())  # type: ignore[arg-type]

    assert daemon.enforce_recording_limits() == "kayit yok"

    controller.start_recording(title="Uzun toplanti")
    assert daemon.enforce_recording_limits() == "suruyor"

    # Pretend the recording started two hours ago.
    controller._recording_started_at = time.monotonic() - 121 * 60
    assert daemon.enforce_recording_limits() == "durduruldu"
    if daemon.last_processing_thread is not None:
        daemon.last_processing_thread.join(timeout=20)
    assert controller.state == PipelineState.IDLE
    assert any("Kayıt Süresi Doldu" == t for t, _ in notifier.infos)


def test_recording_limit_can_be_disabled(tmp_path: Path):
    cfg = _cfg(tmp_path, auto_detect_calls=False, max_recording_minutes=0)
    controller = _controller(_FakeNotifier(), cfg, _FakeRecorder(tmp_path / "rec.wav"))
    daemon = MeetingDaemon(cfg, controller=controller, watcher=object())  # type: ignore[arg-type]

    controller.start_recording(title="Sinirsiz")
    controller._recording_started_at = time.monotonic() - 10 * 60 * 60
    assert daemon.enforce_recording_limits() == "kapali"
    assert controller.state == PipelineState.RECORDING


def test_reminder_fires_once_per_window(tmp_path: Path):
    cfg = _cfg(tmp_path, auto_detect_calls=False, max_recording_minutes=0, remind_every_minutes=45)
    notifier = _FakeNotifier()
    controller = _controller(notifier, cfg, _FakeRecorder(tmp_path / "rec.wav"))
    daemon = MeetingDaemon(cfg, controller=controller, watcher=object())  # type: ignore[arg-type]

    controller.start_recording(title="Uzun toplanti")
    controller._recording_started_at = time.monotonic() - 46 * 60
    assert daemon.enforce_recording_limits() == "hatirlatildi"
    # Same window, second tick three seconds later: no second toast.
    assert daemon.enforce_recording_limits() == "suruyor"
    assert len([t for t, _ in notifier.infos if t == "Kayıt Sürüyor"]) == 1


# --- a hand-started recording during a call (S8) ---------------------------

def test_hand_started_recording_is_adopted_by_the_call_watch(tmp_path: Path):
    """Started by hand, ended by the call: otherwise nobody ends it."""
    cfg = _cfg(
        tmp_path,
        auto_detect_calls=True,
        auto_start_calls=True,
        auto_stop_calls=True,
        call_release_seconds=10,
    )
    controller = _controller(_FakeNotifier(), cfg, _FakeRecorder(tmp_path / "rec.wav"))
    daemon = MeetingDaemon(cfg, controller=controller, watcher=object())  # type: ignore[arg-type]

    controller.start_recording(title="Manuel Toplanti")
    assert daemon._call_detector.tracked_call_app is None

    daemon.call_watch_once(apps=["MSTeams_8wekyb3d8bbwe"])
    assert daemon._call_detector.tracked_call_app == "MSTeams_8wekyb3d8bbwe"

    daemon._call_detector.release_seconds = 0.0
    assert daemon.call_watch_once(apps=[]) == "durduruldu"
    if daemon.last_processing_thread is not None:
        daemon.last_processing_thread.join(timeout=20)
    assert controller.state == PipelineState.IDLE


def _gecmise_al(yol: Path, saniye: float) -> None:
    """Age a file so the orphan scan stops reading it as "still recording"."""
    damga = time.time() - saniye
    os.utime(yol, (damga, damga))


# --- a daemon that died while recording (S4) -------------------------------

def test_scan_finds_recordings_that_were_never_summarised(tmp_path: Path):
    kayitlar = tmp_path / "recordings"
    kayitlar.mkdir()
    oksuz = kayitlar / "2026-12-16_13-24-44-call-chrome-exe.wav"
    oksuz.write_bytes(b"\0" * 4096)
    # Nobody has written to it for an hour: a recording in progress is excluded.
    _gecmise_al(oksuz, 3600)
    islenmis = kayitlar / "2026-12-28_10-00-00-toplanti.wav"
    islenmis.write_bytes(b"\0" * 4096)
    (kayitlar / "2026-12-28_10-00-00-toplanti.wav.transcript.txt").write_text("[00:00] ...")
    # A side file of an unused output: a valid but empty WAV header, not a meeting.
    (kayitlar / "2026-12-28_10-00-00-toplanti.cikis2.wav").write_bytes(b"\0" * 44)

    cfg = _cfg(tmp_path, auto_detect_calls=False)
    notifier = _FakeNotifier()
    controller = _controller(notifier, cfg, _FakeRecorder(tmp_path / "rec.wav"))
    daemon = MeetingDaemon(cfg, controller=controller, watcher=object())  # type: ignore[arg-type]

    assert daemon.scan_unprocessed_recordings(kayitlar) == [oksuz]
    assert daemon.report_unprocessed_recordings(kayitlar) == 1
    assert any(t == "İşlenmemiş Kayıt Var" for t, _ in notifier.infos)


def test_scan_says_nothing_when_everything_was_processed(tmp_path: Path):
    kayitlar = tmp_path / "recordings"
    kayitlar.mkdir()
    (kayitlar / "a.wav").write_bytes(b"\0" * 4096)
    (kayitlar / "a.wav.transcript.txt").write_text("[00:00] ...")

    cfg = _cfg(tmp_path, auto_detect_calls=False)
    notifier = _FakeNotifier()
    controller = _controller(notifier, cfg, _FakeRecorder(tmp_path / "rec.wav"))
    daemon = MeetingDaemon(cfg, controller=controller, watcher=object())  # type: ignore[arg-type]

    assert daemon.report_unprocessed_recordings(kayitlar) == 0
    assert notifier.infos == []


# --- a capture arm that died mid-meeting (defect 10, S5) -------------------

class _DyingStream:
    """Reads `chunks` chunks, then fails the way a vanished endpoint does.

    `chunks=None` never fails: that stands in for the healthy stream a reopen
    hands back. An early version of this test gave the replacement a large but
    finite count, it ran out inside 0,2 s of a loop with no device pacing it,
    and the arm was recovered four times instead of one.
    """

    def __init__(self, chunks: int | None, payload: bytes):
        self.kalan = chunks
        self.payload = payload
        self.closed = False

    def read(self, frames: int, exception_on_overflow: bool = False) -> bytes:
        if self.kalan is None:
            return self.payload
        if self.kalan <= 0:
            raise OSError("[Errno -9988] Stream closed")
        self.kalan -= 1
        return self.payload

    def stop_stream(self) -> None:
        self.closed = True

    def close(self) -> None:
        self.closed = True


def test_reader_reopens_an_arm_that_died(tmp_path: Path):
    rec = WindowsWASAPIRecorder()
    rec.reader_retry_delay = 0.01
    rec._stop_event.clear()
    payload = array.array("h", [1000] * 160).tobytes()

    olen = _DyingStream(2, payload)
    taze = _DyingStream(None, payload)
    acildi: list[int] = []

    def _reopen():
        acildi.append(1)
        return taze

    out_q: queue.Queue[array.array] = queue.Queue(maxsize=64)
    # [peak, sum of squares, sample count]: the reader keeps RMS as it goes.
    peak = [0, 0, 0]
    th = threading.Thread(
        target=rec._read_loop,
        args=(olen, 160, 1, rec.sample_rate, out_q, peak),
        kwargs={"name": "mic", "reopen": _reopen},
        daemon=True,
    )
    th.start()
    try:
        # Wait for the reopen to happen and frames to keep arriving after it.
        son = time.monotonic() + 5.0
        while time.monotonic() < son and not acildi:
            time.sleep(0.02)
        assert acildi, "olen kol hic yeniden acilmadi"
        assert olen.closed is True
        onceki = out_q.qsize()
        time.sleep(0.2)
        assert out_q.qsize() >= onceki, "yeniden acildiktan sonra veri akmiyor"
    finally:
        rec._stop_event.set()
        th.join(timeout=5)

    assert rec.recovered_readers.get("mic") == 1
    assert "mic" not in rec.dead_readers
    # Recovered is reported, not hidden: the meeting has a gap.
    assert "kurtarildi" in (rec.health_problem or "")


def test_reader_gives_up_after_the_retry_limit(tmp_path: Path):
    rec = WindowsWASAPIRecorder()
    rec.reader_retry_delay = 0.01
    rec.reader_retry_limit = 2
    rec._stop_event.clear()
    denemeler: list[int] = []

    def _reopen():
        denemeler.append(1)
        raise OSError("aygit yok")

    out_q: queue.Queue[array.array] = queue.Queue(maxsize=8)
    th = threading.Thread(
        target=rec._read_loop,
        args=(_DyingStream(0, b""), 160, 1, rec.sample_rate, out_q, [0, 0, 0]),
        kwargs={"name": "sistem", "reopen": _reopen},
        daemon=True,
    )
    th.start()
    th.join(timeout=5)
    assert not th.is_alive()
    assert len(denemeler) == 2
    assert "sistem" in rec.dead_readers
    assert "yeniden acma 2" in rec.dead_readers["sistem"]


# --- two daemons on one port (defect 12) -----------------------------------

@pytest.mark.skipif(os.name != "nt", reason="Port paylasimi Windows'a ozgu")
def test_second_web_ui_cannot_take_the_same_port(tmp_path: Path):
    from zabit.web_ui import WebUIServer

    cfg = _cfg(tmp_path, auto_detect_calls=False)
    controller = _controller(_FakeNotifier(), cfg, _FakeRecorder(tmp_path / "rec.wav"))
    birinci = WebUIServer(controller, config_path=tmp_path / "config.toml", port=8791)
    birinci.start()
    try:
        ikinci = WebUIServer(controller, config_path=tmp_path / "config.toml", port=8791)
        with pytest.raises(RuntimeError) as hata:
            ikinci.start()
        assert "dinleniyor" in str(hata.value)
    finally:
        birinci.stop()


def test_runtime_file_names_the_process_that_owns_the_port(tmp_path: Path):
    from zabit.web_ui import WebUIServer
    import json

    cfg = _cfg(tmp_path, auto_detect_calls=False)
    controller = _controller(_FakeNotifier(), cfg, _FakeRecorder(tmp_path / "rec.wav"))
    srv = WebUIServer(controller, config_path=tmp_path / "config.toml", port=8792)
    srv.start()
    try:
        data = json.loads((tmp_path / "runtime.json").read_text(encoding="utf-8"))
        assert data["pid"] == os.getpid()
        assert data["url"].endswith("8792")
    finally:
        srv.stop()


# --- a recording in progress is not an orphan (28 Dec) ---------------------

def test_the_file_being_recorded_is_not_an_orphan(tmp_path: Path):
    """`zb durum` called the live meeting an unprocessed recording.

    Freshness cannot do this job: NTFS writes the modified timestamp lazily and
    the live file's stamp was eleven minutes behind while it grew every second.
    """
    cfg = _cfg(tmp_path, auto_detect_calls=False)
    controller = _controller(_FakeNotifier(), cfg, _FakeRecorder(tmp_path / "rec.wav"))
    daemon = MeetingDaemon(cfg, controller=controller, watcher=object())  # type: ignore[arg-type]

    controller.start_recording(title="Canli Toplanti")
    aktif = controller.active_recording_path
    assert aktif is not None, "kaydedilen dosyanin yolu disari verilmiyor"

    aktif.parent.mkdir(parents=True, exist_ok=True)
    aktif.write_bytes(b"\x00" * 200_000)
    oksuz = aktif.parent / "2026-12-16_09-02-11-call-chrome-exe.wav"
    oksuz.write_bytes(b"\x00" * 200_000)

    bulunan = daemon.scan_unprocessed_recordings(aktif.parent)
    assert bulunan == [oksuz], f"beklenen tek oksuz, bulunan: {[p.name for p in bulunan]}"


def test_an_abandoned_recording_is_an_orphan_once_the_pipeline_lets_go(tmp_path: Path):
    """The same file counts, once no pipeline holds it."""
    cfg = _cfg(tmp_path, auto_detect_calls=False)
    controller = _controller(_FakeNotifier(), cfg, _FakeRecorder(tmp_path / "rec.wav"))
    daemon = MeetingDaemon(cfg, controller=controller, watcher=object())  # type: ignore[arg-type]

    controller.start_recording(title="Yarida Kalan")
    aktif = controller.active_recording_path
    assert aktif is not None
    aktif.parent.mkdir(parents=True, exist_ok=True)
    aktif.write_bytes(b"\x00" * 200_000)
    assert daemon.scan_unprocessed_recordings(aktif.parent) == []

    # A daemon that died leaves no pipeline behind, so a fresh one sees the file.
    yeni_controller = _controller(_FakeNotifier(), cfg, _FakeRecorder(tmp_path / "rec2.wav"))
    yeni_daemon = MeetingDaemon(cfg, controller=yeni_controller, watcher=object())  # type: ignore[arg-type]
    assert yeni_controller.active_recording_path is None
    assert yeni_daemon.scan_unprocessed_recordings(aktif.parent) == [aktif]


def test_tests_never_touch_the_real_config_directory():
    """The guard behind the accident that cost a live recording's CSRF token.

    A pytest run wrote and then deleted runtime.json in the user's own config
    directory, because one test built a WebUIServer without a config_path. The
    daemon recording a live meeting lost its token with it and `zb` could no
    longer stop the recording.
    """
    from zabit import config as config_module
    from zabit.web_ui import WebUIServer

    gercek = Path(os.environ.get("APPDATA", "")) / "zabit"
    izole = config_module.default_config_path()
    assert gercek not in izole.parents, f"testler gercek dizine bakiyor: {izole}"

    cfg = _cfg(izole.parent)
    sunucu = WebUIServer(
        _controller(_FakeNotifier(), cfg, _FakeRecorder(izole.parent / "rec.wav")), port=0
    )
    assert gercek not in sunucu.config_path.parents
    assert gercek not in sunucu._runtime_file().parents

    # Recordings too: leaving this one out dropped four fake WAVs into the
    # user's own recordings folder, beside a meeting that was being recorded.
    from zabit.recorders.base import default_recording_path

    gercek_kayit = Path(os.environ.get("LOCALAPPDATA", "")) / "zabit"
    kayit = default_recording_path("kapi denemesi")
    assert gercek_kayit not in kayit.parents, f"testler gercek kayit dizinine yaziyor: {kayit}"


# --- a hand-stopped meeting recording itself again (28 Dec, defect 20) ------
#
# Measured on a live Zoom call: the user stopped the recording with `zb`, the
# note was written, and five minutes later the daemon opened a second recording
# of the same call, because Zoom still held the microphone and the cooldown had
# passed. It ran to 17 MB before anyone looked. Stopping by hand has to mean
# "not this call", without costing the recording that was already made.


def test_stopping_by_hand_does_not_start_the_same_call_again(tmp_path: Path, opened_documents):
    cfg = _cfg(tmp_path, auto_detect_calls=True, auto_start_calls=True)
    notifier = _FakeNotifier()
    controller = _controller(notifier, cfg, _FakeRecorder(tmp_path / "rec.wav"))
    daemon = MeetingDaemon(cfg, controller=controller, watcher=object())  # type: ignore[arg-type]

    # The user starts the recording by hand while the call is already running.
    assert controller.start_recording(title="Canli Zoom") is True
    assert daemon.call_watch_once(apps=["Zoom.exe"]) == "degisiklik yok"
    assert daemon._call_detector.tracked_call_app == "Zoom.exe", "cagri sahiplenilmedi"

    # ... and stops it by hand. The summary runs: nothing is lost.
    th = controller.stop_and_process()
    if th is not None:
        th.join(timeout=20)
    assert controller.state == PipelineState.IDLE
    assert controller.last_report is not None, "elle durdurmada ozet yazilmadi"

    # Zoom keeps the microphone. Age the detector's own bookkeeping so the
    # sustained window and the cooldown are both satisfied: without that the
    # tick cannot produce a start signal at all and the test would pass whether
    # or not the fix is there (measured: removing the fix kept it green).
    dedektor = daemon._call_detector
    dedektor._cooldown_until.clear()
    for _ in range(5):
        dedektor._first_seen["Zoom.exe"] = time.monotonic() - (dedektor.sustained_seconds + 5)
        sonuc = daemon.call_watch_once(apps=["Zoom.exe"])
        assert sonuc != "baslatildi", "ayni cagri icin ikinci kayit basladi"
    assert controller.state == PipelineState.IDLE
    assert dedektor.tracked_call_app == "Zoom.exe", "cagri hala sahiplenilmis olmali"


def test_the_next_call_still_starts_once_the_microphone_is_released(tmp_path: Path, opened_documents):
    """The block is per call, not a permanent mute."""
    cfg = _cfg(tmp_path, auto_detect_calls=True, auto_start_calls=True, call_release_seconds=10)
    controller = _controller(_FakeNotifier(), cfg, _FakeRecorder(tmp_path / "rec.wav"))
    daemon = MeetingDaemon(cfg, controller=controller, watcher=object())  # type: ignore[arg-type]
    dedektor = daemon._call_detector

    controller.start_recording(title="Birinci Cagri")
    daemon.call_watch_once(apps=["Zoom.exe"])
    th = controller.stop_and_process()
    if th is not None:
        th.join(timeout=20)
    assert daemon.call_watch_once(apps=["Zoom.exe"]) != "baslatildi"

    # Zoom lets go; after the release window the detector forgets this call.
    simdi = time.monotonic()
    dedektor.update([], now=simdi)
    dedektor.update([], now=simdi + cfg.recorder.call_release_seconds + 1)
    assert dedektor.tracked_call_app is None, "mikrofon birakildiginda takip temizlenmedi"

    # A genuinely new call is recorded again.
    dedektor._cooldown_until.clear()
    sonrasi = simdi + cfg.recorder.call_release_seconds + 2
    dedektor.update(["Zoom.exe"], now=sonrasi)
    sinyal = dedektor.update(["Zoom.exe"], now=sonrasi + dedektor.sustained_seconds + 1)
    assert sinyal.started_app == "Zoom.exe", "yeni cagri hic algilanmadi"


def test_an_empty_transcript_is_still_recorded_as_a_result(tmp_path: Path, opened_documents):
    """Otherwise the same recording is reported as unprocessed forever.

    Measured on 28 Dec: a recording of an empty room transcribed to nothing, the
    cache file was never written, and `zb durum` kept saying "1 unprocessed
    recording"; `zb kurtar` would transcribe it again and fail the same way.
    """
    cfg = _cfg(tmp_path, auto_detect_calls=False)
    ses = tmp_path / "recordings" / "2026-12-28_13-17-00-bos-oda.wav"
    ses.parent.mkdir(parents=True, exist_ok=True)
    ses.write_bytes(b"\x00" * 200_000)

    cagri_sayisi = {"n": 0}

    def _bos_transkript(*_a, **_k):
        cagri_sayisi["n"] += 1
        return []

    controller = PipelineController(
        cfg,
        notifier=_FakeNotifier(),
        recorder_factory=lambda _c: _FakeRecorder(tmp_path / "rec.wav"),
        transcribe_fn=_bos_transkript,
        summarize_fn=lambda _tr, _meta, _proj: SummaryResult(
            project="demo-proje", summary_markdown="## Ozet", my_tasks=[]
        ),
    )
    daemon = MeetingDaemon(cfg, controller=controller, watcher=object())  # type: ignore[arg-type]
    assert daemon.scan_unprocessed_recordings(ses.parent) == [ses]

    th = controller.reprocess_recording(ses)
    if th is not None:
        th.join(timeout=20)
    assert controller.last_error is not None, "bos transkript hata olarak bildirilmeliydi"
    from zabit import datastore

    onbellek = datastore.transcript_path(ses, cfg.resolve_data_dir())
    assert onbellek.exists(), f"bos transkript hic kaydedilmedi ({onbellek})"
    assert daemon.scan_unprocessed_recordings(ses.parent) == [], "kayit hala oksuz gorunuyor"

    # A second attempt must not transcribe the same silence again.
    th = controller.reprocess_recording(ses)
    if th is not None:
        th.join(timeout=20)
    assert cagri_sayisi["n"] == 1, f"Whisper ikinci kez kostu ({cagri_sayisi['n']} cagri)"
