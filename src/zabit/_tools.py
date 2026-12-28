"""Locating external command-line tools (ffmpeg, ffprobe) on this machine.

`shutil.which` alone is not enough on Windows. Package managers install ffmpeg
into a per-user directory and add it to the *stored* user PATH, but every
already-running process keeps the PATH it was started with. Until the user
signs out and back in, `which("ffmpeg")` returns None in the very session that
just installed it, and Zabıt silently degrades: `probe_audio_channels` falls
back to 1 channel and speaker separation is dropped without an error.

Measured on Windows 11: ffmpeg 9.1 installed via winget, present in the stored
user PATH, invisible to `shutil.which` in every open shell and to Zabıt started
from the Start Menu.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

_WINDOWS_EXTRA_DIRS = (
    r"%LOCALAPPDATA%\Microsoft\WinGet\Links",
    r"%LOCALAPPDATA%\Microsoft\WinGet\Packages",
    r"%ProgramData%\chocolatey\bin",
    r"%ProgramFiles%\ffmpeg\bin",
    r"C:\ffmpeg\bin",
)


def _windows_candidates(name: str) -> list[Path]:
    """Known install locations for `name`, deepest search limited to WinGet packages."""
    exe = f"{name}.exe"
    found: list[Path] = []
    for raw in _WINDOWS_EXTRA_DIRS:
        base = Path(os.path.expandvars(raw))
        if "%" in str(base) or not base.is_dir():
            continue
        direct = base / exe
        if direct.is_file():
            found.append(direct)
            continue
        # WinGet keeps a versioned folder per package: <pkg>/<build>/bin/<exe>.
        # The package folder is not named after the executable: ffprobe ships
        # inside "Gyan.FFmpeg_...", so filtering packages by `name` finds ffmpeg
        # and misses ffprobe, which is exactly the tool the channel probe needs.
        if base.name == "Packages":
            found.extend(sorted(base.glob(f"*/*/bin/{exe}")))
            found.extend(sorted(base.glob(f"*/bin/{exe}")))
    return found


def find_tool(name: str) -> str | None:
    """Return a usable path to `name`, searching beyond the inherited PATH.

    Falls back to well-known install directories on Windows, and adds the one it
    finds to this process's PATH so child processes and later lookups see it too.
    """
    direct = shutil.which(name)
    if direct:
        return direct
    if not sys.platform.startswith("win"):
        return None
    for candidate in _windows_candidates(name):
        bin_dir = str(candidate.parent)
        current = os.environ.get("PATH", "")
        if bin_dir not in current.split(os.pathsep):
            os.environ["PATH"] = f"{bin_dir}{os.pathsep}{current}" if current else bin_dir
        return str(candidate)
    return None
