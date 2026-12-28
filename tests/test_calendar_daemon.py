"""Tests for Google Calendar event filtering, PipelineController, and MeetingDaemon."""

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from zabit.calendar_watcher import (
    CalendarEvent,
    find_due_events,
    is_recordable_meeting,
    parse_calendar_event,
)
from zabit.config import AppConfig, VaultConfig
from zabit.controller import PipelineController, PipelineState
from zabit.daemon import MeetingDaemon
from zabit.models import ActionItem, Segment, SummaryResult
from zabit.recorders.base import RecordingSession


def test_parse_calendar_event_skips_all_day_and_cancelled():
    assert parse_calendar_event({"id": "1", "status": "cancelled"}) is None
    assert parse_calendar_event(
        {"id": "2", "summary": "Holiday", "start": {"date": "2026-12-03"}, "end": {"date": "2026-12-04"}}
    ) is None


def test_parse_calendar_event_extracts_meet_link_and_declined_status():
    raw = {
        "id": "ev-1",
        "summary": "Hardware Weekly",
        "start": {"dateTime": "2026-12-02T14:00:00Z"},
        "end": {"dateTime": "2026-12-02T14:30:00Z"},
        "hangoutLink": "https://meet.google.com/abc-defg-hij",
        "attendees": [
            {"displayName": "Alice", "self": True, "responseStatus": "accepted"},
            {"email": "bob@example.com", "responseStatus": "accepted"},
        ],
    }
    ev = parse_calendar_event(raw)
    assert ev is not None
    assert ev.title == "Hardware Weekly"
    assert ev.meeting_url == "https://meet.google.com/abc-defg-hij"
    assert ev.attendees == ["Alice", "bob@example.com"]
    assert ev.self_declined is False
    assert is_recordable_meeting(ev) is True

    raw["attendees"][0]["responseStatus"] = "declined"
    ev_declined = parse_calendar_event(raw)
    assert ev_declined is not None
    assert is_recordable_meeting(ev_declined) is False


def test_find_due_events_respects_lead_window_and_dedup():
    now = datetime(2026, 12, 2, 14, 0, tzinfo=timezone.utc)
    ev_soon = CalendarEvent(
        event_id="soon",
        title="Soon",
        start=now + timedelta(seconds=30),
        end=now + timedelta(minutes=30),
        meeting_url="https://meet.google.com/xxx",
    )
    ev_later = CalendarEvent(
        event_id="later",
        title="Later",
        start=now + timedelta(minutes=10),
        end=now + timedelta(minutes=40),
        meeting_url="https://meet.google.com/yyy",
    )
    ev_solo = CalendarEvent(
        event_id="solo",
        title="Dentist",
        start=now + timedelta(seconds=10),
        end=now + timedelta(minutes=30),
        attendees=["Alice"],
    )

    due = find_due_events([ev_soon, ev_later, ev_solo], now=now, notified_ids=set(), lead_minutes=1)
    assert [e.event_id for e in due] == ["soon"]

    due_again = find_due_events([ev_soon], now=now, notified_ids={"soon"}, lead_minutes=1)
    assert due_again == []


class _FakeRecorder:
    def __init__(self, wav_path: Path):
        self._wav_path = wav_path
        self.is_recording = False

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


def test_daemon_poll_prompts_starts_stops_and_writes_vault(tmp_path: Path):
    (tmp_path / "Projects" / "acme-hw").mkdir(parents=True)
    cfg = AppConfig(vault=VaultConfig(path=tmp_path, auto_sync=False))
    wav = tmp_path / "rec.wav"
    notifier = _FakeNotifier(approve=True)
    states: list[PipelineState] = []

    controller = PipelineController(
        cfg,
        notifier=notifier,
        recorder_factory=lambda _c: _FakeRecorder(wav),
        transcribe_fn=lambda _r, _p, _l, _s: [
            Segment(start=0.0, end=2.0, text="Let's run the Mini PC benchmark.", speaker="Alice")
        ],
        summarize_fn=lambda _tr, _meta, _proj: SummaryResult(
            project="acme-hw",
            summary_markdown="## Executive Summary\n- Agreed to benchmark Mini PC.",
            my_tasks=[ActionItem(title="Run Mini PC benchmark", owner="Alice", deadline="2026-12-06")],
        ),
        on_state_change=states.append,
    )

    now = datetime(2026, 12, 2, 14, 0, tzinfo=timezone.utc)
    ev = CalendarEvent(
        event_id="hw-1",
        title="Hardware Planning",
        start=now,
        end=now + timedelta(minutes=30),
        attendees=["Alice", "Bob"],
        meeting_url="https://meet.google.com/hw",
    )

    class _FakeWatcher:
        def fetch_upcoming(self, *, now=None, window_minutes=15):
            return [ev]

    daemon = MeetingDaemon(cfg, controller=controller, watcher=_FakeWatcher())  # type: ignore[arg-type]

    assert daemon.poll_once(now=now) == 1
    assert controller.state == PipelineState.RECORDING
    assert len(notifier.prompts) == 1

    # End-time reminder triggers once after meeting end
    assert controller.notify_if_meeting_ended(now + timedelta(minutes=31)) is True
    assert controller.notify_if_meeting_ended(now + timedelta(minutes=32)) is False

    # Stop and process synchronously in test
    controller.stop_and_process(background=False)
    assert controller.state == PipelineState.IDLE
    assert controller.last_error is None
    assert controller.last_report is not None
    assert controller.last_report.note_path.exists()
    assert controller.last_report.tasks_added == 1
    # The transcript moved into the data directory's transcripts/ folder on
    # 28 Dec; datastore resolves either layout, so this assertion holds for a
    # recordings folder written by an older version too.
    from zabit import datastore

    assert datastore.transcript_path(wav, cfg.resolve_data_dir()).exists()
    # Listeners run on their own thread, so the last state may still be on its way.
    deadline = time.monotonic() + 5
    while len(states) < 3 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert states == [PipelineState.RECORDING, PipelineState.PROCESSING, PipelineState.IDLE]


def test_controller_runtime_switches():
    cfg = AppConfig()
    controller = PipelineController(cfg, notifier=_FakeNotifier())
    controller.switch_recorder_backend("obs")
    controller.switch_whisper_profile("gpu-fast")
    controller.switch_whisper_backend("api")
    assert cfg.recorder.backend == "obs"
    assert cfg.whisper.profile == "gpu-fast"
    assert cfg.whisper.backend == "api"
def test_daemon_skips_calendar_fetch_when_offline():
    cfg = AppConfig()
    cfg.general.offline = True
    cfg.calendar.enabled = True

    class _ForbiddenWatcher:
        def fetch_upcoming(self, **_kwargs):
            raise AssertionError("Calendar fetch attempted in offline mode")

    daemon = MeetingDaemon(
        cfg,
        controller=PipelineController(cfg),
        watcher=_ForbiddenWatcher(),  # type: ignore[arg-type]
    )

    assert daemon.poll_once() == 0