"""What the night panel needs beyond the classic one: a sound trace, upcoming
meetings, recordings with their real titles, and the page's own files.

This is the panel at "/"; the classic one keeps working on its own at "/classic".
"""

from __future__ import annotations

import threading
import time
import wave
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from zabit import datastore
from zabit.audio_devices import list_audio_devices
from zabit.calendar_watcher import (
    CalendarSignInNeeded,
    GoogleCalendarWatcher,
    is_recordable_meeting,
    saved_calendar_service,
)
from zabit.controller import PipelineState
from zabit.meeting_types import TYPES, catalog, clean_types, label_counts
from zabit.retention import AUDIO_EXTENSIONS, is_empty_side_file

if TYPE_CHECKING:
    from zabit.web_ui import WebUIServer

STAGES = ("transcribing", "summarizing", "writing")
# Waiting for the meeting's type sits between the first two; the page shows it as its own question.
STAGE_OF = {"transcribing": 0, "asking": 1, "summarizing": 1, "writing": 2}
CALENDAR_CACHE_SECONDS = 60.0
CALENDAR_WINDOW_MINUTES = 12 * 60

# A fixed list and not a folder listing: a request can only ever name one of these.
ASSETS = {
    "runtime.js": "text/javascript; charset=utf-8",
    "game.js": "text/javascript; charset=utf-8",
    "scene.js": "text/javascript; charset=utf-8",
    "english.js": "text/javascript; charset=utf-8",
    "panel.js": "text/javascript; charset=utf-8",
    "room.png": "image/png",
    # Served from here so the page needs no internet; licences sit beside them.
    "jersey20.ttf": "font/ttf",
    "schibsted-grotesk.ttf": "font/ttf",
}
OPTIONAL_ASSETS = {"room-wide.png": "image/png"}


def _file(name: str) -> bytes:
    return (resources.files("zabit") / "night" / name).read_bytes()


def render_night_html(csrf_token: str, instance_id: str) -> bytes:
    html = _file("index.html").decode("utf-8")
    return html.replace("__CSRF_TOKEN__", csrf_token).replace("__INSTANCE_ID__", instance_id).encode("utf-8")


def read_asset(name: str) -> tuple[bytes, str] | None:
    kind = ASSETS.get(name)
    if kind:
        return _file(name), kind
    # The wide room is optional: the panel asks for it and shows the plain room without it.
    kind = OPTIONAL_ASSETS.get(name)
    if kind:
        try:
            return _file(name), kind
        except FileNotFoundError:
            return None
    return None


def level_fraction(db: float | None) -> float:
    """dBFS as a bar height: -60 is the floor, -8 fills it."""
    return 0.0 if db is None else round(max(0.0, min(1.0, (db + 60.0) / 52.0)), 2)


def wav_seconds(path: Path) -> int | None:
    """Length from the header's rate and the file's size.

    Not from the header's own length: a recording cut short by a crash has a
    header that says zero while the hour of sound is there.
    """
    try:
        with wave.open(str(path), "rb") as wf:
            per_second = wf.getframerate() * wf.getnchannels() * wf.getsampwidth()
        return int(max(0, path.stat().st_size - 44) / per_second) if per_second else None
    except (OSError, EOFError, wave.Error):
        return None


