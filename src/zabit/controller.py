"""Thread-safe state machine coordinating recording, Whisper, LLM summarization, and vault output."""

from __future__ import annotations

import threading
from datetime import date
from enum import Enum
from pathlib import Path
from typing import Callable

from zabit.calendar_watcher import CalendarEvent
from zabit.config import AppConfig, ResolvedWhisper, default_data_dir
from zabit.models import MeetingMetadata, Segment, SummaryResult
from zabit.notifier import DesktopNotifier, Notifier
from zabit.privacy import check_recorder_allowed
from zabit.recorders import Recorder, create_recorder, default_recording_path
from zabit.retention import cleanup_old_recordings
from zabit.summarizer import summarize_with_fallback
from zabit.transcribers import create_transcriber, format_transcript, transcribe_audio
from zabit.vault_writer import WriteReport, list_vault_projects, write_to_vault


class PipelineState(str, Enum):
    IDLE = "idle"
    RECORDING = "recording"
    PROCESSING = "processing"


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
    ) -> None:
        self.cfg = cfg
        self.notifier: Notifier = notifier or DesktopNotifier()
        self._recorder_factory = recorder_factory or (lambda c: create_recorder(c.recorder))
        self._transcribe_fn = transcribe_fn or self._default_transcribe
        self._summarize_fn = summarize_fn or self._default_summarize
        self._on_state_change = on_state_change

        self._lock = threading.Lock()
        self._state = PipelineState.IDLE
        self._processing_stage = ""  # "" | "transcribing" | "summarizing" | "writing"
        self._recorder: Recorder | None = None
        self._active_event: CalendarEvent | None = None
        self._active_metadata: MeetingMetadata | None = None
        self._live_notes = ""
        self._last_report: WriteReport | None = None
        self._last_summary_markdown = ""
        self._last_meeting_title = ""
        self._last_error: str | None = None
        self._end_prompted = False

    @property
    def state(self) -> PipelineState:
        with self._lock:
            return self._state

    @property
    def processing_stage(self) -> str:
        with self._lock:
            return self._processing_stage

    @property
    def live_notes(self) -> str:
        with self._lock:
            return self._live_notes

    def set_live_notes(self, text: str) -> None:
        with self._lock:
            self._live_notes = text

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
    def last_error(self) -> str | None:
        with self._lock:
            return self._last_error

    def _set_state(self, new_state: PipelineState) -> None:
        self._state = new_state
        if self._on_state_change:
            try:
                self._on_state_change(new_state)
            except Exception:
                pass

    def _default_transcribe(
        self,
        resolved: ResolvedWhisper,
        audio_path: Path,
        language: str,
        self_name: str,
    ) -> list[Segment]:
        transcriber = create_transcriber(resolved)
        return transcribe_audio(
            transcriber,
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
        """Start recording if currently idle. Returns True if started."""
        with self._lock:
            if self._state != PipelineState.IDLE:
                return False

            check_recorder_allowed(self.cfg)
            rec = self._recorder_factory(self.cfg)
            meeting_title = (event.title if event else title) or "Manuel Toplantı"
            out_path = default_recording_path(meeting_title, ext=".wav")
            session = rec.start(out_path)

            self._recorder = rec
            self._active_event = event
            self._active_metadata = MeetingMetadata(
                title=meeting_title,
                date=(event.start.date().isoformat() if event else date.today().isoformat()),
                attendees=list(event.attendees) if event else [],
                description=event.description if event else "",
            )
            self._end_prompted = False
            self._last_error = None
            self._live_notes = ""
            self._processing_stage = ""
            self._set_state(PipelineState.RECORDING)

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
            metadata.user_notes = self._live_notes.strip()
            self._recorder = None
            self._active_event = None
            self._active_metadata = None
            self._processing_stage = "transcribing"
            self._set_state(PipelineState.PROCESSING)

        def _worker() -> None:
            try:
                audio_path = rec.stop()
                resolved = self.cfg.resolve_whisper()
                segments = self._transcribe_fn(
                    resolved,
                    audio_path,
                    self.cfg.general.language,
                    self.cfg.general.self_name,
                )
                transcript = format_transcript(segments)
                if not transcript.strip():
                    raise RuntimeError("Transkript boş çıktı; ses kaydı konuşma içermiyor olabilir.")

                # Cache raw transcript right next to the audio file so Whisper never has to re-run
                transcript_cache = audio_path.with_suffix(audio_path.suffix + ".transcript.txt")
                try:
                    transcript_cache.write_text(transcript, encoding="utf-8")
                except OSError:
                    pass

                with self._lock:
                    self._processing_stage = "summarizing"
                known_projects = list_vault_projects(self.cfg.vault)
                summary = self._summarize_fn(transcript, metadata, known_projects)

                with self._lock:
                    self._processing_stage = "writing"
                report = write_to_vault(
                    self.cfg.vault,
                    metadata,
                    summary,
                    transcript,
                    language=self.cfg.general.language,
                    do_sync=False if self.cfg.is_offline else None,
                )

                cleanup_old_recordings(
                    default_data_dir() / "recordings",
                    self.cfg.recorder.retention_days,
                )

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
            except Exception as exc:
                with self._lock:
                    self._last_error = str(exc)
                self.notifier.info("İşleme Hatası", str(exc)[:200])
            finally:
                with self._lock:
                    self._processing_stage = ""
                    self._live_notes = ""
                    self._set_state(PipelineState.IDLE)

        if background:
            thread = threading.Thread(target=_worker, daemon=True)
            thread.start()
            return thread

        _worker()
        return None

    def reprocess_recording(
        self,
        audio_path: Path,
        *,
        title: str | None = None,
        background: bool = True,
    ) -> threading.Thread | None:
        """Re-process an existing recording (reuses cached .transcript.txt when available)."""
        with self._lock:
            if self._state != PipelineState.IDLE:
                return None
            self._set_state(PipelineState.PROCESSING)

        metadata = MeetingMetadata(
            title=title or audio_path.stem,
            date=date.today().isoformat(),
        )

        def _worker() -> None:
            try:
                transcript_cache = audio_path.with_suffix(audio_path.suffix + ".transcript.txt")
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
                    if transcript.strip():
                        try:
                            transcript_cache.write_text(transcript, encoding="utf-8")
                        except OSError:
                            pass

                if not transcript.strip():
                    raise RuntimeError("Transkript boş çıktı.")

                known_projects = list_vault_projects(self.cfg.vault)
                summary = self._summarize_fn(transcript, metadata, known_projects)
                report = write_to_vault(
                    self.cfg.vault,
                    metadata,
                    summary,
                    transcript,
                    language=self.cfg.general.language,
                    do_sync=False if self.cfg.is_offline else None,
                )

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
            except Exception as exc:
                with self._lock:
                    self._last_error = str(exc)
                self.notifier.info("İşleme Hatası", str(exc)[:200])
            finally:
                with self._lock:
                    self._set_state(PipelineState.IDLE)

        if background:
            thread = threading.Thread(target=_worker, daemon=True)
            thread.start()
            return thread

        _worker()
        return None
