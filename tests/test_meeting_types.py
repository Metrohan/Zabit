"""Meeting types: the question, the wait, the folder, and the log of choices."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from zabit import datastore, meeting_types
from zabit.config import AppConfig, GeneralConfig, VaultConfig
from zabit.controller import PipelineController, PipelineState
from zabit.models import MeetingMetadata, Segment, SummaryResult
from zabit.summarizer import build_summary_prompt


class _Quiet:
    def __init__(self):
        self.said = []

    def info(self, title, message):
        self.said.append((title, message))


class _Recorder:
    def __init__(self, target: Path):
        self.target = target

    def start(self, out_path: Path):
        self.target = out_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"RIFF")

        class _Session:
            backend = "fake"

        return _Session()

    def stop(self) -> Path:
        return self.target


def _controller(tmp_path, *, ask=True, suggest=None, seen=None):
    vault = tmp_path / "vault"
    (vault / "Projects" / "alpha").mkdir(parents=True, exist_ok=True)
    cfg = AppConfig(
        general=GeneralConfig(language="tr", data_dir=str(tmp_path / "data"), ask_meeting_type=ask, surface_when_ready="notification"),
        vault=VaultConfig(path=vault, auto_sync=False),
    )
    seen = seen if seen is not None else []

    def summarize(transcript, metadata, projects, kind):
        seen.append(kind)
        return SummaryResult(project="alpha", summary_markdown=f"## Ozet\n- {kind}", provider_used="fake")

    ctrl = PipelineController(
        cfg,
        notifier=_Quiet(),
        recorder_factory=lambda _c: _Recorder(tmp_path / "x.wav"),
        transcribe_fn=lambda *_a: [Segment(0.0, 1.0, "merhaba", "Me")],
        summarize_typed_fn=summarize,
        suggest_type_fn=suggest or (lambda _t, _m: {"type": "training", "confidence": 0.8}),
    )
    return ctrl, cfg, seen


def _wait(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.02)
    return False


def _folder(cfg):
    folders = [p for p in (cfg.vault.path / "Projects" / "alpha" / "Meetings").iterdir() if p.is_dir()]
    assert len(folders) == 1
    return folders[0]


def test_nothing_is_summarised_until_a_type_is_chosen(tmp_path):
    ctrl, cfg, seen = _controller(tmp_path)
    called = []
    ctrl.on_attention = lambda: called.append(1)
    ctrl.start_recording(title="Deneme")
    recording = ctrl.active_recording_path.name
    ctrl.stop_and_process(background=True)

    assert _wait(lambda: ctrl.awaiting_type)
    question = ctrl.type_questions[0]
    assert question["asking"] and question["recording"] == recording
    assert question["suggestion"] == {"type": "training", "confidence": 0.8, "source": "model"}
    assert _wait(lambda: called == [1])  # the window is called a moment after the question is up
    time.sleep(0.3)
    assert seen == [] and ctrl.state == PipelineState.PROCESSING
    assert not (cfg.vault.path / "Projects" / "alpha" / "Meetings").exists()

    assert ctrl.set_meeting_types(["presentation", "training"], recording)
    assert _wait(lambda: ctrl.state == PipelineState.IDLE)
    assert seen == ["presentation", "training"]
    names = sorted(p.name for p in _folder(cfg).iterdir())
    assert names == ["egitim.md", "tanitim.md", "transkript.md"]
    note = (_folder(cfg) / "tanitim.md").read_text(encoding="utf-8")
    assert "meeting_type: presentation" in note and "merhaba" not in note
    assert f"[[{_folder(cfg).name}/transkript|" in note
    assert "merhaba" in (_folder(cfg) / "transkript.md").read_text(encoding="utf-8")

    row = json.loads((Path(cfg.general.data_dir) / meeting_types.LABELS_FILE).read_text(encoding="utf-8"))
    assert row["suggested"] == "training" and row["chosen"] == ["presentation", "training"]
    record = datastore.meeting_record(Path(cfg.general.data_dir) / "recordings" / recording, Path(cfg.general.data_dir))
    assert "awaiting_type" not in record and record["types"] == ["presentation", "training"]


def test_a_type_picked_while_recording_is_not_asked_again(tmp_path):
    asked = []
    ctrl, cfg, seen = _controller(tmp_path, suggest=lambda _t, _m: asked.append(1))
    ctrl.start_recording(title="Egitim")
    assert ctrl.set_meeting_types(["training"])
    assert ctrl.set_meeting_types(["status"])  # changed their mind before stopping
    ctrl.stop_and_process(background=False)
    assert seen == ["status"] and asked == []
    assert sorted(p.name for p in _folder(cfg).iterdir()) == ["durum-turu.md", "transkript.md"]


def test_a_type_can_be_picked_during_transcription(tmp_path):
    ctrl, cfg, seen = _controller(tmp_path)
    gate = threading.Event()
    ctrl._transcribe_fn = lambda *_a: (gate.wait(5), [Segment(0.0, 1.0, "merhaba", "Me")])[1]
    ctrl.start_recording(title="Uzun")
    recording = ctrl.active_recording_path.name
    ctrl.stop_and_process(background=True)
    assert _wait(lambda: ctrl.type_questions and not ctrl.type_questions[0]["asking"])
    assert ctrl.set_meeting_types(["review"], recording)
    gate.set()
    assert _wait(lambda: ctrl.state == PipelineState.IDLE)
    assert seen == ["review"] and not ctrl.awaiting_type


def test_not_a_meeting_writes_no_note(tmp_path):
    ctrl, cfg, seen = _controller(tmp_path)
    ctrl.start_recording(title="Ses denemesi")
    ctrl.set_meeting_types(["none"])
    ctrl.stop_and_process(background=False)
    assert seen == [] and ctrl.last_report is None and ctrl.last_error is None
    assert not (cfg.vault.path / "Projects" / "alpha" / "Meetings").exists()


def test_the_next_meeting_is_transcribed_while_the_first_waits_for_its_type(tmp_path):
    ctrl, cfg, seen = _controller(tmp_path)
    ctrl.start_recording(title="Bir")
    first = ctrl.active_recording_path.name
    ctrl.stop_and_process(background=True)
    assert _wait(lambda: ctrl.awaiting_type)
    time.sleep(1.1)  # recordings are named to the second
    ctrl.start_recording(title="Iki")
    ctrl.set_meeting_types(["work"])
    ctrl.stop_and_process(background=True)
    assert _wait(lambda: seen == ["work"])  # the second one is done, the first still asks
    assert ctrl.awaiting_type and ctrl.type_questions[0]["recording"] == first
    ctrl.set_meeting_types(["external"], first)
    assert _wait(lambda: ctrl.state == PipelineState.IDLE)
    assert seen == ["work", "external"]


def test_an_unanswered_question_is_asked_again_after_a_restart(tmp_path):
    ctrl, cfg, seen = _controller(tmp_path)
    ctrl.start_recording(title="Yarim")
    recording = ctrl.active_recording_path
    ctrl.stop_and_process(background=True)
    assert _wait(lambda: ctrl.awaiting_type)
    data_dir = Path(cfg.general.data_dir)
    assert datastore.recordings_awaiting_type(data_dir) == [recording]

    asked = []
    again, cfg2, seen2 = _controller(tmp_path, suggest=lambda _t, _m: asked.append(1))
    assert again.resume_type_questions() == 1
    assert _wait(lambda: again.awaiting_type)
    # The guess made before the restart is offered; the model is not asked twice.
    assert again.type_questions[0]["suggestion"]["type"] == "training" and asked == []
    again.set_meeting_types(["training"], recording.name)
    assert _wait(lambda: again.state == PipelineState.IDLE)
    assert seen2 == ["training"] and datastore.recordings_awaiting_type(data_dir) == []


def test_summarising_again_keeps_a_note_edited_by_hand(tmp_path):
    ctrl, cfg, seen = _controller(tmp_path)
    ctrl.start_recording(title="Tekrar")
    recording = ctrl.active_recording_path
    ctrl.set_meeting_types(["training"])
    ctrl.stop_and_process(background=False)
    folder = _folder(cfg)

    ctrl.reprocess_recording(recording, background=False, types=["training", "work"])
    assert sorted(p.name for p in folder.iterdir()) == ["egitim.md", "is-toplantisi.md", "transkript.md"]

    (folder / "egitim.md").write_text("elle yazdim", encoding="utf-8")
    ctrl.reprocess_recording(recording, background=False, types=["training"])
    assert (folder / "egitim.md").read_text(encoding="utf-8") == "elle yazdim"
    assert (folder / "egitim-2.md").exists()
    queue = cfg.vault.path / cfg.vault.approval_queue
    assert not queue.exists()  # the fake summariser hands out no tasks


def test_with_the_setting_off_a_meeting_is_one_note_and_nobody_is_asked(tmp_path):
    ctrl, cfg, seen = _controller(tmp_path, ask=False)
    ctrl._summarize_fn = lambda *_a: SummaryResult(project="alpha", summary_markdown="## Ozet", provider_used="fake")
    ctrl.start_recording(title="Eski duzen")
    assert ctrl.type_questions == []
    ctrl.stop_and_process(background=False)
    notes = list((cfg.vault.path / "Projects" / "alpha" / "Meetings").iterdir())
    assert len(notes) == 1 and notes[0].is_file() and seen == []


def test_each_type_asks_for_its_own_sections():
    meta = MeetingMetadata(title="T", date="2026-12-30")
    plain = build_summary_prompt("x", meta, language="tr")
    assert build_summary_prompt("x", meta, language="tr", meeting_type="work") == plain
    training = build_summary_prompt("x", meta, language="tr", meeting_type="training")
    assert "## Konu Başlıkları" in training and "## Alınan Kararlar" not in training
    status = build_summary_prompt("x", meta, language="en", meeting_type="status", self_name="Ada")
    assert "## What Matters to Ada" in status and "MEETING_JSON_START" in status
    for kind in meeting_types.TYPES.values():
        assert len(kind.sections_tr) == len(kind.sections_en)


def test_the_guess_is_read_from_whatever_the_model_wraps_it_in():
    assert meeting_types.parse_type_answer('Tabii:\n```json\n{"type": "Training", "confidence": 0.91}\n```') == {
        "type": "training",
        "confidence": 0.91,
    }
    assert meeting_types.parse_type_answer('{"type": "party", "confidence": 1}') is None
    assert meeting_types.parse_type_answer("bilmiyorum") is None
    assert meeting_types.clean_types(["none", "WORK", "work", "x"]) == ["work"]
    long = "a" * 20000 + "b" * 20000 + "c" * 20000
    cut = meeting_types.excerpt(long)
    assert len(cut) < 20000 and cut.startswith("a") and "b" in cut and cut.endswith("c")


def test_labels_are_counted_once_per_recording_and_say_when_there_are_enough(tmp_path):
    for i in range(3):
        meeting_types.log_label(tmp_path, recording="a.wav", title="A", suggestion=None, chosen=["work"])
    meeting_types.log_label(tmp_path, recording="a.wav", title="A", suggestion=None, chosen=["training"])
    counts = meeting_types.label_counts(tmp_path)
    assert counts["total"] == 1 and counts["per_type"]["training"] == 1 and counts["per_type"]["work"] == 0
    assert counts["ready"] is False
    for kind in meeting_types.TYPES:
        for i in range(15):
            meeting_types.log_label(tmp_path, recording=f"{kind}-{i}.wav", title="", suggestion=None, chosen=[kind])
    assert meeting_types.label_counts(tmp_path)["ready"] is True


def test_a_kind_added_by_hand_is_summarised_under_its_own_sections(tmp_path):
    ctrl, cfg, seen = _controller(tmp_path)
    data = Path(cfg.general.data_dir)
    key = meeting_types.save_type(
        data, key=None, name="Beyin fırtınası", about="Fikirlerin serbestçe atıldığı oturum.",
        sections=[["Fikirler", "Her fikir bir madde."], ["## Seçilenler", ""], ["", "başlıksız bölüm atılır"]],
    )
    try:
        assert key == "beyin-firtinasi" and list(meeting_types.TYPES)[-2:] == [key, "none"]
        prompt = build_summary_prompt("x", MeetingMetadata(title="t", date="2026-12-30"), language="tr", meeting_type=key)
        assert "## Fikirler" in prompt and "## Seçilenler" in prompt and "## Alınan Kararlar" not in prompt
        assert "beyin-firtinasi: Beyin fırtınası. Fikirlerin" in meeting_types.build_type_prompt("x", "t", language="tr")

        ctrl.start_recording(title="Deneme")
        assert ctrl.set_meeting_types([key])
        ctrl.stop_and_process(background=False)
        assert seen == [key] and (_folder(cfg) / "beyin-firtinasi.md").is_file()

        # A shipped kind takes new sections and gives them back.
        meeting_types.save_type(data, key="training", name="Eğitim", about="", sections=[["Tek Bölüm", "x"]])
        assert meeting_types.TYPES["training"].changed and len(meeting_types.TYPES["training"].sections_tr) == 1
        assert meeting_types.TYPES["training"].about_tr.startswith("Birinin")  # an empty text keeps the shipped one
        meeting_types.remove_type(data, "training")
        assert len(meeting_types.TYPES["training"].sections_tr) == 4

        # What was saved is there again for the next run, and goes when deleted.
        meeting_types.load_catalog(None)
        assert key not in meeting_types.TYPES
        PipelineController(cfg, notifier=_Quiet())
        assert key in meeting_types.TYPES
        meeting_types.remove_type(data, key)
        assert key not in meeting_types.TYPES and meeting_types.clean_types([key, "work"]) == ["work"]
        with pytest.raises(ValueError):
            meeting_types.save_type(data, key="none", name="x", about="", sections=[])
    finally:
        meeting_types.load_catalog(None)


def test_the_choice_can_change_until_the_note_is_written(tmp_path):
    seen, hold, started = [], threading.Event(), threading.Event()
    ctrl, cfg, _ = _controller(tmp_path, seen=seen)

    def slow(transcript, metadata, projects, kind):
        seen.append(kind)
        started.set()
        assert hold.wait(5)
        return SummaryResult(project="alpha", summary_markdown=f"## Ozet\n- {kind}", provider_used="fake")

    ctrl._summarize_typed_fn = slow
    ctrl.start_recording(title="Deneme")
    recording = ctrl.active_recording_path.name
    assert ctrl.set_meeting_types(["presentation"])
    ctrl.stop_and_process(background=True)
    assert started.wait(5)
    assert ctrl.type_choices == [{"recording": recording, "title": "Deneme", "types": ["presentation"], "stage": "summarizing"}]

    # The wrong kind was confirmed: the right one is picked while the first summary is still being made.
    assert ctrl.set_meeting_types(["training", "review"], recording)
    hold.set()
    assert _wait(lambda: ctrl.state == PipelineState.IDLE)
    assert seen == ["presentation", "training", "review"]
    assert sorted(p.name for p in _folder(cfg).iterdir()) == ["egitim.md", "inceleme.md", "transkript.md"]
    record = datastore.meeting_record(Path(cfg.general.data_dir) / "recordings" / recording, Path(cfg.general.data_dir))
    assert record["types"] == ["training", "review"]
    assert meeting_types.label_counts(Path(cfg.general.data_dir))["per_type"]["presentation"] == 0
    assert not ctrl.set_meeting_types(["work"], recording)  # written: closed
