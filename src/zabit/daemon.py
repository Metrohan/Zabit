"""Background daemon combining Google Calendar polling, notifications, and tray UI."""

from __future__ import annotations

import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from zabit.calendar_watcher import GoogleCalendarWatcher, find_due_events
from zabit.call_detector import CallDetector, detect_active_call_apps
from zabit import _proc, datastore
from zabit.config import AppConfig, default_data_dir
from zabit.controller import PipelineController, PipelineState
from zabit.tray_ui import run_tray
from zabit.web_ui import WebUIServer


class MeetingDaemon:
    """Polls Google Calendar & spontaneous mic calls, prompting user before recording."""

    def __init__(
        self,
        cfg: AppConfig,
        *,
        controller: PipelineController | None = None,
        watcher: GoogleCalendarWatcher | None = None,
        config_path: Path | None = None,
    ) -> None:
        self.cfg = cfg
        self.controller = controller or PipelineController(cfg)
        self.watcher = watcher or GoogleCalendarWatcher(cfg.calendar, interactive=False)
        self.config_path = config_path
        self._stop_event = threading.Event()
        self._notified_ids: set[str] = set()
        self._poll_thread: threading.Thread | None = None
        self._call_thread: threading.Thread | None = None
        self.last_processing_thread: threading.Thread | None = None
        # Heartbeat of the microphone watch. Without it "is the trigger alive?"
        # has no answer from outside: the panel answers, the process runs, the
        # tray icon sits there, and a watch thread that never ticks looks
        # exactly the same. This repo already paid for that shape of mistake
        # once, with a config flag that was dead on one platform.
        self.last_call_check: float = 0.0
        self.call_checks = 0
        self.last_seen_apps: list[str] = []
        self._call_detector = CallDetector(
            sustained_seconds=float(cfg.recorder.call_detect_seconds),
            cooldown_seconds=float(cfg.recorder.call_cooldown_seconds),
            release_seconds=float(cfg.recorder.call_release_seconds)
            if cfg.recorder.auto_stop_calls
            else 0.0,
        )
        self._web_ui: WebUIServer | None = None

    def poll_once(self, *, now: datetime | None = None) -> int:
        """Run a single calendar check cycle; returns number of events prompted."""
        ref = now or datetime.now(timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)

        # Remind user if an active calendar-backed recording has passed its end time
        self.controller.notify_if_meeting_ended(ref)

        if not self.cfg.calendar.enabled or self.cfg.is_offline:
            return 0

        events = self.watcher.fetch_upcoming(now=ref)
        due = find_due_events(
            events,
            now=ref,
            notified_ids=self._notified_ids,
            lead_minutes=self.cfg.calendar.lead_minutes,
            only_with_link_or_attendees=self.cfg.calendar.only_with_link_or_attendees,
        )

        prompted = 0
        for ev in due:
            self._notified_ids.add(ev.event_id)
            if self.controller.state == PipelineState.RECORDING:
                continue
            prompted += 1
            local_start = ev.start.astimezone().strftime("%H:%M")
            approved = self.controller.notifier.prompt_start_recording(ev.title, local_start)
            if approved:
                self.controller.start_recording(event=ev)
                break
        return prompted

    def _poll_loop(self) -> None:
        while not self._stop_event.is_set():
            # Read every round, so a change made in the panel applies at once.
            interval = max(15, int(self.cfg.calendar.poll_interval_seconds))
            try:
                # Without a sign-in (or while disabled in the panel) do not poll.
                if self.cfg.calendar.enabled and self.watcher.signed_in:
                    self.poll_once()
            except Exception as exc:
                self._say(f"Takvim kontrol hatası: {exc}")
            self._stop_event.wait(interval)

    def _say(self, mesaj: str) -> None:
        """Print and keep. The console scrolls away and a toast leaves nothing;
        what the daemon did between a start and a note was unmeasurable after
        the fact, which is why the dated log exists."""
        print(f"[zabit] {mesaj}")
        datastore.append_log(self.cfg.resolve_data_dir(), mesaj)

    def enforce_recording_limits(self) -> str:
        """Stop or warn about a recording that has run too long.

        The call watch stops only the recordings it started itself: a recording
        started by hand (CLI, tray, panel, global shortcut) is released by
        nobody, has no upper bound, and grows at about 219 MB an hour. This is
        the stop that belongs to no person.
        """
        if self.controller.state != PipelineState.RECORDING:
            return "kayit yok"
        limit = self.cfg.recorder.max_recording_minutes
        remind = self.cfg.recorder.remind_every_minutes
        if limit <= 0 and remind <= 0:
            return "kapali"

        elapsed = self.controller.recording_elapsed_minutes

        if limit > 0 and elapsed >= limit:
            # Printed as well as notified: a toast leaves no trace to measure
            # afterwards, and this is the arm that ends somebody's meeting.
            self._say(f"Kayıt süresi doldu ({int(elapsed)} dk), durduruluyor ve özetleniyor.")
            self.controller.notifier.info(
                "Kayıt Süresi Doldu",
                f"{int(elapsed)} dakika sonra kayıt durduruluyor, özet hazırlanıyor.",
            )
            self.last_processing_thread = self.controller.stop_and_process()
            # Tracking is deliberately kept: the call is still going on, and
            # clearing it here let the same call start a second recording as
            # soon as the cooldown passed.
            return "durduruldu"

        if remind > 0 and elapsed >= remind:
            due = int(elapsed // remind) * remind
            if self.controller.mark_recording_reminder(due):
                kalan = f", sınıra {max(0, limit - due)} dakika" if limit > 0 else ""
                self._say(f"Kayıt {due} dakikadır sürüyor{kalan}.")
                self.controller.notifier.info(
                    "Kayıt Sürüyor",
                    f"{due} dakikadır kayıttasın{kalan}.",
                )
                return "hatirlatildi"

        return "suruyor"

    def scan_unprocessed_recordings(self, recordings_dir: Path | None = None) -> list[Path]:
        """Recordings left without a transcript, newest last.

        If the daemon dies while recording (reboot, logoff, kill) the WAV stays
        on disk and the summary never runs. Measured on 16 Dec: a five-minute
        call recording sat unprocessed for twelve days and nothing said so,
        because nobody looks in the recordings folder.

        The file being recorded right now is not an orphan. Measured on 28 Dec:
        `zb durum` told the user "1 unprocessed recording" about the meeting the
        daemon was recording at that moment. Freshness cannot tell them apart,
        because NTFS writes the modified timestamp lazily: the live file's stamp
        was eleven minutes behind while the file itself grew every second. The
        pipeline knows which file it holds, so that is what gets excluded.
        """
        base = recordings_dir or self.cfg.data_subdir(datastore.RECORDINGS)
        if not base.is_dir():
            return []
        mesgul = set(self.controller.busy_recording_paths)
        veri_dizini = self.cfg.resolve_data_dir()
        orphans: list[Path] = []
        for entry in sorted(base.glob("*.wav")):
            if entry.name.endswith(tuple(f".cikis{n}.wav" for n in range(2, 10))):
                continue
            if entry in mesgul:
                continue
            try:
                bilgi = entry.stat()
            except OSError:
                continue
            if bilgi.st_size <= 1024:
                continue
            if datastore.transcript_path(entry, veri_dizini).exists():
                continue
            orphans.append(entry)
        return orphans

    def report_unprocessed_recordings(self, recordings_dir: Path | None = None) -> int:
        """Tell the user once, at startup, about recordings that were never summarised."""
        orphans = self.scan_unprocessed_recordings(recordings_dir)
        if not orphans:
            return 0
        newest = orphans[-1]
        self.controller.notifier.info(
            "İşlenmemiş Kayıt Var",
            f"{len(orphans)} kayıt özetlenmemiş (en yenisi {newest.name}). Panelden yeniden işleyebilirsin.",
        )
        self._say(f"İşlenmemiş {len(orphans)} kayıt var: {newest.name}")
        return len(orphans)

    def call_watch_once(self, *, apps: list[str] | None = None) -> str:
        """One tick of the microphone watch; returns what it did.

        Split out of the loop for the same reason `poll_once` exists on the
        calendar side: the behaviour that matters here -- start without asking,
        stop once the microphone stays released -- cannot be measured through a
        thread that sleeps three seconds between ticks.
        """
        if self.controller.state == PipelineState.RECORDING:
            self.controller.check_recording_health()
            sonuc = self.enforce_recording_limits()
            if sonuc == "durduruldu":
                return "sure doldu"
        if not self.cfg.recorder.auto_detect_calls:
            return "kapali"

        active = detect_active_call_apps() if apps is None else apps
        self.last_call_check = time.time()
        self.call_checks += 1
        self.last_seen_apps = list(active)
        # A recording started by hand during a call should also end with the
        # call: adopt the app holding the microphone so the release window
        # applies to it too. Without this the hand-started recording has no
        # owner for its stop (S8).
        #
        # Adoption does not depend on auto_stop_calls, because it does two jobs:
        # it owns the stop, and it marks the call as already recorded so it
        # cannot trigger a second recording after the user stops by hand.
        if (
            self.controller.state == PipelineState.RECORDING
            and active
            and self._call_detector.tracked_call_app is None
        ):
            self._call_detector.mark_recording_call(active[0])

        signal = self._call_detector.update(active)

        if signal.ended_app and self.controller.state == PipelineState.RECORDING:
            if self.cfg.recorder.auto_stop_calls:
                # The grace window has already passed inside the detector, so
                # this is a release that held, not a blink. Stopping here is what
                # makes the summary arrive on its own: nobody has to remember to
                # press stop, and a meeting nobody stopped kept recording until
                # the day or the disk ran out.
                self.controller.notifier.info(
                    "Çağrı Bitti, Kayıt Durduruluyor",
                    f"{signal.ended_app} mikrofonu bıraktı. Özet hazırlanıyor.",
                )
                # Kept so a caller can wait for the summary: the pipeline runs
                # on its own thread, so "stopped" is not "note written".
                self.last_processing_thread = self.controller.stop_and_process()
                return "durduruldu"
            self.controller.notifier.info(
                "Çağrı Bitti Görünüyor",
                f"{signal.ended_app} mikrofonu kapattı. Kaydı durdurup özetleyebilirsin.",
            )
            return "bildirildi"

        # Not "== IDLE": back-to-back calls are the normal case, and the first
        # one is still being summarised when the second begins.
        if signal.started_app and self.controller.state != PipelineState.RECORDING:
            if self.cfg.recorder.auto_start_calls:
                if self.controller.start_recording(title=f"Call ({signal.started_app})"):
                    self._call_detector.mark_recording_call(signal.started_app)
                    return "baslatildi"
                return "baslatilamadi"
            approved = self.controller.notifier.prompt_start_recording(
                f"Aktif Çağrı ({signal.started_app})",
                "şimdi",
            )
            if approved and self.controller.start_recording(title=f"Call ({signal.started_app})"):
                self._call_detector.mark_recording_call(signal.started_app)
                return "baslatildi"
            return "atlandi"

        return "degisiklik yok"

    def _call_watch_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.call_watch_once()
            except Exception as exc:
                self._say(f"Çağrı algılama hatası: {exc}")
            self._stop_event.wait(3.0)

    def ensure_calendar_poller(self) -> None:
        """Start watching the calendar if it is on and nobody watches it yet."""
        if not self.cfg.calendar.enabled or self._stop_event.is_set():
            return
        if self._poll_thread is None or not self._poll_thread.is_alive():
            self._poll_thread = threading.Thread(target=self._poll_loop, daemon=True)
            self._poll_thread.start()

    def start_background_poller(self) -> None:
        self._stop_event.clear()
        self.ensure_calendar_poller()
        # The watch thread is also what applies the recording limit and the
        # reminder, so it has to run even when call detection is off.
        if (
            self.cfg.recorder.auto_detect_calls
            or self.cfg.recorder.max_recording_minutes > 0
            or self.cfg.recorder.remind_every_minutes > 0
        ):
            self._call_thread = threading.Thread(target=self._call_watch_loop, daemon=True)
            self._call_thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._web_ui is not None:
            self._web_ui.stop()
            self._web_ui = None
        if self._poll_thread is not None:
            self._poll_thread.join(timeout=3.0)
        if self._call_thread is not None:
            self._call_thread.join(timeout=3.0)

    def open_panel_window(self, port: int) -> None:
        """Show the panel in Zabıt's own window, which is a process of its own.

        The tray owns this process's main thread, and a window needs one. A
        second `zabit ui` finds this daemon on the port and becomes its window
        (or brings the open one forward); without the toolkit it opens a browser.
        """
        command = [sys.executable, "-m", "zabit"]
        if self.config_path is not None:
            command += ["--config", str(self.config_path)]
        _proc.popen([*command, "ui", "--port", str(port)])

    def run(self, *, with_tray: bool = True, with_ui: bool = True, ui_port: int = 8765) -> None:
        """Run the daemon with optional local Web UI and system tray icon."""
        panel_url: str | None = None
        if with_ui:
            self._web_ui = WebUIServer(
                self.controller,
                config_path=self.config_path,
                port=ui_port,
                daemon=self,
            )
            self._web_ui.open_viewer = lambda: self.open_panel_window(ui_port)
            panel_url = self._web_ui.start()
            self._say(f"Kontrol paneli: {panel_url}")

        self.report_unprocessed_recordings()

        if (
            self.cfg.calendar.enabled
            or self.cfg.recorder.auto_detect_calls
            or self.cfg.recorder.max_recording_minutes > 0
            or self.cfg.recorder.remind_every_minutes > 0
        ):
            self.start_background_poller()

        if with_tray:
            run_tray(
                self.controller,
                panel_url=panel_url,
                on_quit=self.stop,
                open_panel=(lambda: self.open_panel_window(ui_port)) if with_ui else None,
            )
            return

        print("zabit daemon (tray kapalı) çalışıyor. Çıkmak için Ctrl+C...")
        try:
            while not self._stop_event.is_set():
                self._stop_event.wait(1.0)
        except KeyboardInterrupt:
            self.stop()
