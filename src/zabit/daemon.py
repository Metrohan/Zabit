"""Background daemon combining Google Calendar polling, notifications, and tray UI."""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from pathlib import Path

from zabit.calendar_watcher import GoogleCalendarWatcher, find_due_events
from zabit.call_detector import CallDetector, detect_active_call_apps
from zabit.config import AppConfig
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
        self.watcher = watcher or GoogleCalendarWatcher(cfg.calendar)
        self.config_path = config_path
        self._stop_event = threading.Event()
        self._notified_ids: set[str] = set()
        self._poll_thread: threading.Thread | None = None
        self._call_thread: threading.Thread | None = None
        self._call_detector = CallDetector(sustained_seconds=float(cfg.recorder.call_detect_seconds))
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
            if self.controller.state != PipelineState.IDLE:
                continue
            prompted += 1
            local_start = ev.start.astimezone().strftime("%H:%M")
            approved = self.controller.notifier.prompt_start_recording(ev.title, local_start)
            if approved:
                self.controller.start_recording(event=ev)
                break
        return prompted

    def _poll_loop(self) -> None:
        interval = max(15, int(self.cfg.calendar.poll_interval_seconds))
        while not self._stop_event.is_set():
            try:
                self.poll_once()
            except Exception as exc:
                print(f"[zabit] Takvim kontrol hatası: {exc}")
            self._stop_event.wait(interval)

    def _call_watch_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                if self.cfg.recorder.auto_detect_calls:
                    apps = detect_active_call_apps()
                    signal = self._call_detector.update(apps)
                    if signal.ended_app and self.controller.state == PipelineState.RECORDING:
                        self.controller.notifier.info(
                            "Çağrı Bitti Görünüyor",
                            f"{signal.ended_app} mikrofonu kapattı. Kaydı durdurup özetleyebilirsin.",
                        )
                    elif signal.started_app and self.controller.state == PipelineState.IDLE:
                        approved = self.controller.notifier.prompt_start_recording(
                            f"Aktif Çağrı ({signal.started_app})",
                            "şimdi",
                        )
                        if approved:
                            if self.controller.start_recording(title=f"Call ({signal.started_app})"):
                                self._call_detector.mark_recording_call(signal.started_app)
            except Exception as exc:
                print(f"[zabit] Çağrı algılama hatası: {exc}")
            self._stop_event.wait(3.0)

    def start_background_poller(self) -> None:
        self._stop_event.clear()
        if self.cfg.calendar.enabled:
            self._poll_thread = threading.Thread(target=self._poll_loop, daemon=True)
            self._poll_thread.start()
        if self.cfg.recorder.auto_detect_calls:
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

    def run(self, *, with_tray: bool = True, with_ui: bool = True, ui_port: int = 8765) -> None:
        """Run the daemon with optional local Web UI and system tray icon."""
        panel_url: str | None = None
        if with_ui:
            self._web_ui = WebUIServer(
                self.controller,
                config_path=self.config_path,
                port=ui_port,
            )
            panel_url = self._web_ui.start()
            print(f"[zabit] Kontrol paneli: {panel_url}")

        if self.cfg.calendar.enabled or self.cfg.recorder.auto_detect_calls:
            self.start_background_poller()

        if with_tray:
            run_tray(self.controller, panel_url=panel_url, on_quit=self.stop)
            return

        print("zabit daemon (tray kapalı) çalışıyor. Çıkmak için Ctrl+C...")
        try:
            while not self._stop_event.is_set():
                self._stop_event.wait(1.0)
        except KeyboardInterrupt:
            self.stop()
