"""Tests that no spawned child process opens a console window on Windows.

Zabıt is normally started through `pythonw.exe`, which owns no console, so every
console program it spawns gets a visible console window unless
`CREATE_NO_WINDOW` is passed. The Web UI polls `/api/status` every 2.5 seconds,
which used to run `nvidia-smi` each time, so the window appeared and
disappeared continuously while the panel was open.
"""

import pathlib

from zabit import _proc


def test_hidden_process_kwargs_suppresses_console_on_windows(monkeypatch):
    monkeypatch.setattr(_proc.sys, "platform", "win32")
    assert _proc.hidden_process_kwargs() == {"creationflags": _proc.CREATE_NO_WINDOW}


def test_hidden_process_kwargs_is_empty_off_windows(monkeypatch):
    monkeypatch.setattr(_proc.sys, "platform", "linux")
    assert _proc.hidden_process_kwargs() == {}


def test_create_no_window_constant_is_available_on_every_platform():
    """The constant lives in subprocess only on Windows, so it is read via getattr.

    Without that, exercising the Windows branch on a POSIX runner raises
    AttributeError instead of asserting anything.
    """
    assert _proc.CREATE_NO_WINDOW == 0x08000000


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
