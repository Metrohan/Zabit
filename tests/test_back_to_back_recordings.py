"""A new recording while the last one is processed, live meters, and stale panels."""

from __future__ import annotations

import json
import re
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from zabit import datastore
from zabit.config import AppConfig, GeneralConfig
from zabit.controller import PipelineController, PipelineState
from zabit.daemon import MeetingDaemon
from zabit.models import Segment, SummaryResult
from zabit.recorders.base import RecordingSession, channel_meters
from zabit.recorders.windows_wasapi import WindowsWASAPIRecorder
from zabit.retention import discard_empty_side_files
from zabit.web_ui import WebUIServer


class _Notifier:
    def info(self, *_a) -> None:
        pass

    def prompt_start_recording(self, *_a) -> bool:
        return False


class _Recorder:
    """Writes a file and records when it was opened and closed."""

    def __init__(self, events: list[str], stop_delay: float = 0.0) -> None:
        self.events = events
        self.stop_delay = stop_delay

    is_recording = True

    def start(self, output_path: Path | None = None) -> RecordingSession:
        self.path = output_path
        self.path.write_bytes(b"R" * 4096)
        self.events.append("open")
        return RecordingSession(self.path, "fake", datetime.now(), 2)

    def stop(self) -> Path:
        time.sleep(self.stop_delay)
        self.events.append("closed")
        return self.path


class _Pipeline:
    """A controller whose transcription waits until the test lets it go."""

    def __init__(self, tmp_path: Path, stop_delay: float = 0.0) -> None:
        cfg = AppConfig(general=GeneralConfig(data_dir=str(tmp_path / "data")))
        cfg.general.surface_when_ready = "notification"
        cfg.vault.path = tmp_path / "vault"
        self.events: list[str] = []
        self.gate = threading.Event()
        self.notes: dict[str, str] = {}
        self.order: list[str] = []
        self.running = 0
        self.most_at_once = 0
        self.controller = PipelineController(
            cfg,
            notifier=_Notifier(),
            recorder_factory=lambda _c: _Recorder(self.events, stop_delay),
            transcribe_fn=self._transcribe,
            summarize_fn=self._summarize,
        )

    def _transcribe(self, *_a) -> list[Segment]:
        self.running += 1
        self.most_at_once = max(self.most_at_once, self.running)
        assert self.gate.wait(10)
        time.sleep(0.05)
        self.running -= 1
        return [Segment(start=0.0, end=1.0, text="merhaba", speaker="Me")]

    def _summarize(self, _transcript, metadata, _projects) -> SummaryResult:
        self.notes[metadata.title] = metadata.user_notes
        self.order.append(metadata.title)
        return SummaryResult(summary_markdown="## Ozet\n- tamam", project="inbox", my_tasks=[])


@pytest.fixture
def pipeline(tmp_path):
    p = _Pipeline(tmp_path)
    yield p
    p.gate.set()


def test_a_meeting_can_start_while_the_last_one_is_processed(pipeline):
    c = pipeline.controller
    assert c.start_recording(title="Bir")
    c.set_live_notes("birinci not")
    first = c.stop_and_process()
    assert c.state == PipelineState.PROCESSING

    assert c.start_recording(title="Iki"), "isleme surerken kayit baslamadi"
    c.set_live_notes("ikinci not")
    assert c.state == PipelineState.RECORDING
    assert c.processing_count == 1 and c.processing_stage == "transcribing"

    pipeline.gate.set()
    first.join(10)
    # The first job ending must touch neither the recording nor its notes.
    assert c.state == PipelineState.RECORDING
    assert c.live_notes == "ikinci not"
    assert c.processing_count == 0

    c.stop_and_process().join(10)
    assert c.state == PipelineState.IDLE
    assert pipeline.notes == {"Bir": "birinci not", "Iki": "ikinci not"}
    assert c.last_error is None


def test_queued_meetings_are_processed_one_at_a_time_and_in_order(pipeline):
    """Two Whisper models do not fit on a 4 GB card, and notes should not swap."""
    c = pipeline.controller
    threads = []
    for title in ("Bir", "Iki", "Uc"):
        assert c.start_recording(title=title)
        threads.append(c.stop_and_process())
        # The microphone is let go of at once, not when the job's turn comes.
        assert c._recorder_released.wait(5)
    assert c.processing_count == 3 and c.state == PipelineState.PROCESSING
    pipeline.gate.set()
    for th in threads:
        th.join(10)
    assert pipeline.most_at_once == 1
    assert pipeline.order == ["Bir", "Iki", "Uc"]
    assert c.state == PipelineState.IDLE


def test_a_failed_job_does_not_block_the_ones_behind_it(pipeline):
    c = pipeline.controller
    real = c._summarize_fn

    def _fail_first(transcript, metadata, projects):
        if metadata.title == "Bir":
            raise RuntimeError("bozuldu")
        return real(transcript, metadata, projects)

    c._summarize_fn = _fail_first
    c.start_recording(title="Bir")
    c.stop_and_process()
    c.start_recording(title="Iki")
    last = c.stop_and_process()
    pipeline.gate.set()
    last.join(10)
    assert pipeline.order == ["Iki"]
    assert c.state == PipelineState.IDLE and c.processing_count == 0


