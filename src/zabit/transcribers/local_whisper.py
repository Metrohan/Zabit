"""Local faster-whisper transcriber supporting CPU (int8) and CUDA (float16)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from zabit.models import Segment


class LocalWhisperTranscriber:
    """Runs faster-whisper locally on CPU or NVIDIA CUDA GPU."""

    def __init__(
        self,
        model: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
        vad_filter: bool = True,
    ) -> None:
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

        self._model = WhisperModel(
            self.model_name,
            device=self.device,
            compute_type=self.compute_type,
        )
        return self._model

    def transcribe_file(self, audio_path: Path, language: str = "tr") -> list[Segment]:
        model = self._load_model()
        lang_arg = None if not language or language == "auto" else language
        raw_segments, _info = model.transcribe(
            str(audio_path),
            language=lang_arg,
            vad_filter=self.vad_filter,
        )
        segments: list[Segment] = []
        for seg in raw_segments:
            text = (seg.text or "").strip()
            if text:
                segments.append(Segment(start=float(seg.start), end=float(seg.end), text=text))
        return segments
