"""Thread-safe state machine coordinating recording, Whisper, LLM summarization, and vault output."""

from __future__ import annotations

import os
import platform
import queue
import shutil
import threading
import time
from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from pathlib import Path
from typing import Callable

from zabit import _proc
from zabit.calendar_watcher import CalendarEvent
from zabit.config import AppConfig, ResolvedWhisper, default_data_dir
from zabit.models import MeetingMetadata, Segment, SummaryResult
from zabit.notifier import DesktopNotifier, Notifier
from zabit.privacy import check_recorder_allowed
from zabit.recorders.gaps import parse_gap
from zabit.recorders import (
    Recorder,
    create_recorder,
    default_recording_path,
    channel_meters,
    describe_channel_levels,
)
from zabit import datastore
from zabit.retention import cleanup_old_recordings, discard_empty_side_files
from zabit.meeting_types import NONE, build_type_prompt, clean_types, load_catalog, log_label, parse_type_answer
from zabit.summarizer import ask_llm, summarize_with_fallback
from zabit.transcribers import create_transcriber, format_transcript, transcribe_audio
from zabit.transcribers.worker import transcribe_in_worker
from zabit.vault_writer import WriteReport, list_vault_projects, write_meeting_folder, write_to_vault

# Two meetings may now reach the vault at the same moment (one was waiting for
# its type); they share the task queue file.
_VAULT_LOCK = threading.Lock()


def open_document(path: Path) -> bool:
    """Open a file with the desktop's default application.

    Kept as one module-level function on purpose: it is the only place in the
    package that puts a window on the user's screen, so it is also the only
    thing a test has to replace. The first version called os.startfile straight
    from the controller and the test suite opened its own temporary note in the
    editor -- twelve editor processes for one green run.
    """
    try:
        if platform.system().lower() == "windows":
            os.startfile(str(path))  # noqa: S606 - our own note, our own path
            return True
        opener = shutil.which("xdg-open")
        if not opener:
            return False
        _proc.popen([opener, str(path)])
        return True
    except Exception as exc:  # pragma: no cover - desktop integration path
        print(f"[zabit] Dosya acilamadi ({path}): {exc}")
        return False


class PipelineState(str, Enum):
    IDLE = "idle"
    RECORDING = "recording"
    PROCESSING = "processing"


@dataclass(eq=False)
class _Job:
    """One recording on its way to a note.

    `previous` chains the jobs: each waits for the one before it, so notes come
    out in the order the meetings ended and two Whisper models never sit on the
    GPU together.
    """

    audio_path: Path | None
    previous: threading.Event | None
    done: threading.Event = field(default_factory=threading.Event)
    stage: str = ""
    title: str = ""
    # Set once the transcription is over, whatever came of it. With meeting
    # types on, the next job waits for this and not for `done`: a job may then
    # wait for a person to say what kind of meeting it was, and the next
    # meeting must not sit untranscribed behind that question.
    heavy_done: threading.Event = field(default_factory=threading.Event)
    types: list[str] = field(default_factory=list)
    chosen: threading.Event = field(default_factory=threading.Event)
    suggestion: dict | None = None


