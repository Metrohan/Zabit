"""One door to PortAudio for the whole process.

PortAudio keeps its device list and its open streams in plain globals. Two
threads that start, stop or open it at the same moment corrupt the heap and the
process dies without a traceback (0xC0000374). Measured on 29 Dec: listing the
devices from two threads killed it within seconds, one thread did 135 rounds.
Two browser tabs on the panel are enough for that, and it would take a running
recording with it. Reading from an open stream needs no lock.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager

LOCK = threading.RLock()


@contextmanager
def portaudio(timeout: float = 20.0) -> Iterator[None]:
    """Hold PortAudio, or say so: a driver that hangs must not hang everyone."""
    if not LOCK.acquire(timeout=timeout):
        raise RuntimeError("Ses aygıtları yanıt vermiyor. Biraz sonra yeniden dene.")
    try:
        yield
    finally:
        LOCK.release()
