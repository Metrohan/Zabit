"""Subprocess helpers that keep console windows from flashing on Windows.

Zabıt is normally started through `pythonw.exe` (the Start Menu shortcut and the
`install-windows-*.ps1` scripts both do this), so the parent process owns no
console. Every console program launched from there gets a brand new console
window unless `CREATE_NO_WINDOW` is passed, and the window is visible for as
long as the child runs.

That is not a cosmetic detail: the Web UI polls `/api/status` every 2.5 seconds
and the handler calls `detect_hardware()`, which runs `nvidia-smi`. Measured on
Windows 11, a live `nvidia-smi` process was caught in 24 of 80 samples during
six polls, so the machine shows a window appearing and disappearing roughly
every 2.5 seconds for as long as the panel is open. Recording and summarizing
add more of them (`ffmpeg`, `ffprobe`, the `claude` CLI).
"""

from __future__ import annotations

import subprocess
import sys
from typing import Any

# Windows CREATE_NO_WINDOW. Spelled out because the constant exists in
# subprocess only on Windows, while the tests exercise the Windows branch on a
# Linux runner by patching sys.platform: reading it straight off subprocess
# there raises AttributeError. The value is fixed in the Win32 API.
CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)


def hidden_process_kwargs() -> dict[str, Any]:
    """Return subprocess kwargs that suppress a new console window on Windows.

    Empty off Windows, where `CREATE_NO_WINDOW` does not exist and no console is
    allocated for child processes in the first place.
    """
    if not sys.platform.startswith("win"):
        return {}
    return {"creationflags": CREATE_NO_WINDOW}


def run(*args: Any, **kwargs: Any) -> "subprocess.CompletedProcess[Any]":
    """`subprocess.run` with the Windows console window suppressed by default.

    An explicit `creationflags` from the caller wins, so a call that needs a
    different flag set is not silently overridden.
    """
    return subprocess.run(*args, **{**hidden_process_kwargs(), **kwargs})


def popen(*args: Any, **kwargs: Any) -> "subprocess.Popen[Any]":
    """`subprocess.Popen` with the Windows console window suppressed by default."""
    return subprocess.Popen(*args, **{**hidden_process_kwargs(), **kwargs})
