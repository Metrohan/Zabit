"""Local faster-whisper transcriber supporting CPU (int8) and CUDA (float16)."""

from __future__ import annotations

import contextlib
import os
import shutil
import site
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

from zabit.models import Segment
from zabit import _proc
from zabit._tools import find_tool


def _register_cuda_dll_dirs() -> list[str]:
    """Make pip-installed NVIDIA CUDA libraries loadable on Windows.

    The `nvidia-cublas-cu12` / `nvidia-cudnn-cu12` wheels place their DLLs in
    `site-packages/nvidia/<package>/bin`, a directory Windows never searches.
    ctranslate2 resolves those dependencies through the default DLL search
    order, so `os.add_dll_directory` is not sufficient on its own: the
    directories must also be on `PATH`.

    Without this, a `pip install -e ".[cuda]"` install looks healthy -
    `ctranslate2.get_cuda_device_count()` reports the GPU and `zabit doctor`
    recommends `gpu-fast` - but the first encode fails with
    `RuntimeError: Library cublas64_12.dll is not found or cannot be loaded`.

    Returns the directories that were registered, for diagnostics and tests.
    No-op off Windows, where the wheels carry RPATH entries instead. The platform
    check reads sys.platform rather than os.name because pathlib picks its
    flavour from os.name: a test that patched os.name to exercise this branch
    would make Path() build WindowsPath and fail on a POSIX runner.
    """
    if not sys.platform.startswith("win"):
        return []

    registered: list[str] = []
    for site_dir in site.getsitepackages():
        nvidia_root = Path(site_dir) / "nvidia"
        if not nvidia_root.is_dir():
            continue
        for bin_dir in sorted(nvidia_root.glob("*/bin")):
            entry = str(bin_dir)
            if not bin_dir.is_dir() or entry in registered:
                continue
            registered.append(entry)
            add_dll_directory = getattr(os, "add_dll_directory", None)
            if add_dll_directory is not None:
                with contextlib.suppress(OSError):
                    add_dll_directory(entry)

    if registered:
        current = os.environ.get("PATH", "")
        already = current.split(os.pathsep)
        missing = [entry for entry in registered if entry not in already]
        if missing:
            os.environ["PATH"] = os.pathsep.join(missing + [current]) if current else os.pathsep.join(missing)

    return registered


def load_audio_float32_16k(audio_path: Path) -> Any:
    """Decode any audio/video file to 16 kHz mono float32 numpy array.

    Bypasses PyAV (`av.open(metadata_errors=...)`), avoiding PyAV 19+ incompatibilities
    in faster-whisper's built-in `decode_audio`.
    """
    import numpy as np

    if audio_path.suffix.lower() == ".wav":
        try:
            with wave.open(str(audio_path), "rb") as wf:
                if wf.getnchannels() == 1 and wf.getsampwidth() == 2 and wf.getframerate() == 16000:
                    raw = wf.readframes(wf.getnframes())
                    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        except wave.Error:
            pass

    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        # Fall back to path string if ffmpeg is absent
        return str(audio_path)

    proc = _proc.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-i",
            str(audio_path),
            "-f",
            "s16le",
            "-acodec",
            "pcm_s16le",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-",
        ],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"ffmpeg ses çözümleme hatası: {err}")
    return np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def _cached_model_dir(model: str) -> str:
    """Resolve a model from disk only; never contact Hugging Face."""
    hint = (
        f"Offline mode: Whisper model {model!r} is not fully downloaded. "
        "Run one transcription with offline mode off first, then retry."
    )
    path = Path(model).expanduser()
    if not path.is_dir():
        try:
            from faster_whisper.utils import download_model

            path = Path(download_model(model, local_files_only=True))
        except Exception as exc:
            raise RuntimeError(hint) from exc
    # Without tokenizer.json, faster-whisper downloads a tokenizer at load time.
    if not (path / "model.bin").is_file() or not (path / "tokenizer.json").is_file():
        raise RuntimeError(hint)
    return str(path)


# Far below any speech: the quietest plausible words measured peaked near -44 dBFS,
# while a headset that gates its microphone sits near -96 between sentences.
_SILENCE_DBFS = -60.0


def is_silent(audio: Any, start: float, end: float, rate: int = 16000) -> bool:
    """True when not even the loudest 20 ms of the stretch could carry speech."""
    import numpy as np

    if isinstance(audio, str):  # undecoded path: nothing to measure
        return False
    kesit = audio[int(start * rate) : int(end * rate)]
    kare = rate // 50
    kesit = kesit[: len(kesit) // kare * kare]
    if len(kesit) == 0:
        return False
    rms = float(np.sqrt((kesit.reshape(-1, kare) ** 2).mean(axis=1)).max())
    return rms < 10 ** (_SILENCE_DBFS / 20)


class LocalWhisperTranscriber:
    """Runs faster-whisper locally on CPU or NVIDIA CUDA GPU."""

    def __init__(
        self,
        model: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
        vad_filter: bool = True,
        offline: bool = False,
    ) -> None:
        self.offline = offline
        self.model_name = model
        self.device = device
        self.compute_type = compute_type
        self.vad_filter = vad_filter
        self._model: Any = None

    def _load_model(self) -> Any:
        if self._model is not None:
            return self._model
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            hint = 'pip install -e ".[cuda]"' if self.device == "cuda" else 'pip install -e ".[cpu]"'
            raise RuntimeError(
                f"faster-whisper kurulu değil. Kurmak için: {hint}"
            ) from exc

        if self.device != "cpu":
            _register_cuda_dll_dirs()

        model_source = self.model_name
        if self.offline:
            model_source = _cached_model_dir(self.model_name)

        self._model = WhisperModel(
            model_source,
            device=self.device,
            compute_type=self.compute_type,
        )
        return self._model

    def transcribe_file(self, audio_path: Path, language: str = "tr") -> list[Segment]:
        model = self._load_model()
        audio_input = load_audio_float32_16k(audio_path)
        lang_arg = None if not language or language == "auto" else language
        raw_segments, _info = model.transcribe(
            audio_input,
            language=lang_arg,
            vad_filter=self.vad_filter,
        )
        segments: list[Segment] = []
        for seg in raw_segments:
            text = (seg.text or "").strip()
            if text and not is_silent(audio_input, float(seg.start), float(seg.end)):
                segments.append(Segment(start=float(seg.start), end=float(seg.end), text=text))
        return segments