def test_the_new_recorder_opens_only_after_the_old_one_closed(tmp_path):
    p = _Pipeline(tmp_path, stop_delay=0.3)
    p.gate.set()
    c = p.controller
    c.start_recording(title="Bir")
    c.stop_and_process()
    assert c.start_recording(title="Iki")
    assert p.events == ["open", "closed", "open"]
    c.stop_and_process().join(10)


def test_files_in_the_queue_are_not_reported_as_orphans(pipeline):
    c = pipeline.controller
    daemon = MeetingDaemon(c.cfg, controller=c)
    c.start_recording(title="Bir")
    c.stop_and_process()
    c._recorder_released.wait(5)
    c.start_recording(title="Iki")
    assert len(c.busy_recording_paths) == 2
    assert daemon.scan_unprocessed_recordings() == []


def test_a_call_that_begins_during_processing_is_recorded(pipeline):
    c = pipeline.controller
    c.cfg.recorder.auto_detect_calls = True
    c.cfg.recorder.auto_start_calls = True
    c.cfg.recorder.call_detect_seconds = 0
    daemon = MeetingDaemon(c.cfg, controller=c)
    c.start_recording(title="Bir")
    c.stop_and_process()
    assert daemon.call_watch_once(apps=["Zoom.exe"]) == "baslatildi"
    assert c.state == PipelineState.RECORDING


def test_the_sweep_leaves_the_running_recordings_side_files_alone(tmp_path):
    live = tmp_path / "canli.cikis2.wav"
    left = tmp_path / "eski.cikis2.wav"
    for f in (live, left):
        f.write_bytes(b"0" * 44)
    assert discard_empty_side_files(tmp_path, in_use=[tmp_path / "canli.wav"]) == [left]
    assert live.exists()


# --- live meter -------------------------------------------------------------


def _recorder_with(chunks: list[tuple[float, int]]) -> WindowsWASAPIRecorder:
    """A recorder that heard constant-amplitude chunks, given as (seconds ago, amplitude)."""
    rec = WindowsWASAPIRecorder()
    rec._sys_names = ["hoparlor"]
    rec._sys_peaks = [[0, 0, 0]]
    now = time.monotonic()
    n = 1600
    rec._recent["mic"] = deque((now - ago, amp, amp * amp * n, n) for ago, amp in chunks)
    peak = max(a for _, a in chunks)
    rec._peak_mic = [peak, sum(a * a * n for _, a in chunks), n * len(chunks)]
    return rec


def test_the_live_level_follows_the_moment_and_not_the_whole_recording():
    loud_then_quiet = channel_meters(_recorder_with([(60, 16000)] * 50 + [(0.1, 100)]))["mic"]
    assert loud_then_quiet["rms_db"] > -10
    assert loud_then_quiet["live_rms_db"] < -45

    quiet_then_loud = channel_meters(_recorder_with([(60, 100)] * 50 + [(0.1, 16000)]))["mic"]
    assert quiet_then_loud["live_rms_db"] > -10


def test_a_channel_that_stops_delivering_falls_to_nothing():
    """Loopback sends no frames while nothing plays; the bar must not hang there."""
    m = channel_meters(_recorder_with([(5, 16000)] * 10))["mic"]
    assert m["live_rms_db"] is None and m["live_peak_db"] is None
    assert m["rms_db"] is not None


def test_the_capture_loop_feeds_the_live_window():
    rec = WindowsWASAPIRecorder()

    class _Stream:
        calls = 0

        def read(self, frames, **_k):
            self.calls += 1
            if self.calls == 3:
                rec._stop_event.set()
            return (8000).to_bytes(2, "little", signed=True) * frames

        def stop_stream(self):
            pass

        close = stop_stream

    import queue

    rec._read_loop(_Stream(), 1600, 1, 16000, queue.Queue(), rec._peak_mic, name="mic")
    rec._stop_event.clear()
    assert rec.live_levels["mic"][0] == 8000


def test_a_silent_channel_does_not_break_the_panels_json():
    """json.dumps writes -inf as -Infinity, and the browser refuses the reply."""
    rec = WindowsWASAPIRecorder()
    rec._sys_names, rec._sys_peaks = ["hoparlor"], [[0, 0, 0]]
    rec._peak_mic = [0, 0, 1600]
    json.dumps(channel_meters(rec), allow_nan=False)


# --- panel ------------------------------------------------------------------


@pytest.fixture
def panel(pipeline, tmp_path):
    server = WebUIServer(pipeline.controller, config_path=tmp_path / "config.toml", port=0)
    url = server.start()
    with httpx.Client(base_url=url, timeout=10.0, headers={"X-CSRF-Token": server.csrf_token}) as client:
        yield server, client
    pipeline.gate.set()
    server.stop()


