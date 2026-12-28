"""Text nobody said, notes written twice, and recordings that left no trace."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pytest

from zabit import datastore
from zabit.cli import main
from zabit.config import AppConfig, GeneralConfig
from zabit.controller import PipelineController
from zabit.models import ActionItem, MeetingMetadata, Segment, SummaryResult
from zabit.recorders.base import RecordingSession
from zabit.transcribers import base
from zabit.transcribers.base import drop_invented_segments
from zabit.web_ui import WebUIServer


def _segs(*texts: str) -> list[Segment]:
    return [Segment(start=float(i), end=i + 1.0, text=t) for i, t in enumerate(texts)]


def _texts(segments: list[Segment]) -> list[str]:
    return [s.text for s in segments]


# --- invented text ----------------------------------------------------------


@pytest.mark.parametrize(
    "line", ["İzlediğiniz için teşekkür ederim.", "Altyazı M.K.", "Thanks for watching!"]
)
def test_subtitle_closings_are_dropped(line):
    assert _texts(drop_invented_segments(_segs("Merhaba.", line))) == ["Merhaba."]


def test_the_same_words_inside_a_sentence_are_kept():
    lines = ["Teşekkür ederim.", "Sunumu izlediğiniz için teşekkür ederim, sorulara geçelim."]
    assert _texts(drop_invented_segments(_segs(*lines))) == lines


def test_a_loop_keeps_one_line_and_a_real_double_yes_stays():
    assert _texts(drop_invented_segments(_segs("Tamam.", *["Evet."] * 30))) == ["Tamam.", "Evet."]
    assert _texts(drop_invented_segments(_segs("Evet.", "Evet."))) == ["Evet.", "Evet."]


@pytest.mark.parametrize("channels", [1, 2])
def test_both_layouts_are_filtered(tmp_path, monkeypatch, channels):
    class _Whisper:
        def transcribe_file(self, _path, language="tr"):
            return _segs("Karar verildi.", "Altyazı M.K.")

    ses = tmp_path / "a.wav"
    ses.write_bytes(b"x")
    monkeypatch.setattr(base, "probe_audio_channels", lambda _p: channels)
    monkeypatch.setattr(base, "find_tool", lambda _n: "ffmpeg")
    monkeypatch.setattr(base, "extract_mono_channel", lambda _a, _c, out: out)
    sonuc = base.transcribe_audio(_Whisper(), ses)
    assert _texts(sonuc) == ["Karar verildi."] * channels


def test_words_over_digital_silence_are_dropped_and_quiet_speech_is_not(tmp_path, monkeypatch):
    np = pytest.importorskip("numpy")
    from zabit.transcribers import local_whisper

    ses = np.zeros(16000 * 3, dtype=np.float32)
    ses[16000:32000] = 0.003 * np.sin(np.arange(16000) * 0.17)  # about -53 dBFS
    ses[32000:] = 0.00002  # what a gated headset sends, about -94 dBFS

    class _Model:
        def transcribe(self, *_a, **_k):
            return _segs("Evet.", "Alçak sesle.", "Evet."), None

    t = local_whisper.LocalWhisperTranscriber()
    t._model = _Model()
    monkeypatch.setattr(local_whisper, "load_audio_float32_16k", lambda _p: ses)
    assert _texts(t.transcribe_file(tmp_path / "a.wav")) == ["Alçak sesle."]


# --- summarising again ------------------------------------------------------


class _Quiet:
    def info(self, *_a) -> None:
        pass


class _Recorder:
    is_recording = True

    def start(self, output_path: Path) -> RecordingSession:
        self.path = output_path
        self.path.write_bytes(b"R" * 4096)
        return RecordingSession(self.path, "fake", datetime.now(), 2)

    def stop(self) -> Path:
        return self.path


def _controller(tmp_path: Path, seen: list[MeetingMetadata] | None = None) -> PipelineController:
    cfg = AppConfig(general=GeneralConfig(data_dir=str(tmp_path / "data")))
    cfg.general.surface_when_ready = "notification"
    cfg.vault.path = tmp_path / "vault"
    turn = iter(range(1, 99))

    def summarize(_transcript, metadata, _projects):
        n = next(turn)
        if seen is not None:
            seen.append(metadata)
        return SummaryResult(
            project="inbox",
            summary_markdown=f"özet {n}",
            my_tasks=[ActionItem(title=f"iş, {n}. ifade", owner="Me")],
        )

    return PipelineController(
        cfg,
        notifier=_Quiet(),
        recorder_factory=lambda _c: _Recorder(),
        transcribe_fn=lambda *_a: _segs("Karar verildi."),
        summarize_fn=summarize,
    )


def _notes(tmp_path: Path) -> list[Path]:
    kuyruk = AppConfig().vault.approval_queue.rsplit("/", 1)[-1]
    return sorted(p for p in (tmp_path / "vault").rglob("*.md") if p.name != kuyruk)


def _record(c: PipelineController) -> Path:
    assert c.start_recording(title="Kütüphane Toplantısı")
    c.set_live_notes("toner alınacak")
    ses = c.active_recording_path
    c.stop_and_process(background=False)
    assert c.last_error is None
    return ses


def test_summarising_again_updates_the_note_instead_of_adding_one(tmp_path):
    seen: list[MeetingMetadata] = []
    c = _controller(tmp_path, seen)
    ses = _record(c)
    ilk = _notes(tmp_path)
    c.reprocess_recording(ses, background=False)

    assert _notes(tmp_path) == ilk and len(ilk) == 1
    metin = ilk[0].read_text(encoding="utf-8")
    assert "özet 2" in metin and "title: Kütüphane Toplantısı" in metin
    assert "toner alınacak" in seen[1].user_notes, "live notes must survive a rewrite"
    kuyruk = (tmp_path / "vault" / c.cfg.vault.approval_queue).read_text(encoding="utf-8")
    assert kuyruk.count("- [ ]") == 1, "the same meeting's tasks were queued twice"


def test_live_notes_survive_a_summary_that_failed(tmp_path):
    c = _controller(tmp_path)

    def broken(*_a):
        raise RuntimeError("kota doldu")

    c._summarize_fn = broken
    c.start_recording(title="Kota")
    c.set_live_notes("toner alınacak")
    ses = c.active_recording_path
    c.stop_and_process(background=False)
    assert "toner alınacak" in datastore.load_meeting(ses, tmp_path / "data").user_notes


def test_a_note_edited_by_hand_is_never_overwritten(tmp_path):
    c = _controller(tmp_path)
    ses = _record(c)
    [ilk] = _notes(tmp_path)
    ilk.write_text("elle düzeltildi", encoding="utf-8")
    c.reprocess_recording(ses, background=False)
    assert ilk.read_text(encoding="utf-8") == "elle düzeltildi"
    assert len(_notes(tmp_path)) == 2


def test_title_is_on_disk_before_the_recording_ends(tmp_path):
    """A daemon that dies mid-meeting leaves the audio and this file, nothing else."""
    c = _controller(tmp_path)
    c.start_recording(title="Yarım Kalan Görüşme")
    kayit = datastore.load_meeting(c.active_recording_path, tmp_path / "data")
    assert (kayit.title, kayit.date) == ("Yarım Kalan Görüşme", date.today().isoformat())


def test_older_recordings_take_title_and_date_from_the_file_name(tmp_path):
    k = datastore.load_meeting(Path("2026-12-16_13-24-44-call-chrome-exe.wav"), tmp_path)
    assert (k.title, k.date) == ("Call chrome exe", "2026-12-16")
    assert datastore.load_meeting(Path("ses.wav"), tmp_path).title == "ses"


def test_recovering_from_the_command_line_uses_the_saved_title(tmp_path):
    data = tmp_path / "data"
    ses = data / "recordings" / "2026-12-20_10-00-00-yarim.wav"
    ses.parent.mkdir(parents=True)
    ses.write_bytes(b"R" * 4096)
    datastore.save_meeting(ses, MeetingMetadata(title="Yarım Kalan", date="2026-12-20"), data)
    datastore.write_transcript(ses, "[00:00] Me: Karar verildi.", data)
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        f'[general]\ndata_dir = "{data.as_posix()}"\noffline = true\n'
        f'[vault]\npath = "{(tmp_path / "vault").as_posix()}"\n',
        encoding="utf-8",
    )
    for _ in range(2):
        assert main(["--config", str(cfg), "process", str(ses)]) == 0
    assert [p.name for p in _notes(tmp_path)] == ["2026-12-20-yarim-kalan.md"]


# --- traces and leftovers ---------------------------------------------------


def test_every_recording_is_logged_whoever_started_it(tmp_path):
    c = _controller(tmp_path)
    _record(c)
    log = datastore.log_path(tmp_path / "data").read_text(encoding="utf-8")
    assert "kayit basladi: Kütüphane Toplantısı" in log
    assert "kayit durdu: Kütüphane Toplantısı" in log


def test_a_failed_job_is_logged(tmp_path):
    c = _controller(tmp_path)
    c._transcribe_fn = lambda *_a: []
    c.start_recording(title="Sessiz")
    c.stop_and_process(background=False)
    log = datastore.log_path(tmp_path / "data").read_text(encoding="utf-8")
    assert "isleme hatasi: Sessiz" in log


def test_empty_side_files_are_not_listed_as_recordings(tmp_path):
    c = _controller(tmp_path)
    kayitlar = tmp_path / "data" / "recordings"
    kayitlar.mkdir(parents=True)
    for ad, boyut in (("a.wav", 4096), ("a.cikis2.wav", 44), ("a.cikis3.wav", 0), ("a.cikis4.wav", 4096)):
        (kayitlar / ad).write_bytes(b"R" * boyut)
    server = WebUIServer(c, port=0)
    assert {r["filename"] for r in server.list_recordings()} == {"a.wav", "a.cikis4.wav"}