class PipelineController:
    """Manages active recording session and background transcription/summarization."""

    def __init__(
        self,
        cfg: AppConfig,
        *,
        notifier: Notifier | None = None,
        recorder_factory: Callable[[AppConfig], Recorder] | None = None,
        transcribe_fn: Callable[[ResolvedWhisper, Path, str, str], list[Segment]] | None = None,
        summarize_fn: Callable[[str, MeetingMetadata, list[str]], SummaryResult] | None = None,
        on_state_change: Callable[[PipelineState], None] | None = None,
        summarize_typed_fn: Callable[[str, MeetingMetadata, list[str], str], SummaryResult] | None = None,
        suggest_type_fn: Callable[[str, MeetingMetadata], dict | None] | None = None,
    ) -> None:
        self.cfg = cfg
        self.notifier: Notifier = notifier or DesktopNotifier()
        self._recorder_factory = recorder_factory or (lambda c: create_recorder(c.recorder))
        self._transcribe_fn = transcribe_fn or self._default_transcribe
        self._summarize_fn = summarize_fn or self._default_summarize
        # A summariser handed in without a typed one writes every type itself.
        self._summarize_typed_fn = summarize_typed_fn or (
            (lambda t, m, p, _kind: summarize_fn(t, m, p)) if summarize_fn else self._default_summarize_typed
        )
        self._suggest_type_fn = suggest_type_fn or self._default_suggest_type
        self._on_state_change = on_state_change
        # Called when a person has to answer (which kind of meeting was this):
        # whoever owns a window brings it forward.
        self.on_attention: Callable[[], None] | None = None
        # The person's own kinds and rewritten templates live beside the recordings.
        load_catalog(self.cfg.resolve_data_dir())
        self._active_types: list[str] = []

        self._lock = threading.Lock()
        self._state = PipelineState.IDLE
        # Recordings being turned into notes, oldest first. Separate from the
        # recorder on purpose: a meeting that starts while the last one is
        # still being summarised must not be lost to it.
        self._jobs: list[_Job] = []
        # Cleared while a recorder is closing its audio streams. Opening a new
        # one in that window is two PortAudio engines tearing at each other,
        # the shape that corrupted the heap on 10 Dec.
        self._recorder_released = threading.Event()
        self._recorder_released.set()
        self._recorder: Recorder | None = None
        self._active_event: CalendarEvent | None = None
        self._active_metadata: MeetingMetadata | None = None
        self._live_notes = ""
        self._last_report: WriteReport | None = None
        self._last_summary_markdown = ""
        self._last_meeting_title = ""
        self._last_error: str | None = None
        self._last_error_audio: Path | None = None
        self._last_error_title = ""
        self._marks: list[dict] = []
        self._mark_id = 0
        # Gaps of the running recording. None: this recorder does not measure them.
        self._recording_gaps: list[dict] | None = None
        self._last_channel_levels: str = ""
        self._end_prompted = False
        self._health_warned = False
        self._recording_started_at: float | None = None
        self._active_recording_path: Path | None = None
        self._reminded_minutes = 0
        # State-change listeners run on their own thread. The tray listener
        # touches pystray, and on Windows that call waits for the tray's own
        # event loop: called inline it froze the caller, and the caller was
        # holding `self._lock`, so `state` and the whole panel froze with it.
        # Measured on 28 Dec: with the tray on, POST /api/recording/toggle timed
        # out after 5,8 s and GET /api/status stopped answering; the same daemon
        # with --no-tray answered in 2,6 s.
        self._state_events: queue.Queue[PipelineState] = queue.Queue()
        self._state_notifier: threading.Thread | None = None

    def _ensure_state_notifier(self) -> None:
        if self._state_notifier is not None and self._state_notifier.is_alive():
            return
        self._state_notifier = threading.Thread(
            target=self._state_notify_loop, name="zabit-state-notify", daemon=True
        )
        self._state_notifier.start()

    def _state_notify_loop(self) -> None:
        while True:
            new_state = self._state_events.get()
            listener = self._on_state_change
            if listener is None:
                continue
            try:
                listener(new_state)
            except Exception:
                pass

    def drain_state_events(self, timeout: float = 2.0) -> None:
        """Wait until queued state notifications have been delivered (tests)."""
        deadline = time.monotonic() + timeout
        while not self._state_events.empty() and time.monotonic() < deadline:
            time.sleep(0.01)

    @property
    def state(self) -> PipelineState:
        with self._lock:
            return self._state

    @property
    def processing_stage(self) -> str:
        """Stage of the oldest job: "" | "transcribing" | "summarizing" | "writing"."""
        with self._lock:
            return self._jobs[0].stage if self._jobs else ""

    @property
    def processing_count(self) -> int:
        """Recordings still being processed, also while another one records."""
        with self._lock:
            return len(self._jobs)

    @property
    def busy_recording_paths(self) -> list[Path]:
        """Every WAV this pipeline holds: the live one and those in the queue."""
        with self._lock:
            yollar = [j.audio_path for j in self._jobs if j.audio_path is not None]
            if self._state == PipelineState.RECORDING and self._active_recording_path:
                yollar.append(self._active_recording_path)
            return yollar

    @property
    def live_notes(self) -> str:
        with self._lock:
            return self._live_notes

    def set_live_notes(self, text: str) -> None:
        with self._lock:
            self._live_notes = text

    @property
    def marks(self) -> list[dict]:
        """Moments marked in the running recording: {"id", "at", "label"}."""
        with self._lock:
            return [dict(m) for m in self._marks]

    def add_mark(self, label: str = "") -> dict | None:
        """Mark this second of the recording. None when nothing is recording."""
        with self._lock:
            if self._state != PipelineState.RECORDING or self._recording_started_at is None:
                return None
            self._mark_id += 1
            mark = {
                "id": self._mark_id,
                "at": int(time.monotonic() - self._recording_started_at),
                "label": label.strip()[:200],
            }
            self._marks.append(mark)
            return dict(mark)

    def rename_mark(self, mark_id: int, label: str) -> bool:
        with self._lock:
            for m in self._marks:
                if m["id"] == mark_id:
                    m["label"] = label.strip()[:200]
                    return True
            return False

    def remove_mark(self, mark_id: int) -> bool:
        with self._lock:
            kalan = [m for m in self._marks if m["id"] != mark_id]
            silindi = len(kalan) != len(self._marks)
            self._marks = kalan
            return silindi

    def _marks_as_notes(self, marks: list[dict]) -> str:
        """The marks in the words of the live notes, which the summary weighs."""
        if not marks:
            return ""
        baslik = "Marked moments:" if self.cfg.general.language == "en" else "İşaretlenen anlar:"
        satirlar = [
            f"- [{m['at'] // 3600:02d}:{m['at'] // 60 % 60:02d}:{m['at'] % 60:02d}] {m['label']}".rstrip()
            for m in marks
        ]
        return "\n".join([baslik, *satirlar])

    @property
    def recording_gaps(self) -> list[dict] | None:
        with self._lock:
            return None if self._recording_gaps is None else [dict(g) for g in self._recording_gaps]

    @property
    def recording_title(self) -> str:
        with self._lock:
            return self._active_metadata.title if self._active_metadata else ""

    @property
    def output_fallback(self) -> dict | None:
        """The pinned output was missing and another one is being recorded: {"wanted", "used"}."""
        with self._lock:
            rec = self._recorder if self._state == PipelineState.RECORDING else None
        if rec is None or not getattr(rec, "loopback_fallback", None):
            return None
        return {
            "wanted": str(getattr(rec, "loopback_hint", "") or ""),
            "used": str(getattr(rec, "selected_loopback", "") or ""),
        }

    @property
    def recording_problem(self) -> dict | None:
        """What is wrong with the running recording: {"text", "active"}.

        `active` is false once a lost arm has come back. The recorder keeps
        reporting that one until the end because the note has to say it, but a
        panel that kept shouting would hide the next real loss.
        """
        with self._lock:
            rec = self._recorder if self._state == PipelineState.RECORDING else None
        text = getattr(rec, "health_problem", None) if rec is not None else None
        if not text:
            return None
        return {"text": str(text), "active": "kurtarildi" not in str(text)}

    @property
    def processing_title(self) -> str:
        with self._lock:
            return self._jobs[0].title if self._jobs else ""

    @property
    def last_error_recording(self) -> tuple[Path | None, str]:
        """The recording behind `last_error`, and its title."""
        with self._lock:
            return self._last_error_audio, self._last_error_title

    def dismiss_error(self) -> None:
        with self._lock:
            self._last_error = None
            self._last_error_audio = None
            self._last_error_title = ""

    def _fail(self, exc: Exception, audio_path: Path | None, title: str) -> None:
        with self._lock:
            self._last_error = str(exc)
            self._last_error_audio = audio_path
            self._last_error_title = title

    @property
    def last_summary_markdown(self) -> str:
        with self._lock:
            return self._last_summary_markdown

    @property
    def last_share_text(self) -> str:
        """Plain WhatsApp/Slack-ready summary text without frontmatter or raw transcript."""
        with self._lock:
            md = self._last_summary_markdown.strip()
            title = self._last_meeting_title.strip()
        if not md:
            return ""
        clean = md.replace("## ", "*").replace("### ", "• ")
        # Close bold headings nicely for WhatsApp/Slack
        lines: list[str] = [f"*{title}*", ""] if title else []
        for line in clean.splitlines():
            if line.startswith("*") and not line.endswith("*"):
                lines.append(f"{line}*")
            else:
                lines.append(line)
        return "\n".join(lines).strip()

    @property
    def active_event(self) -> CalendarEvent | None:
        with self._lock:
            return self._active_event

    @property
    def last_report(self) -> WriteReport | None:
        with self._lock:
            return self._last_report

    @property
    def active_recording_path(self) -> Path | None:
        """The WAV this pipeline is recording into, or still summarising from.

        The orphan scan needs it. Measured on 28 Dec: `zb durum` reported the
        meeting being recorded at that moment as "1 unprocessed recording",
        because a recording in progress has no transcript yet by definition.
        Freshness cannot stand in for this: NTFS writes the modified timestamp
        lazily, and the live file's stamp was eleven minutes behind.
        """
        with self._lock:
            if self._state == PipelineState.RECORDING:
                return self._active_recording_path
            return self._jobs[0].audio_path if self._jobs else None

    @property
    def channel_meters(self) -> dict[str, dict[str, float | bool]]:
        """Live per-channel numbers while recording; empty otherwise."""
        with self._lock:
            durum = self._state
            kaydedici = self._recorder
        if durum != PipelineState.RECORDING or kaydedici is None:
            return {}
        # Outside the lock, like last_channel_levels: this touches the recorder.
        try:
            return channel_meters(kaydedici)
        except Exception:
            return {}

    @property
    def last_channel_levels(self) -> str:
        """Channel levels: live while recording, otherwise the last recording's.

        Reported live because that is when the answer is worth something. The
        recorder has kept running peaks all along, but they only left the
        process at stop(): on 10 Dec half of an 83-minute meeting was lost to a
        channel nobody could see, and on 28 Dec a live meeting recorded its own
        side at -60 dBFS with nothing saying so until it ended.
        """
        with self._lock:
            durum = self._state
            kaydedici = self._recorder
            son = self._last_channel_levels
        # Read outside the lock: this touches the recorder, and the tray
        # deadlock was exactly a foreign call made while holding it.
        if durum == PipelineState.RECORDING and kaydedici is not None:
            try:
                canli = describe_channel_levels(kaydedici)
            except Exception:
                canli = ""
            if canli:
                return canli
        return son

    @property
    def last_error(self) -> str | None:
        with self._lock:
            return self._last_error

    def _set_state(self, new_state: PipelineState) -> None:
        self._state = new_state
        if self._on_state_change is None:
            return
        # Never call the listener inline: this runs under `self._lock`.
        self._ensure_state_notifier()
        self._state_events.put(new_state)

    def _add_job(self, audio_path: Path | None, stage: str, title: str = "") -> _Job:
        """Queue a job behind the ones already running. Call with the lock held."""
        last = self._jobs[-1] if self._jobs else None
        job = _Job(
            audio_path=audio_path,
            previous=(last.heavy_done if self._typed else last.done) if last else None,
            stage=stage,
            title=title,
        )
        self._jobs.append(job)
        return job

    @property
    def _typed(self) -> bool:
        """Meeting types are asked for and each meeting gets a folder."""
        return bool(self.cfg.general.ask_meeting_type) and not self.cfg.is_offline

    # --- meeting types ---------------------------------------------------------

    @property
    def recording_types(self) -> list[str]:
        with self._lock:
            return list(self._active_types)

    @property
    def type_questions(self) -> list[dict]:
        """Recordings on their way to a note whose type nobody has chosen yet.

        `asking` is true once the transcript is ready and only the answer is
        missing; before that the choice is welcome but nothing waits for it.
        """
        if not self._typed:
            return []
        with self._lock:
            return [
                {
                    "recording": j.audio_path.name if j.audio_path else "",
                    "title": j.title,
                    "asking": j.stage == "asking",
                    "suggestion": dict(j.suggestion) if j.suggestion else None,
                }
                for j in self._jobs
                if not j.chosen.is_set() and j.stage in ("transcribing", "asking") and j.audio_path
            ]

    @property
    def type_choices(self) -> list[dict]:
        """Recordings whose type is chosen but whose note is not written yet: the choice can still change."""
        if not self._typed:
            return []
        with self._lock:
            return [
                {"recording": j.audio_path.name, "title": j.title, "types": list(j.types), "stage": j.stage}
                for j in self._jobs
                if j.chosen.is_set() and j.stage in ("transcribing", "summarizing") and j.audio_path
            ]

    @property
    def awaiting_type(self) -> bool:
        """A finished transcript is waiting for someone to say what the meeting was."""
        with self._lock:
            return any(j.stage == "asking" and not j.chosen.is_set() for j in self._jobs)

    def set_meeting_types(self, types: list[str], recording: str | None = None) -> bool:
        """Choose the type(s) of the running recording, or of one being processed.

        For the running recording the choice can be changed until it stops, and
        an empty one takes it back. For a recording being processed it can be
        changed until its note is being written: a summary already made for a
        kind that is still wanted is kept, one no longer wanted is thrown away.
        """
        types = clean_types(types)
        with self._lock:
            live = self._active_recording_path.name if self._active_recording_path else None
            if self._state == PipelineState.RECORDING and recording in (None, "", live):
                self._active_types = types
                return True
            if not types:
                return False
            for job in self._jobs:
                if job.audio_path and job.audio_path.name == recording:
                    if job.chosen.is_set() and job.stage not in ("transcribing", "summarizing"):
                        return False
                    job.types = types
                    job.chosen.set()
                    return True
        return False

    def _default_summarize_typed(
        self,
        transcript: str,
        metadata: MeetingMetadata,
        known_projects: list[str],
        meeting_type: str,
    ) -> SummaryResult:
        return summarize_with_fallback(
            transcript,
            metadata,
            self.cfg.claude,
            self_name=self.cfg.general.self_name,
            known_projects=known_projects,
            language=self.cfg.general.language,
            avoid_em_dash=self.cfg.vault.avoid_em_dash,
            offline=self.cfg.is_offline,
            meeting_type=meeting_type,
        )

    def _default_suggest_type(self, transcript: str, metadata: MeetingMetadata) -> dict | None:
        prompt = build_type_prompt(transcript, metadata.title, language=self.cfg.general.language)
        return parse_type_answer(ask_llm(prompt, self.cfg.claude, small=True))

    def _settle_types(
        self, job: _Job, audio_path: Path, metadata: MeetingMetadata, transcript: str
    ) -> list[str]:
        """The type(s) to summarise this meeting as; waits for a person when none was chosen."""
        data_dir = self.cfg.resolve_data_dir()
        if not job.chosen.is_set():
            record = datastore.meeting_record(audio_path, data_dir)
            before = clean_types(record.get("types"))
            suggestion = record.get("suggestion") if isinstance(record.get("suggestion"), dict) else None
            if before:  # summarised before: offer what it was then
                suggestion = {"type": before[0], "types": before, "confidence": 1.0, "source": "previous"}
            elif suggestion is None:
                try:
                    suggestion = self._suggest_type_fn(transcript, metadata)
                except Exception as exc:  # the question is asked either way
                    self._log(f"tur onerisi alinamadi: {metadata.title}: {exc}")
                if suggestion:
                    suggestion = {**suggestion, "source": "model"}
            # On disk before the question shows: Zabit may be closed before the
            # answer comes, and the next start has to ask again instead of
            # forgetting the meeting.
            datastore.update_meeting_record(
                audio_path, data_dir, awaiting_type=True, audio=str(audio_path), suggestion=suggestion
            )
            with self._lock:
                job.suggestion = suggestion
                if not job.chosen.is_set():
                    job.stage = "asking"
            if not job.chosen.is_set():
                self._log(f"tur soruluyor: {metadata.title} (oneri: {(suggestion or {}).get('type')})")
                self.notifier.info("Toplantı türü?", f"'{metadata.title}' özetlenmeden önce türünü seç.")
                if self.on_attention is not None:
                    try:
                        self.on_attention()
                    except Exception:
                        pass
            job.chosen.wait()
        with self._lock:
            types = list(job.types)
            suggestion = job.suggestion
        datastore.update_meeting_record(audio_path, data_dir, awaiting_type=None, types=types)
        log_label(data_dir, recording=audio_path.name, title=metadata.title, suggestion=suggestion, chosen=types)
        self._log(f"tur secildi: {metadata.title}: {', '.join(types)}")
        return types

    def resume_type_questions(self) -> int:
        """Ask again about recordings whose type was still unanswered when Zabit last closed."""
        if not self._typed:
            return 0
        data_dir = self.cfg.resolve_data_dir()
        asked = 0
        for audio_path in datastore.recordings_awaiting_type(data_dir):
            if datastore.transcript_path(audio_path, data_dir).exists():
                if self.reprocess_recording(audio_path, background=True, queue=True) is not None:
                    asked += 1
        return asked

    def _log(self, line: str) -> None:
        datastore.append_log(self.cfg.resolve_data_dir(), line)

    def _finish_job(self, job: _Job) -> None:
        with self._lock:
            self._jobs.remove(job)
            # A recording that started meanwhile owns the state.
            if self._state != PipelineState.RECORDING and not self._jobs:
                self._set_state(PipelineState.IDLE)
        job.heavy_done.set()
        job.done.set()

    def _default_transcribe(
        self,
        resolved: ResolvedWhisper,
        audio_path: Path,
        language: str,
        self_name: str,
    ) -> list[Segment]:
        if resolved.backend == "local":
            return transcribe_in_worker(resolved, audio_path, language, self_name)
        return transcribe_audio(
            create_transcriber(resolved),
            audio_path,
            language=language,
            dual_channel=resolved.dual_channel,
            self_name=self_name,
        )

    def _default_summarize(
        self,
        transcript: str,
        metadata: MeetingMetadata,
        known_projects: list[str],
    ) -> SummaryResult:
        return summarize_with_fallback(
            transcript,
            metadata,
            self.cfg.claude,
            self_name=self.cfg.general.self_name,
            known_projects=known_projects,
            language=self.cfg.general.language,
            avoid_em_dash=self.cfg.vault.avoid_em_dash,
            offline=self.cfg.is_offline,
        )

    def switch_recorder_backend(self, backend: str) -> None:
        if backend not in ("native", "obs"):
            raise ValueError(f"Geçersiz kayıt motoru: {backend}")
        with self._lock:
            self.cfg.recorder.backend = backend

    def switch_whisper_profile(self, profile: str) -> None:
        with self._lock:
            self.cfg.whisper.profile = profile

    def switch_whisper_backend(self, backend: str) -> None:
        if backend not in ("local", "api"):
            raise ValueError(f"Geçersiz Whisper backend: {backend}")
        with self._lock:
            self.cfg.whisper.backend = backend

    def start_recording(
        self,
        *,
        event: CalendarEvent | None = None,
        title: str | None = None,
    ) -> bool:
        """Start recording unless one is running. Returns True if started.

        A previous recording may still be processing: that is not a reason to
        miss the next meeting. Measured on 28 Dec: an 88-minute recording took
        seven minutes to become a note, and nothing could be recorded meanwhile.
        """
        if not self._recorder_released.wait(timeout=15.0):
            raise RuntimeError("Önceki kaydın ses aygıtları hâlâ kapanıyor; birkaç saniye sonra tekrar dene.")
        with self._lock:
            # Checked again under the lock: another stop may have begun between
            # the wait and here.
            if self._state == PipelineState.RECORDING or not self._recorder_released.is_set():
                return False

            check_recorder_allowed(self.cfg)
            rec = self._recorder_factory(self.cfg)
            meeting_title = (event.title if event else title) or "Manuel Toplantı"
            out_path = default_recording_path(
                meeting_title, ext=".wav", data_dir=self.cfg.resolve_data_dir()
            )
            session = rec.start(out_path)

            self._recorder = rec
            self._active_recording_path = out_path
            self._active_event = event
            self._active_metadata = MeetingMetadata(
                title=meeting_title,
                date=(event.start.date().isoformat() if event else date.today().isoformat()),
                attendees=list(event.attendees) if event else [],
                description=event.description if event else "",
            )
            self._end_prompted = False
            self._health_warned = False
            self._recording_started_at = time.monotonic()
            self._reminded_minutes = 0
            self._last_error = None
            self._live_notes = ""
            self._marks = []
            self._active_types = []
            self._recording_gaps = [] if getattr(rec, "gaps", None) is not None else None
            # Now and not at the end: a daemon that dies mid-meeting must leave
            # the title behind for whoever recovers the audio.
            datastore.save_meeting(out_path, self._active_metadata, self.cfg.resolve_data_dir())
            self._set_state(PipelineState.RECORDING)

        # Logged here because every way of starting ends up here. Logged by the
        # CLI only, a recording a call or the panel started left no trace.
        self._log(f"kayit basladi: {meeting_title} -> {out_path.name}")
        self.notifier.info("Kayıt Başladı", f"{meeting_title} ({session.backend})")
        return True

    def notify_if_meeting_ended(self, now_dt) -> bool:
        """Send a one-shot reminder if recording continues past calendar end time."""
        with self._lock:
            if self._state != PipelineState.RECORDING or self._active_event is None or self._end_prompted:
                return False
            if now_dt < self._active_event.end:
                return False
            self._end_prompted = True
            title = self._active_event.title

        self.notifier.info(
            "Toplantı Süresi Doldu",
            f"'{title}' bitti görünüyor. Sistem tepsisinden kaydı durdurup işleyebilirsin.",
        )
        return True

    def stop_and_process(self, *, background: bool = True) -> threading.Thread | None:
        """Stop active recording and process audio into the vault."""
        with self._lock:
            if self._state != PipelineState.RECORDING or self._recorder is None:
                return None
            rec = self._recorder
            metadata = self._active_metadata or MeetingMetadata(
                title="Toplantı",
                date=date.today().isoformat(),
            )
            marks, self._marks = self._marks, []
            gaps, self._recording_gaps = self._recording_gaps, None
            metadata.user_notes = "\n\n".join(
                p for p in (self._live_notes.strip(), self._marks_as_notes(marks)) if p
            )
            # Cleared here and not when the job ends: by then the notes may
            # belong to the next meeting.
            self._live_notes = ""
            self._recorder = None
            self._active_event = None
            self._active_metadata = None
            self._recorder_released.clear()
            job = self._add_job(self._active_recording_path, "transcribing", metadata.title)
            if self._active_types:
                job.types = list(self._active_types)
                job.chosen.set()
            self._active_types = []
            self._active_recording_path = None
            self._set_state(PipelineState.PROCESSING)

        self._log(f"kayit durdu: {metadata.title}")

        def _worker() -> None:
            try:
                # Before waiting for a turn: the microphone has to be let go of
                # now, whatever is still queued in front of this job.
                try:
                    audio_path = rec.stop()
                finally:
                    self._recorder_released.set()
                    self._log_gaps(rec, gaps)
                with self._lock:
                    job.audio_path = audio_path
                levels = describe_channel_levels(rec)
                with self._lock:
                    self._last_channel_levels = levels
                if levels and "[UYARI]" in levels:
                    # A silent channel is invisible in the file itself: same size,
                    # same duration, just missing one side of the meeting. Say it
                    # now, and put it in the note so the note explains itself.
                    self.notifier.info("Kayıt Uyarısı", levels.split("\n")[-1][:200])
                    metadata.user_notes = (
                        f"{metadata.user_notes}\n\n{levels}".strip()
                        if metadata.user_notes
                        else levels
                    )
                datastore.save_meeting(
                    audio_path, metadata, self.cfg.resolve_data_dir(), gaps=gaps, marks=marks
                )
                if job.previous is not None:
                    job.previous.wait()
                resolved = self.cfg.resolve_whisper()
                segments = self._transcribe_fn(
                    resolved,
                    audio_path,
                    self.cfg.general.language,
                    self.cfg.general.self_name,
                )
                transcript = format_transcript(segments)
                # The cache is written before the empty check, and for an empty
                # result too. Measured on 28 Dec: a recording of an empty room
                # transcribed to nothing, so no cache file was written, and the
                # orphan scan kept reporting it as "1 unprocessed recording"
                # forever; `zb kurtar` would transcribe it again and fail again.
                # A transcript that was produced and came out empty is a result,
                # not a missing step.
                # Empty on purpose when nothing was said: a placeholder line
                # would read as a real transcript on the next run.
                datastore.write_transcript(audio_path, transcript, self.cfg.resolve_data_dir())

                if not transcript.strip():
                    raise RuntimeError("Transkript boş çıktı; ses kaydı konuşma içermiyor olabilir.")

                job.heavy_done.set()
                self._summarize_and_write(job, audio_path, metadata, transcript, redo=False)
            except Exception as exc:
                self._fail(exc, job.audio_path, metadata.title)
                self._log(f"isleme hatasi: {metadata.title}: {exc}")
                self.notifier.info("İşleme Hatası", str(exc)[:200])
            finally:
                self._finish_job(job)

        if background:
            thread = threading.Thread(target=_worker, daemon=True)
            thread.start()
            return thread

        _worker()
        return None

    def _summarize_and_write(
        self,
        job: _Job,
        audio_path: Path,
        metadata: MeetingMetadata,
        transcript: str,
        *,
        redo: bool,
    ) -> None:
        """From a transcript to the note(s) in the vault. `redo`: this recording was summarised before."""
        data_dir = self.cfg.resolve_data_dir()
        typed = self._typed
        types = self._settle_types(job, audio_path, metadata, transcript) if typed else []

        def not_a_meeting() -> None:
            self._log(f"toplanti degil: {metadata.title}; not yazilmadi")
            self.notifier.info("Not Yazılmadı", f"'{metadata.title}' toplantı değil olarak işaretlendi.")
            with self._lock:
                self._last_error = None

        if types == [NONE]:
            not_a_meeting()
            return

        with self._lock:
            job.stage = "summarizing"
        known_projects = list_vault_projects(self.cfg.vault)
        do_sync = False if self.cfg.is_offline else None
        if typed:
            # The choice may still change while the summaries are written; the
            # loop ends only when every kind wanted *now* has its summary, and
            # that moment closes the choice.
            made: dict[str, SummaryResult] = {}
            while True:
                with self._lock:
                    wanted = list(job.types)
                    todo = [kind for kind in wanted if kind not in made and kind != NONE]
                    if not todo:
                        job.stage = "writing"
                        break
                made[todo[0]] = self._summarize_typed_fn(transcript, metadata, known_projects, todo[0])
            if wanted != types:
                datastore.update_meeting_record(audio_path, data_dir, types=wanted)
                log_label(
                    data_dir, recording=audio_path.name, title=metadata.title, suggestion=job.suggestion, chosen=wanted
                )
                self._log(f"tur degistirildi: {metadata.title}: {', '.join(wanted)}")
            if wanted == [NONE]:
                not_a_meeting()
                return
            summaries = [(kind, made[kind]) for kind in wanted]
            summary = summaries[0][1]
            folder, untouched = datastore.replaceable_folder(audio_path, data_dir) if redo else (None, {})
            with _VAULT_LOCK:
                report = write_meeting_folder(
                    self.cfg.vault,
                    metadata,
                    summaries,
                    transcript,
                    language=self.cfg.general.language,
                    do_sync=do_sync,
                    folder=folder,
                    untouched=untouched,
                )
            datastore.save_meeting(audio_path, metadata, data_dir, note_path=report.note_path)
            datastore.remember_folder(audio_path, data_dir, report.note_path.parent, report.notes)
        else:
            summaries = [("", self._summarize_fn(transcript, metadata, known_projects))]
            summary = summaries[0][1]
            with self._lock:
                job.stage = "writing"
            with _VAULT_LOCK:
                report = write_to_vault(
                    self.cfg.vault,
                    metadata,
                    summary,
                    transcript,
                    language=self.cfg.general.language,
                    do_sync=do_sync,
                    replace=datastore.replaceable_note(audio_path, data_dir) if redo else None,
                )
            datastore.save_meeting(audio_path, metadata, data_dir, note_path=report.note_path)
        # A dated copy next to the run's other artefacts: the vault is the
        # note's home, but a note moved, renamed or edited by hand can no
        # longer be compared against what was produced.
        notes = dict(report.notes)
        for kind, one in summaries:
            datastore.write_summary_copy(
                data_dir,
                title=f"{metadata.title}-{kind}" if kind else metadata.title,
                markdown=one.summary_markdown,
                note_path=notes.get(kind, report.note_path),
            )
        # Which meeting ended up in which note is the question the log is
        # asked weeks later, when the note has been renamed or moved.
        self._log(f"not yazildi: {metadata.title} -> {report.note_path}")

        if not redo:
            kayitlar = self.cfg.data_subdir(datastore.RECORDINGS)
            cleanup_old_recordings(kayitlar, self.cfg.recorder.retention_days)
            # Independent of retention_days: an empty extra-output file is
            # never worth keeping, not even for a day.
            discard_empty_side_files(kayitlar, in_use=self.busy_recording_paths)

        with self._lock:
            self._last_report = report
            self._last_summary_markdown = summary.summary_markdown
            self._last_meeting_title = f"{metadata.title} ({metadata.date})"
            self._last_error = None
        via = f" [{summary.provider_used}]" if summary.provider_used else ""
        self.notifier.info(
            "Toplantı Notu Hazır",
            f"{report.note_path.name}{via} (+{report.tasks_added} onay bekleyen görev)",
        )
        self.surface_note(report.note_path)

    def cancel_recording(self, *, background: bool = True) -> threading.Thread | None:
        """Stop the active recording and delete it: no transcript, no note.

        For the recording started by mistake. `stop_and_process` was the only
        way out of a recording, so a wrong start still cost a transcription and
        left a note (or an "empty transcript" error) behind. Returns None when
        nothing is being recorded.
        """
        with self._lock:
            if self._state != PipelineState.RECORDING or self._recorder is None:
                return None
            rec = self._recorder
            title = self._active_metadata.title if self._active_metadata else "Toplantı"
            path = self._active_recording_path
            self._marks = []
            self._recording_gaps = None
            self._live_notes = ""
            self._active_types = []
            self._recorder = None
            self._active_event = None
            self._active_metadata = None
            self._active_recording_path = None
            self._recorder_released.clear()
            # Jobs queued from earlier meetings keep running and own the state.
            self._set_state(PipelineState.PROCESSING if self._jobs else PipelineState.IDLE)

        def _worker() -> None:
            files: set[Path] = set()
            try:
                try:
                    files.add(Path(rec.stop()))
                finally:
                    self._recorder_released.set()
            except Exception as exc:  # the file is deleted either way
                self._log(f"iptal: kaydedici kapanirken hata: {exc}")
            if path is not None:
                files.add(Path(path))
            files.update(Path(p) for p in getattr(rec, "side_files", {}).values())
            # Extra-output files sit next to the main one as <stem>.cikisN.wav.
            for f in list(files):
                files.update(f.parent.glob(f"{f.stem}.cikis*{f.suffix}"))
            removed = 0
            for f in files:
                try:
                    f.unlink()
                    removed += 1
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    self._log(f"iptal: silinemedi {f.name}: {exc}")
            if path is not None:
                # The title and notes kept beside it describe a meeting that no longer exists.
                datastore.forget_meeting(Path(path), self.cfg.resolve_data_dir())
            self._log(f"kayit iptal edildi: {title} ({removed} dosya silindi)")

        if background:
            thread = threading.Thread(target=_worker, daemon=True)
            thread.start()
            return thread
        _worker()
        return None

    @property
    def recording_elapsed_minutes(self) -> float:
        """Minutes the current recording has been running; 0.0 when not recording."""
        with self._lock:
            if self._state != PipelineState.RECORDING or self._recording_started_at is None:
                return 0.0
            return (time.monotonic() - self._recording_started_at) / 60.0

    def mark_recording_reminder(self, minute: int) -> bool:
        """Record that the N-minute reminder went out; False if it already had."""
        with self._lock:
            if self._state != PipelineState.RECORDING or minute <= self._reminded_minutes:
                return False
            self._reminded_minutes = minute
            return True

    def _log_gaps(self, rec: Recorder, found: list[dict] | None = None) -> None:
        """Move what the recorder noticed about missing sound into the day's log."""
        gaps = getattr(rec, "gaps", None)
        for line in gaps.take() if gaps is not None else ():
            self._log(line)
            gap = parse_gap(line)
            if gap is not None and found is not None:
                with self._lock:
                    found.append(gap)

    def check_recording_health(self) -> str | None:
        """Warn once if the running recording has stopped reaching the file.

        The daemon polls this. Without it the only report of a dead capture arm
        arrives at stop() -- which, in an unattended recording, is exactly the
        moment the meeting is already over and gone.
        """
        with self._lock:
            if self._state != PipelineState.RECORDING or self._recorder is None:
                return None
            rec = self._recorder
            warned = self._health_warned
            gaps = self._recording_gaps
        self._log_gaps(rec, gaps)
        if warned:
            return None
        problem = getattr(rec, "health_problem", None)
        if not problem:
            return None
        with self._lock:
            self._health_warned = True
        self.notifier.info("Kayit Sorunu", str(problem)[:200])
        return str(problem)

    def surface_note(self, note_path: Path) -> bool:
        """Open the finished note in the default app, if configured to.

        A toast is gone in five seconds, and the point of the daemon is that the
        summary is waiting when the meeting ends -- not that a notification once
        said it existed. Opening is best effort: the note is already written and
        the tasks are already queued when this runs, so a failure here is
        printed and swallowed instead of being reported as a pipeline failure.
        """
        mode = (self.cfg.general.surface_when_ready or "note").strip().lower()
        if mode != "note":
            return False
        return open_document(note_path)

    def reprocess_recording(
        self,
        audio_path: Path,
        *,
        title: str | None = None,
        background: bool = True,
        types: list[str] | None = None,
        queue: bool = False,
    ) -> threading.Thread | None:
        """Re-process an existing recording (reuses cached .transcript.txt when available).

        `types` summarises it as these kinds without asking. `queue` lets it
        line up behind work under way instead of being refused.
        """
        with self._lock:
            if self._state != PipelineState.IDLE and not queue:
                return None
            if any(j.audio_path == audio_path for j in self._jobs):
                return None
            job = self._add_job(audio_path, "transcribing", title or "")
            chosen = clean_types(types)
            if chosen:
                job.types = chosen
                job.chosen.set()
            if self._state != PipelineState.RECORDING:
                self._set_state(PipelineState.PROCESSING)

        metadata = datastore.load_meeting(audio_path, self.cfg.resolve_data_dir())
        if title:
            metadata.title = title
        job.title = metadata.title

        def _worker() -> None:
            try:
                if job.previous is not None:
                    job.previous.wait()
                transcript_cache = datastore.transcript_path(audio_path, self.cfg.resolve_data_dir())
                if transcript_cache.exists():
                    transcript = transcript_cache.read_text(encoding="utf-8")
                else:
                    resolved = self.cfg.resolve_whisper()
                    segments = self._transcribe_fn(
                        resolved,
                        audio_path,
                        self.cfg.general.language,
                        self.cfg.general.self_name,
                    )
                    transcript = format_transcript(segments)
                    # Written for an empty result too, for the same reason as
                    # in stop_and_process: without it `zb kurtar` transcribes
                    # the same silent recording again on every run and the
                    # orphan scan never stops reporting it. The file stays
                    # empty on purpose: a placeholder line would come back as a
                    # non-empty transcript on the next run and be summarised.
                    datastore.write_transcript(
                        audio_path, transcript, self.cfg.resolve_data_dir()
                    )

                if not transcript.strip():
                    raise RuntimeError("Transkript boş çıktı.")

                job.heavy_done.set()
                self._summarize_and_write(job, audio_path, metadata, transcript, redo=True)
            except Exception as exc:
                self._fail(exc, audio_path, metadata.title)
                self._log(f"isleme hatasi: {metadata.title}: {exc}")
                self.notifier.info("İşleme Hatası", str(exc)[:200])
            finally:
                self._finish_job(job)

        if background:
            thread = threading.Thread(target=_worker, daemon=True)
            thread.start()
            return thread

        _worker()
        return None
