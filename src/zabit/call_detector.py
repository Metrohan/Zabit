"""Spontaneous call detection by monitoring active microphone clients (Linux PipeWire / Windows)."""

from __future__ import annotations

import platform
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from zabit import _proc

_APP_NAME_RE = re.compile(r'application\.name\s*=\s*"([^"]+)"')
_PROC_BIN_RE = re.compile(r'application\.process\.binary\s*=\s*"([^"]+)"')

# Apps commonly used for spontaneous voice/video calls
CALL_APP_KEYWORDS = (
    "chromium",
    "chrome",
    "firefox",
    "zen",
    "brave",
    "edge",
    "msedge",
    "zoom",
    "teams",
    "discord",
    "slack",
    "skype",
    "webex",
    "telegram",
    "whatsapp",
    "meet",
    "jitsi",
)

IGNORED_APP_KEYWORDS = (
    "ffmpeg",
    "zabit",
    "pw-record",
    "arecord",
    "pavucontrol",
)


@dataclass(frozen=True, slots=True)
class CallSignal:
    """Result of a single call-detector tick."""

    started_app: str | None = None
    ended_app: str | None = None


def parse_pactl_source_outputs(output: str) -> list[str]:
    """Extract active non-ignored call app names from `pactl list source-outputs`."""
    blocks = output.split("Source Output #")
    apps: list[str] = []
    for block in blocks[1:]:
        if "Corked: yes" in block:
            continue
        name_m = _APP_NAME_RE.search(block)
        bin_m = _PROC_BIN_RE.search(block)
        app_name = (name_m.group(1) if name_m else "").strip()
        proc_bin = (bin_m.group(1) if bin_m else "").strip()
        combined = f"{app_name} {proc_bin}".lower()
        if not combined.strip():
            continue
        if any(ig in combined for ig in IGNORED_APP_KEYWORDS):
            continue
        if any(kw in combined for kw in CALL_APP_KEYWORDS):
            label = app_name or proc_bin
            if label not in apps:
                apps.append(label)
    return apps


def detect_active_call_apps() -> list[str]:
    """Return list of call/browser apps currently holding the microphone."""
    system = platform.system().lower()
    if system == "linux":
        pactl = shutil.which("pactl")
        if not pactl:
            return []
        try:
            proc = _proc.run(
                [pactl, "list", "source-outputs"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return []
        if proc.returncode != 0:
            return []
        return parse_pactl_source_outputs(proc.stdout)
    return []


class CallDetector:
    """Debounces active microphone usage into call-start and call-end signals."""

    def __init__(
        self,
        *,
        sustained_seconds: float = 5.0,
        cooldown_seconds: float = 900.0,
    ) -> None:
        self.sustained_seconds = sustained_seconds
        self.cooldown_seconds = cooldown_seconds
        self._first_seen: dict[str, float] = {}
        self._cooldown_until: dict[str, float] = {}
        self._tracked_call_app: str | None = None

    def mark_recording_call(self, app_name: str) -> None:
        self._tracked_call_app = app_name

    def clear_recording_call(self) -> None:
        self._tracked_call_app = None

    def update(self, active_apps: list[str], *, now: float | None = None) -> CallSignal:
        """Advance detector state with current active mic apps."""
        ts = now if now is not None else time.monotonic()
        active_set = set(active_apps)

        # Check if a previously tracked call just ended
        ended: str | None = None
        if self._tracked_call_app and self._tracked_call_app not in active_set:
            ended = self._tracked_call_app
            self._tracked_call_app = None

        # Clear stale first_seen entries
        for app in list(self._first_seen):
            if app not in active_set:
                del self._first_seen[app]

        started: str | None = None
        for app in active_apps:
            if ts < self._cooldown_until.get(app, 0.0):
                continue
            first = self._first_seen.setdefault(app, ts)
            if (ts - first) >= self.sustained_seconds:
                started = app
                self._cooldown_until[app] = ts + self.cooldown_seconds
                break

        return CallSignal(started_app=started, ended_app=ended)
