"""Tests for Windows-only runtime fixes: CUDA DLL discovery and console encoding."""

import io
import os
import pathlib

from zabit import _proc, cli
from zabit.transcribers import local_whisper

# Deliberately free of os.pathsep: a Windows-style "C:\\x" literal contains the POSIX
# separator, so splitting PATH on the Linux CI leg would tear it in two.
PRE_EXISTING_PATH = "/pre/existing"


def test_register_cuda_dll_dirs_is_noop_off_windows(monkeypatch):
    monkeypatch.setattr(local_whisper.sys, "platform", "linux")
    assert local_whisper._register_cuda_dll_dirs() == []


def test_register_cuda_dll_dirs_adds_wheel_bin_dirs_to_path(tmp_path, monkeypatch):
    site_dir = tmp_path / "site-packages"
    cublas_bin = site_dir / "nvidia" / "cublas" / "bin"
    cudnn_bin = site_dir / "nvidia" / "cudnn" / "bin"
    cublas_bin.mkdir(parents=True)
    cudnn_bin.mkdir(parents=True)
    (site_dir / "nvidia" / "no_bin_package").mkdir()

    monkeypatch.setattr(local_whisper.sys, "platform", "win32")
    monkeypatch.setattr(local_whisper.site, "getsitepackages", lambda: [str(site_dir)])
    monkeypatch.setenv("PATH", PRE_EXISTING_PATH)

    registered = local_whisper._register_cuda_dll_dirs()

    assert registered == [str(cublas_bin), str(cudnn_bin)]
    entries = os.environ["PATH"].split(os.pathsep)
    assert str(cublas_bin) in entries
    assert str(cudnn_bin) in entries
    assert PRE_EXISTING_PATH in entries, "existing PATH must be preserved"


def test_register_cuda_dll_dirs_does_not_duplicate_path_entries(tmp_path, monkeypatch):
    site_dir = tmp_path / "site-packages"
    cublas_bin = site_dir / "nvidia" / "cublas" / "bin"
    cublas_bin.mkdir(parents=True)

    monkeypatch.setattr(local_whisper.sys, "platform", "win32")
    monkeypatch.setattr(local_whisper.site, "getsitepackages", lambda: [str(site_dir)])
    monkeypatch.setenv("PATH", "")

    local_whisper._register_cuda_dll_dirs()
    local_whisper._register_cuda_dll_dirs()

    entries = os.environ["PATH"].split(os.pathsep)
    assert entries.count(str(cublas_bin)) == 1


def test_register_cuda_dll_dirs_ignores_missing_nvidia_tree(tmp_path, monkeypatch):
    monkeypatch.setattr(local_whisper.sys, "platform", "win32")
    monkeypatch.setattr(local_whisper.site, "getsitepackages", lambda: [str(tmp_path)])
    monkeypatch.setenv("PATH", PRE_EXISTING_PATH)

    assert local_whisper._register_cuda_dll_dirs() == []
    assert os.environ["PATH"] == PRE_EXISTING_PATH


def test_force_utf8_console_reconfigures_both_streams(monkeypatch):
    class FakeStream:
        def __init__(self):
            self.kwargs = None

        def reconfigure(self, **kwargs):
            self.kwargs = kwargs

    out, err = FakeStream(), FakeStream()
    monkeypatch.setattr(cli.sys, "stdout", out)
    monkeypatch.setattr(cli.sys, "stderr", err)

    cli._force_utf8_console()

    assert out.kwargs == {"encoding": "utf-8", "errors": "replace"}
    assert err.kwargs == {"encoding": "utf-8", "errors": "replace"}


def test_force_utf8_console_tolerates_streams_without_reconfigure(monkeypatch):
    monkeypatch.setattr(cli.sys, "stdout", object())
    monkeypatch.setattr(cli.sys, "stderr", object())

    cli._force_utf8_console()


def test_force_utf8_console_tolerates_reconfigure_failure(monkeypatch):
    class RefusingStream:
        def reconfigure(self, **kwargs):
            raise ValueError("underlying stream is detached")

    monkeypatch.setattr(cli.sys, "stdout", RefusingStream())
    monkeypatch.setattr(cli.sys, "stderr", RefusingStream())

    cli._force_utf8_console()


def test_force_utf8_console_lets_turkish_output_through_a_legacy_stream(monkeypatch):
    """The regression itself: this text is what crashed `zabit doctor` on cp1252."""
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
    monkeypatch.setattr(cli.sys, "stdout", stream)
    monkeypatch.setattr(cli.sys, "stderr", stream)

    cli._force_utf8_console()

    cli.sys.stdout.write("Config dosyası  : henüz yok -> init çalıştır\n")
    cli.sys.stdout.flush()

    assert "dosyası".encode("utf-8") in raw.getvalue()


def test_hidden_process_kwargs_suppresses_console_on_windows(monkeypatch):
    monkeypatch.setattr(_proc.sys, "platform", "win32")
    assert _proc.hidden_process_kwargs() == {"creationflags": _proc.CREATE_NO_WINDOW}


def test_hidden_process_kwargs_is_empty_off_windows(monkeypatch):
    monkeypatch.setattr(_proc.sys, "platform", "linux")
    assert _proc.hidden_process_kwargs() == {}


def test_proc_run_passes_the_flag_through(monkeypatch):
    seen: dict[str, object] = {}

    def fake_run(*args, **kwargs):
        seen.update(kwargs)
        return "ok"

    monkeypatch.setattr(_proc.sys, "platform", "win32")
    monkeypatch.setattr(_proc.subprocess, "run", fake_run)

    assert _proc.run(["nvidia-smi"], capture_output=True) == "ok"
    assert seen["creationflags"] == _proc.CREATE_NO_WINDOW
    assert seen["capture_output"] is True


def test_proc_run_lets_caller_override_creationflags(monkeypatch):
    """An explicit flag from the caller must win, not be silently replaced."""
    seen: dict[str, object] = {}

    def fake_run(*args, **kwargs):
        seen.update(kwargs)
        return "ok"

    monkeypatch.setattr(_proc.sys, "platform", "win32")
    monkeypatch.setattr(_proc.subprocess, "run", fake_run)

    _proc.run(["x"], creationflags=0)
    assert seen["creationflags"] == 0


def test_no_bare_subprocess_calls_remain_in_package():
    """Every spawn goes through _proc, so the no-window policy lives in one place.

    A bare `subprocess.run(` added later would flash a console window again on
    every call, and the Web UI calls into this path every few seconds.
    """
    package_root = pathlib.Path(_proc.__file__).parent
    offenders: list[str] = []
    for path in sorted(package_root.rglob("*.py")):
        if path.name == "_proc.py":
            continue
        text = path.read_text(encoding="utf-8")
        if "subprocess.run(" in text or "subprocess.Popen(" in text:
            offenders.append(path.name)
    assert offenders == [], f"bare subprocess spawns found in: {offenders}"
