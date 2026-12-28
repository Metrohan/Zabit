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
    # Matching is by substring, which is what lets a packaged name like
    # `MSTeams_8wekyb3d8bbwe` and a path like `...#ms-teams.exe` both count as
    # Teams. The cost is that a longer name containing a keyword matches too:
    # measured 28 Dec on this machine, `TeamSpeak.exe` matched "teams" and
    # would have started a recording on its own. These are the ones that are
    # known to collide; they are listed rather than the matching made stricter,
    # because a stricter rule drops the packaged names the detector needs.
    "teamspeak",
    "teamviewer",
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


_WINDOWS_CONSENT_ROOTS = (
    r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone",
    r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore"
    r"\microphone\NonPackaged",
)


def _windows_entry_label(key_name: str) -> tuple[str, str]:
    """Return (label, haystack) for one consent-store subkey name.

    Desktop apps are stored under their full path with '#' where a backslash goes
    (`C:#Program Files#...#ms-teams.exe`); packaged apps are stored under their
    package family name (`MicrosoftTeams_8wekyb3d8bbwe`). Keyword matching uses
    the label only, because a path can carry an app name that is not the app
    holding the microphone; the ignore list matches the whole path, because that
    is how our own capture (which lives under the Zabit venv) is excluded.
    """
    path = key_name.replace("#", "\\")
    label = path.rsplit("\\", 1)[-1] if "\\" in path else path
    return label, f"{label} {path}".lower()


def parse_windows_consent_entries(entries: "list[tuple[str, int]]") -> list[str]:
    """Active call apps from (subkey name, LastUsedTimeStop) pairs.

    `LastUsedTimeStop == 0` is Windows' own marker for "this app is holding the
    microphone right now": the capability access manager writes it, we only read
    it. Measured on this machine (16 Dec): during a 10 second real microphone
    capture the capturing binary's entry read 0 at both the 4th and the 7th
    second, and carried a timestamp again once the capture ended. The first run
    of that measurement proved nothing and looked like it did -- the capture
    never started (exit code -5) and the registry was simply idle -- so the exit
    code is read before the signal is believed.
    """
    apps: list[str] = []
    for key_name, stop in entries:
        if stop != 0:
            continue
        label, hay = _windows_entry_label(key_name)
        if not label:
            continue
        if any(ig in hay for ig in IGNORED_APP_KEYWORDS):
            continue
        low = label.lower()
        if any(kw in low for kw in CALL_APP_KEYWORDS) and label not in apps:
            apps.append(label)
    return apps


def read_windows_consent_entries() -> "list[tuple[str, int]]":
    """Read (subkey, LastUsedTimeStop) for every microphone consumer of this user."""
    try:
        import winreg
    except ImportError:  # pragma: no cover - not Windows
        return []
    out: list[tuple[str, int]] = []
    for root in _WINDOWS_CONSENT_ROOTS:
        try:
            parent = winreg.OpenKey(winreg.HKEY_CURRENT_USER, root)
        except OSError:
            continue
        with parent:
            index = 0
            while True:
                try:
                    sub_name = winreg.EnumKey(parent, index)
                except OSError:
                    break
                index += 1
                try:
                    with winreg.OpenKey(parent, sub_name) as sub_key:
                        stop, _kind = winreg.QueryValueEx(sub_key, "LastUsedTimeStop")
                except OSError:
                    continue
                try:
                    out.append((sub_name, int(stop)))
                except (TypeError, ValueError):
                    continue
    return out


def detect_active_call_apps() -> list[str]:
    """Return list of call/browser apps currently holding the microphone."""
    system = platform.system().lower()
    if system == "windows":
        return parse_windows_consent_entries(read_windows_consent_entries())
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
        release_seconds: float = 0.0,
    ) -> None:
        self.sustained_seconds = sustained_seconds
        self.cooldown_seconds = cooldown_seconds
        self.release_seconds = release_seconds
        self._first_seen: dict[str, float] = {}
        self._cooldown_until: dict[str, float] = {}
        self._tracked_call_app: str | None = None
        self._released_since: float | None = None

    def mark_recording_call(self, app_name: str) -> None:
        self._tracked_call_app = app_name

    def clear_recording_call(self) -> None:
        self._tracked_call_app = None
        self._released_since = None

    @property
    def tracked_call_app(self) -> str | None:
        """App whose recording this detector is responsible for stopping."""
        return self._tracked_call_app

    @property
    def pending_release_app(self) -> str | None:
        """Tracked app that let the microphone go but is still inside the grace window."""
        return self._tracked_call_app if self._released_since is not None else None

    def update(self, active_apps: list[str], *, now: float | None = None) -> CallSignal:
        """Advance detector state with current active mic apps."""
        ts = now if now is not None else time.monotonic()
        active_set = set(active_apps)

        # Check if a previously tracked call just ended. With a grace window the
        # app has to stay off the microphone for the whole window: a device
        # switch or a short renegotiation drops the stream for a second or two,
        # and reading that as "meeting over" would cut the recording in half and
        # start summarising while people are still talking.
        ended: str | None = None
        if self._tracked_call_app and self._tracked_call_app not in active_set:
            if self.release_seconds <= 0:
                ended = self._tracked_call_app
                self._tracked_call_app = None
                self._released_since = None
            else:
                if self._released_since is None:
                    self._released_since = ts
                if (ts - self._released_since) >= self.release_seconds:
                    ended = self._tracked_call_app
                    self._tracked_call_app = None
                    self._released_since = None
        elif self._tracked_call_app:
            self._released_since = None

        # Clear stale first_seen entries
        for app in list(self._first_seen):
            if app not in active_set:
                del self._first_seen[app]

        started: str | None = None
        for app in active_apps:
            if app == self._tracked_call_app:
                # This call has already had its recording. Starting another one
                # while the same app still holds the microphone is what made a
                # hand-stopped meeting record itself again: measured on 28 Dec,
                # the user stopped the recording of a live Zoom call, the note
                # was written, and five minutes later the daemon opened a second
                # recording of the same call and ran for 17 MB before anyone
                # noticed. Stopping by hand means "not this call"; the slate is
                # wiped only when the app lets go of the microphone, which the
                # ended-call arm above does.
                continue
            if ts < self._cooldown_until.get(app, 0.0):
                continue
            first = self._first_seen.setdefault(app, ts)
            if (ts - first) >= self.sustained_seconds:
                started = app
                self._cooldown_until[app] = ts + self.cooldown_seconds
                break

        return CallSignal(started_app=started, ended_app=ended)