def test_the_panel_can_toggle_a_new_recording_during_processing(pipeline, panel):
    _server, client = panel
    actions = [client.post("/api/recording/toggle", json={}).json()["action"] for _ in range(3)]
    assert actions == ["started", "stopped", "started"]
    status = client.get("/api/status").json()
    assert status["state"] == "recording" and status["processing_count"] == 1
    assert len(status["busy_recordings"]) == 2
    assert client.post("/api/recording/start", json={}).status_code == 409


def test_every_answer_names_the_run_the_page_was_served_by(panel, tmp_path):
    server, client = panel
    page_id = re.search(r'const INSTANCE_ID = "([^"]+)"', client.get("/classic").text).group(1)
    assert f'instance: "{page_id}"' in client.get("/").text
    assert page_id == client.get("/api/status").json()["instance_id"]
    assert page_id == client.get("/api/levels").json()["instance_id"]
    other = WebUIServer(server.controller, config_path=tmp_path / "b.toml", port=0)
    assert other.instance_id != page_id
    # The name is readable without a token, so it must not be the token.
    assert server.csrf_token not in client.get("/api/status").text


def test_the_history_finds_transcripts_in_the_data_directory(pipeline, panel):
    server, _client = panel
    server.recordings_dir.mkdir(parents=True, exist_ok=True)
    wav = server.recordings_dir / "toplanti.wav"
    wav.write_bytes(b"R" * 2048)
    assert server.list_recordings()[0]["has_transcript"] is False
    datastore.write_transcript(wav, "metin", pipeline.controller.cfg.resolve_data_dir())
    assert server.list_recordings()[0]["has_transcript"] is True


# --- stopping ---------------------------------------------------------------


class _LoopbackStream:
    """Delivers the given frame counts, then nothing, like an idle output."""

    def __init__(self, arrivals: list[int]) -> None:
        self.arrivals = arrivals

    def get_read_available(self) -> int:
        return self.arrivals[0] if self.arrivals else 0

    def read(self, frames, **_k) -> bytes:
        if not self.arrivals:
            time.sleep(30)  # what a blocking read does while nothing plays
        self.arrivals[0] -= frames
        if self.arrivals[0] == 0:
            self.arrivals.pop(0)
        return b"\x01\x00" * frames


def test_stopping_does_not_wait_for_sound_on_an_idle_output():
    rec = WindowsWASAPIRecorder()
    threading.Timer(0.1, rec._stop_event.set).start()
    began = time.monotonic()
    assert rec._read_chunk(_LoopbackStream([]), 1600) is None
    assert time.monotonic() - began < 2


def test_chunks_keep_their_size_however_the_audio_arrives():
    """The writer pairs mic and system chunk by chunk, so the size is a contract."""
    rec = WindowsWASAPIRecorder()
    stream = _LoopbackStream([700, 700, 1800])
    assert [len(rec._read_chunk(stream, 1600)) for _ in range(2)] == [3200, 3200]


def test_a_cancelled_recording_is_deleted_and_never_summarised(pipeline):
    c = pipeline.controller
    assert c.cancel_recording() is None, "kayit yokken iptal bir sey yapti"
    assert c.start_recording(title="Yanlis")
    c.set_live_notes("silinecek not")
    path = c.busy_recording_paths[0]
    side = path.with_name(f"{path.stem}.cikis2{path.suffix}")
    side.write_bytes(b"")
    assert path.exists()
    data_dir = c.cfg.resolve_data_dir()
    before = {p for p in data_dir.rglob("*") if p.is_file() and path.stem in p.name}
    assert len(before) >= 3, before

    c.cancel_recording().join(10)
    assert c.state == PipelineState.IDLE
    assert not path.exists() and not side.exists()
    assert [p for p in before if p.exists()] == [], "iptalden sonra kayda ait dosya kaldi"
    assert c.processing_count == 0 and c.live_notes == ""
    pipeline.gate.set()
    assert pipeline.order == [] and c.last_error is None
    # The microphone was let go: the next meeting can start.
    assert c.start_recording(title="Dogru")
    c.stop_and_process().join(10)
    assert pipeline.order == ["Dogru"] and pipeline.notes["Dogru"] == ""


def test_cancelling_leaves_the_meeting_still_being_processed_alone(pipeline):
    c = pipeline.controller
    assert c.start_recording(title="Bir")
    first = c.stop_and_process()
    assert c.start_recording(title="Yanlis")
    c.cancel_recording().join(10)
    assert c.state == PipelineState.PROCESSING and c.processing_count == 1
    pipeline.gate.set()
    first.join(10)
    assert c.state == PipelineState.IDLE and pipeline.order == ["Bir"]


def test_the_panel_can_cancel_a_recording_and_only_a_recording(pipeline, panel):
    _server, client = panel
    assert client.post("/api/recording/cancel", json={}).status_code == 409
    assert client.post("/api/recording/start", json={"title": "Yanlis"}).status_code == 200
    path = pipeline.controller.busy_recording_paths[0]
    assert client.post("/api/recording/cancel", json={}).json() == {"ok": True}
    for _ in range(100):
        if not path.exists():
            break
        time.sleep(0.05)
    assert not path.exists()
    status = client.get("/api/status").json()
    assert status["state"] == "idle" and status["processing_count"] == 0
