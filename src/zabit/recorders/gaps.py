"""Notice when sound goes missing during a recording, and say where it went.

A missing second is invisible afterwards: the writer pads what an arm did not
deliver with zeros, so the file has the right length and the right size, and only
a sentence is gone. Measured on 29 Dec: about a second of system sound was lost in
one recording out of four, a spoken task went with it, and nothing recorded why.
The four causes look the same in the file, so they are told apart while they happen.
"""

from __future__ import annotations

import re
import threading
from collections import deque


_GAP_LINE = re.compile(r"^ses boslugu: (.+), kayitta (\d+):(\d+):(\d+), ([\d.]+) sn")
_HALT_LINE = re.compile(r"^dosya ilerlemedi: kayitta (\d+):(\d+):(\d+), ([\d.]+) sn")


def parse_gap(line: str) -> dict | None:
    """Where in the file sound is missing, read back from a line of this log.

    None for lines that name no place: a late reader is a cause and not a loss.
    """
    found = _GAP_LINE.match(line)
    arm = found.group(1) if found else ""
    found = found or _HALT_LINE.match(line)
    if not found:
        return None
    h, m, s, length = found.groups()[-4:]
    side = "mic" if arm == "mic" else "system" if arm else "both"
    return {"side": side, "at": int(h) * 3600 + int(m) * 60 + int(s), "seconds": float(length)}


def _clock(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 3600:02d}:{whole // 60 % 60:02d}:{whole % 60:02d}"


class GapLog:
    """Collects gaps from the capture threads until somebody takes them."""

    MIN_SECONDS = 0.3
    """Shorter than this is a breath, and the chunks are 0.1 s anyway."""
    MAX_SECONDS = 30.0
    """Longer than this is nothing playing, not a hole in what was playing."""
    LIMIT = 100
    """Lines per recording. A call full of pauses must not fill the day's log."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._lines: deque[str] = deque()
        self._count = 0
        self._position = 0.0
        # arm -> [heard anything yet, seconds not delivered, seconds of zeros]
        self._arms: dict[str, list] = {}
        self._dropped: dict[str, float] = {}

    def _add(self, line: str) -> None:
        self._count += 1
        if self._count <= self.LIMIT:
            self._lines.append(line)
        elif self._count == self.LIMIT + 1:
            self._lines.append(f"ses boslugu: {self.LIMIT} satiri gecti, bu kayitta gerisi yazilmayacak")

    def chunk(self, arm: str, position: float, seconds: float, *, missing: bool, zeros: bool = False) -> None:
        """One chunk of `arm`, written at `position` seconds into the file."""
        with self._lock:
            self._position = position
            state = self._arms.setdefault(arm, [False, 0.0, 0.0])
            if missing:
                state[1] += seconds
                return
            if zeros:
                state[2] += seconds
                return
            heard, absent, silent = state
            state[:] = [True, 0.0, 0.0]
            length = absent + silent
            # The margin is for sums of 0.1 that land just under the limit.
            if heard and self.MIN_SECONDS - 1e-6 <= length <= self.MAX_SECONDS:
                self._add(
                    f"ses boslugu: {arm}, kayitta {_clock(position - length)}, {length:.1f} sn "
                    f"(aygit veri vermedi {absent:.1f}, bos ses verdi {silent:.1f})"
                )

    def late(self, arm: str, seconds: float) -> None:
        """The reader of `arm` did not get to run for this long."""
        with self._lock:
            self._add(f"okuyucu gec kaldi: {arm}, kayitta {_clock(self._position)}, {seconds:.1f} sn")

    def dropped(self, arm: str, seconds: float) -> None:
        """Captured audio was thrown away because the writer was behind."""
        with self._lock:
            self._dropped[arm] = self._dropped.get(arm, 0.0) + seconds

    def halted(self, position: float, seconds: float) -> None:
        """No arm delivered anything, so the file itself skipped this long."""
        with self._lock:
            if seconds >= self.MIN_SECONDS:
                self._add(f"dosya ilerlemedi: kayitta {_clock(position)}, {seconds:.1f} sn hic veri gelmedi")

    def finish(self, file_seconds: float, wall_seconds: float) -> None:
        with self._lock:
            if wall_seconds - file_seconds > 1.0:
                self._add(f"kayit suresi kisa: dosya {file_seconds:.1f} sn, gecen sure {wall_seconds:.1f} sn")

    def take(self) -> list[str]:
        """Everything noticed since the last call."""
        with self._lock:
            for arm, seconds in self._dropped.items():
                self._add(f"ses atildi: {arm}, {seconds:.1f} sn, yazici yetisemedi")
            self._dropped.clear()
            lines = list(self._lines)
            self._lines.clear()
            return lines
