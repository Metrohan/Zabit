"""Local transcription in a process of its own.

Zabıt stays open all day while the speech model is needed for a minute. Loaded
inside the daemon, the CUDA and model libraries stayed in memory for good:
measured on 29 Dec, 70 MB before the first meeting and 764 MB (1.6 GB private)
after it. A process that ends gives everything back, and a crash inside the
native code costs one transcription instead of the whole daemon.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from dataclasses import asdict
from pathlib import Path

from zabit import _proc
from zabit.config import ResolvedWhisper
from zabit.models import Segment


def transcribe_in_worker(
    resolved: ResolvedWhisper, audio_path: Path, language: str, self_name: str
) -> list[Segment]:
    """Run one transcription in a child process and return its segments."""
    with tempfile.TemporaryDirectory(prefix="zabit_tr_", ignore_cleanup_errors=True) as tmp:
        folder = Path(tmp)
        request = {
            "resolved": asdict(resolved),
            "audio": str(Path(audio_path).resolve()),
            "language": language,
            "self_name": self_name,
            "parent": os.getpid(),
        }
        (folder / "request.json").write_text(json.dumps(request), encoding="utf-8")
        with open(folder / "output.txt", "wb") as output:
            child = _proc.popen(
                [sys.executable, "-m", "zabit.transcribers.worker", str(folder)],
                stdin=_proc.subprocess.DEVNULL,
                stdout=output,
                stderr=output,
            )
            try:
                code = child.wait()
            except BaseException:
                child.kill()
                child.wait()
                raise
        try:
            result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            said = (folder / "output.txt").read_text(encoding="utf-8", errors="replace").strip()
            raise RuntimeError(
                f"Yazıya dökme süreci yarıda kapandı (kod {code}). {said[-400:]}".strip()
            ) from None
    if "error" in result:
        raise RuntimeError(result["error"])
    return [Segment(**segment) for segment in result["segments"]]


def _leave_with_parent(parent: int) -> None:
    """End this process once the one that asked for the text is gone.

    By process id and not through a pipe on stdin: on Windows a thread waiting
    in a read on stdin blocks every library that looks at the standard handles
    while loading, and the transcription never started.
    """

    def watch() -> None:
        if sys.platform == "win32":
            import ctypes

            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.restype = ctypes.c_void_p
            handle = kernel.OpenProcess(0x00100000, False, parent)  # SYNCHRONIZE
            if handle:
                kernel.WaitForSingleObject(ctypes.c_void_p(handle), 0xFFFFFFFF)
        else:
            while os.getppid() == parent:
                time.sleep(1)
        os._exit(3)

    threading.Thread(target=watch, daemon=True).start()


def main(folder: Path) -> int:
    from zabit.transcribers import create_transcriber, transcribe_audio

    request = json.loads((folder / "request.json").read_text(encoding="utf-8"))
    _leave_with_parent(request["parent"])
    resolved = ResolvedWhisper(**request["resolved"])
    try:
        segments = transcribe_audio(
            create_transcriber(resolved),
            Path(request["audio"]),
            language=request["language"],
            dual_channel=resolved.dual_channel,
            self_name=request["self_name"],
        )
        result: dict[str, object] = {"segments": [asdict(s) for s in segments]}
    except Exception as exc:
        result = {"error": str(exc) or type(exc).__name__}
    # Renamed into place, so a process killed here never leaves half a result.
    part = folder / "result.part"
    part.write_text(json.dumps(result), encoding="utf-8")
    part.replace(folder / "result.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
