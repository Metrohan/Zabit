"""Local transcription runs in a child process that gives its memory back."""

import os
import signal
import subprocess
import sys
import textwrap
import time
import wave
from pathlib import Path

import pytest

from zabit._tools import find_tool
from zabit.config import AppConfig
from zabit.controller import PipelineController
from zabit.models import Segment
from zabit.transcribers import worker

FAKE = '''
import os, sys, time
from types import SimpleNamespace as S
class WhisperModel:
    def __init__(self, *a, **k): pass
    def transcribe(self, audio, language=None, vad_filter=True):
        how = os.environ.get("FAKE_WHISPER", "")
        if how == "error": raise RuntimeError("model yüklenemedi: ığüşöç")
        if how == "crash": print("native ses", file=sys.stderr, flush=True); os._exit(9)
        if how == "hang": open(os.environ["FAKE_PID"], "w").write(str(os.getpid())); time.sleep(60)
        return [S(start=0.0, end=0.5, text=f" Şöyle dedi {language} {os.getpid()} ")], None
'''


@pytest.fixture
def setup(tmp_path, monkeypatch):
    pytest.importorskip("numpy")
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "faster_whisper.py").write_text(FAKE, encoding="utf-8")
    source = Path(worker.__file__).parents[2]
    monkeypatch.setenv("PYTHONPATH", f"{tmp_path / 'lib'}{';' if sys.platform == 'win32' else ':'}{source}")
    audio = tmp_path / "ses kaydı.wav"
    with wave.open(str(audio), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x20" * 16000)
    cfg = AppConfig()
    cfg.general.data_dir = str(tmp_path / "data")
    cfg.whisper.backend = "local"
    cfg.whisper.profile = "cpu-fast"
    return cfg, audio


def _run(cfg, audio):
    ctrl = PipelineController(cfg)
    resolved = cfg.resolve_whisper()
    return ctrl._transcribe_fn(resolved, audio, "tr", "Emre")


def test_the_text_comes_from_another_process(setup):
    got = _run(*setup)
    assert len(got) == 1 and isinstance(got[0], Segment)
    said, pid = got[0].text.rsplit(" ", 1)
    assert said == "Şöyle dedi tr" and int(pid) != os.getpid()


def test_it_works_without_a_console_and_with_two_channels(setup, monkeypatch):
    """The daemon runs under pythonw, where touching the standard handles broke
    every ffmpeg call with "The handle is invalid"."""
    if not find_tool("ffmpeg"):
        pytest.skip("ffmpeg yok")
    cfg, audio = setup
    windowless = Path(sys.executable).with_name("pythonw.exe")
    if windowless.exists():
        monkeypatch.setattr(sys, "executable", str(windowless))
    with wave.open(str(audio), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x20\x00\x20" * 16000)
    assert sorted(s.speaker for s in _run(cfg, audio)) == ["Emre", "Other"]


def test_an_error_arrives_as_it_was_said(setup, monkeypatch):
    monkeypatch.setenv("FAKE_WHISPER", "error")
    with pytest.raises(RuntimeError, match="^model yüklenemedi: ığüşöç$"):
        _run(*setup)


def test_a_crash_is_reported_and_does_not_take_zabit_down(setup, monkeypatch):
    monkeypatch.setenv("FAKE_WHISPER", "crash")
    with pytest.raises(RuntimeError, match=r"kod 9\).*native ses"):
        _run(*setup)


def test_the_child_leaves_when_zabit_is_killed(setup, monkeypatch, tmp_path):
    _cfg, audio = setup
    pid_file = tmp_path / "pid"
    monkeypatch.setenv("FAKE_WHISPER", "hang")
    monkeypatch.setenv("FAKE_PID", str(pid_file))
    parent = subprocess.Popen(
        [sys.executable, "-c", textwrap.dedent(f"""
            import os
            from pathlib import Path
            Path({str(tmp_path / "parent")!r}).write_text(str(os.getpid()))
            from zabit.config import AppConfig
            from zabit.transcribers.worker import transcribe_in_worker
            cfg = AppConfig(); cfg.whisper.backend = "local"; cfg.whisper.profile = "cpu-fast"
            transcribe_in_worker(cfg.resolve_whisper(), Path({str(audio)!r}), "tr", "x")
        """)]
    )
    deadline = time.monotonic() + 15
    while not (pid_file.exists() and pid_file.read_text()) and time.monotonic() < deadline:
        time.sleep(0.05)
    child = int(pid_file.read_text())
    # Only the process that asked, not its tree: the child has to notice. Its own
    # id, because a venv's python.exe on Windows is a launcher above it.
    os.kill(int((tmp_path / "parent").read_text()), signal.SIGTERM)
    parent.wait(5)
    while _alive(child) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _alive(child)


def _alive(pid):
    if sys.platform == "win32":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, check=False)
        return str(pid) in out.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True