class NightPanel:
    """Watches the running recording once a second and answers the page."""

    def __init__(
        self,
        server: WebUIServer,
        *,
        calendar_service: Callable[[Path], Any] = saved_calendar_service,
        devices: Callable[[], dict[str, Any]] = list_audio_devices,
    ) -> None:
        self._server = server
        self._calendar_service = calendar_service
        self._devices_fn = devices
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

        self._recording: str | None = None
        self._trace: list[list[float]] = []
        self._problem_since: int | None = None
        self._problem_text = ""

        self._devices: dict[str, Any] | None = None

        self._calendar: dict[str, Any] = {"state": "unknown", "events": []}
        self._calendar_at: float | None = None
        self._calendar_run = 0
        self._calendar_busy = False

    # --- the running recording -------------------------------------------------

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="zabit-night-trace", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None

    def _loop(self) -> None:
        while not self._stop.wait(1.0):
            try:
                self.sample()
            except Exception:  # a missed second must not end the trace
                continue

    def sample(self) -> None:
        """Bring the trace up to the recording's current second."""
        ctrl = self._server.controller
        recording = ctrl.active_recording_path if ctrl.state == PipelineState.RECORDING else None
        if recording is None:
            return
        meters = ctrl.channel_meters
        problem = ctrl.recording_problem
        elapsed = int(ctrl.recording_elapsed_minutes * 60)
        value = [level_fraction((meters.get(k) or {}).get("live_rms_db")) for k in ("mic", "system")]
        with self._lock:
            if recording.name != self._recording:
                self._recording = recording.name
                self._trace = []
                self._problem_since = None
                self._problem_text = ""
            # One entry per second of the recording: a tick that came late fills
            # the seconds it missed, so an index in the trace stays a time.
            while len(self._trace) < elapsed:
                self._trace.append(value)
            if problem and problem["active"]:
                if self._problem_since is None:
                    self._problem_since = elapsed
                self._problem_text = problem["text"]
            else:
                self._problem_since = None

    def live(self, since: int = 0) -> dict[str, Any]:
        """Small enough to be asked twice a second."""
        ctrl = self._server.controller
        state = ctrl.state
        path = ctrl.active_recording_path if state == PipelineState.RECORDING else None
        out: dict[str, Any] = {
            "instance_id": self._server.instance_id,
            "state": state.value,
            "recording": path.name if path else None,
            "elapsed": int(ctrl.recording_elapsed_minutes * 60),
            "meters": ctrl.channel_meters,
            "trace_from": 0,
            "trace": [],
            "problem": None,
            "output_fallback": ctrl.output_fallback,
        }
        with self._lock:
            if path is not None and path.name == self._recording:
                start = since if 0 <= since <= len(self._trace) else 0
                out["trace_from"] = start
                out["trace"] = self._trace[start:]
                if self._problem_since is not None:
                    out["problem"] = {"since": self._problem_since, "text": self._problem_text}
        return out

    def status(self) -> dict[str, Any]:
        ctrl = self._server.controller
        out = self._server.build_status_payload()
        failed, failed_title = ctrl.last_error_recording
        stage = ctrl.processing_stage
        out["night"] = {
            "recording_title": ctrl.recording_title,
            "marks": ctrl.marks,
            "gaps": ctrl.recording_gaps,
            "processing_title": ctrl.processing_title,
            "stage": STAGE_OF.get(stage, 0),
            "error": (
                {
                    "text": ctrl.last_error,
                    "title": failed_title,
                    "can_retry": failed is not None and failed.exists(),
                }
                if ctrl.last_error
                else None
            ),
            "calendar": self.calendar(),
            "types": {
                "on": ctrl.cfg.general.ask_meeting_type and not ctrl.cfg.is_offline,
                "all": list(TYPES),
                "names": {k.key: k.name(ctrl.cfg.general.language) for k in TYPES.values()},
                "catalog": catalog(ctrl.cfg.general.language),
                "recording": ctrl.recording_types,
                "questions": ctrl.type_questions,
                "choices": ctrl.type_choices,
                "labels": label_counts(ctrl.cfg.resolve_data_dir()),
            },
        }
        return out

    def retry_failed(self) -> None:
        ctrl = self._server.controller
        path, title = ctrl.last_error_recording
        if path is None or not path.exists():
            raise ValueError("Yeniden denenecek kayıt bulunamadı.")
        if ctrl.state != PipelineState.IDLE:
            raise ValueError("Kayıt veya işleme sürüyor, bitince yeniden dene.")
        ctrl.reprocess_recording(path, title=title or None, background=True)
        ctrl.dismiss_error()

    # --- past recordings ------------------------------------------------------

    def recordings(self, limit: int = 300) -> list[dict[str, Any]]:
        ctrl = self._server.controller
        data_dir = ctrl.cfg.resolve_data_dir()
        folder = self._server.recordings_dir
        busy = {p.name for p in ctrl.busy_recording_paths}
        if not folder.is_dir():
            return []
        found: list[tuple[float, int, Path]] = []
        for item in folder.iterdir():
            try:
                if item.is_file() and item.suffix.lower() in AUDIO_EXTENSIONS and not is_empty_side_file(item):
                    info = item.stat()
                    found.append((info.st_mtime, info.st_size, item))
            except OSError:
                continue
        found.sort(key=lambda f: f[0], reverse=True)
        out = []
        for mtime, size, path in found[:limit]:
            record = datastore.meeting_record(path, data_dir)
            meeting = datastore.load_meeting(path, data_dir)
            gaps = record.get("gaps")
            out.append(
                {
                    "filename": path.name,
                    "title": meeting.title,
                    "date": meeting.date,
                    "mtime": int(mtime),
                    "size": size,
                    "seconds": wav_seconds(path) if path.suffix.lower() == ".wav" else None,
                    "has_transcript": datastore.transcript_path(path, data_dir).exists(),
                    # None: recorded before gaps were kept, so nobody knows.
                    "gaps": len(gaps) if isinstance(gaps, list) else None,
                    "busy": path.name in busy,
                    # What it was summarised as, and whether its folder is still there to open.
                    "types": self._written_types(record),
                    "has_folder": bool(self.note_folder(path)),
                }
            )
        return out

    @staticmethod
    def _written_types(record: dict) -> list[str]:
        """Every kind this recording has a note for, not only the kinds of its last run."""
        notes = record.get("notes")
        found = []
        for kind, note in (notes.items() if isinstance(notes, dict) else ()):
            try:
                if Path(note["path"]).is_file():
                    found.append(kind)
            except (KeyError, TypeError):
                continue
        return clean_types(found) or clean_types(record.get("types"))

    def note_folder(self, audio_path: Path) -> Path | None:
        """Where this recording's note(s) are: its own folder, or the folder of its single note."""
        record = datastore.meeting_record(audio_path, self._server.controller.cfg.resolve_data_dir())
        for key, parent in (("folder", False), ("note", True)):
            try:
                found = Path(record[key])
            except (KeyError, TypeError):
                continue
            found = found.parent if parent else found
            if found.is_dir():
                return found
        return None

    def last_note_folder(self) -> Path | None:
        """The folder of the note written last; after a restart, of the newest recording that has one.

        With no note anywhere yet it is the vault itself, so the click still shows where notes will go.
        """
        ctrl = self._server.controller
        report = ctrl.last_report
        if report and report.note_path.parent.is_dir():
            return report.note_path.parent
        folder = self._server.recordings_dir
        try:
            newest = sorted((p for p in folder.iterdir() if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            newest = []
        for path in newest[:50]:
            found = self.note_folder(path)
            if found:
                return found
        vault = ctrl.cfg.vault.path
        return vault if vault and Path(vault).is_dir() else None

    # --- devices and calendar -------------------------------------------------

    def devices(self) -> dict[str, Any]:
        """Microphones and outputs. While recording, the list from before it.

        Listing them starts a second PortAudio next to the one that records.
        """
        if self._server.controller.state != PipelineState.RECORDING:
            self._devices = self._devices_fn()
        return self._devices or {"microphones": [], "monitors": []}

    def forget_calendar(self) -> None:
        """The sign-in changed: whatever was read or is being read is stale."""
        with self._lock:
            self._calendar_at = None
            self._calendar_run += 1
            self._calendar_busy = False
            self._calendar = {"state": "unknown", "events": []}

    def calendar(self) -> dict[str, Any]:
        """Last known answer at once; a new one is fetched in the background."""
        cfg = self._server.controller.cfg
        if cfg.is_offline:
            return {"state": "offline", "events": []}
        if not cfg.calendar.token_file.exists():
            return {"state": "signed_out", "events": []}
        with self._lock:
            fresh = self._calendar_at is not None and time.monotonic() - self._calendar_at < CALENDAR_CACHE_SECONDS
            if not fresh and not self._calendar_busy:
                self._calendar_busy = True
                threading.Thread(target=self._read_calendar, args=(self._calendar_run,), daemon=True).start()
            now = datetime.now(timezone.utc).isoformat()
            return {
                "state": self._calendar["state"],
                "events": [e for e in self._calendar["events"] if e["end"] > now],
            }

    def _read_calendar(self, run: int) -> None:
        cfg = self._server.controller.cfg.calendar
        try:
            watcher = GoogleCalendarWatcher(cfg, service=self._calendar_service(cfg.token_file))
            events = [
                {
                    "title": e.title,
                    "start": e.start.astimezone(timezone.utc).isoformat(),
                    "end": e.end.astimezone(timezone.utc).isoformat(),
                    "recordable": is_recordable_meeting(
                        e, only_with_link_or_attendees=cfg.only_with_link_or_attendees
                    ),
                }
                for e in watcher.fetch_upcoming(window_minutes=CALENDAR_WINDOW_MINUTES)
            ]
            answer = {"state": "connected", "events": events}
        except CalendarSignInNeeded:
            answer = {"state": "expired", "events": []}
        except Exception as exc:
            answer = {"state": "unreachable", "events": [], "error": str(exc)[:200]}
        with self._lock:
            if run != self._calendar_run:
                return
            self._calendar = answer
            self._calendar_at = time.monotonic()
            self._calendar_busy = False
