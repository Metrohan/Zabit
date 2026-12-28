"""OpenAI-compatible Whisper API transcriber (Groq, OpenAI, self-hosted GPU)."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import httpx

from zabit.privacy import is_loopback_url

from zabit.models import Segment
from zabit import _proc
from zabit._tools import find_tool

MAX_SINGLE_UPLOAD_BYTES = 24 * 1024 * 1024  # 24 MB safe ceiling for OpenAI/Groq APIs


class OpenAIWhisperAPITranscriber:
    """Calls any OpenAI-compatible /audio/transcriptions endpoint."""

    def __init__(
        self,
        base_url: str = "https://api.groq.com/openai/v1",
        model: str = "whisper-large-v3-turbo",
        api_key_env: str = "GROQ_API_KEY",
        api_key: str | None = None,
        timeout_seconds: float = 300.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key_env = api_key_env
        self._explicit_api_key = api_key
        self.timeout_seconds = timeout_seconds
        self._client = client

    def _resolve_api_key(self) -> str:
        if self._explicit_api_key is not None:
            return self._explicit_api_key
        key = os.environ.get(self.api_key_env, "")
        # Local self-hosted servers (localhost / 127.0.0.1) may not require a key.
        is_local = "127.0.0.1" in self.base_url or "localhost" in self.base_url
        if not key and not is_local:
            raise RuntimeError(
                f"Whisper API anahtarı bulunamadı: ortam değişkeni {self.api_key_env!r} tanımlı değil."
            )
        return key

    def _post_chunk(self, chunk_path: Path, language: str, offset_seconds: float) -> list[Segment]:
        api_key = self._resolve_api_key()
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        data: dict[str, str] = {
            "model": self.model,
            "response_format": "verbose_json",
        }
        if language and language != "auto":
            data["language"] = language

        url = f"{self.base_url}/audio/transcriptions"

        def _send(http_client: httpx.Client) -> httpx.Response:
            with chunk_path.open("rb") as fh:
                files = {"file": (chunk_path.name, fh, "application/octet-stream")}
                return http_client.post(url, headers=headers, data=data, files=files)

        if self._client is not None:
            resp = _send(self._client)
        else:
            with httpx.Client(
                timeout=self.timeout_seconds, trust_env=not is_loopback_url(self.base_url)
            ) as http_client:
                resp = _send(http_client)

        if resp.status_code >= 400:
            raise RuntimeError(f"Whisper API hatası ({resp.status_code}): {resp.text[:300]}")

        payload = resp.json()
        raw_segments = payload.get("segments")
        if isinstance(raw_segments, list) and raw_segments:
            out: list[Segment] = []
            for item in raw_segments:
                text = str(item.get("text", "")).strip()
                if text:
                    out.append(
                        Segment(
                            start=float(item.get("start", 0.0)) + offset_seconds,
                            end=float(item.get("end", 0.0)) + offset_seconds,
                            text=text,
                        )
                    )
            return out

        text = str(payload.get("text", "")).strip()
        if text:
            return [Segment(start=offset_seconds, end=offset_seconds, text=text)]
        return []

    def _split_large_audio(self, audio_path: Path, tmp_dir: Path, chunk_seconds: int = 600) -> list[tuple[Path, float]]:
        ffmpeg = find_tool("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("24 MB üstü ses dosyasını bölmek için ffmpeg gerekir.")
        pattern = str(tmp_dir / "chunk_%03d.mp3")
        proc = _proc.run(
            [
                ffmpeg,
                "-y",
                "-v",
                "error",
                "-i",
                str(audio_path),
                "-f",
                "segment",
                "-segment_time",
                str(chunk_seconds),
                "-c:a",
                "libmp3lame",
                "-b:a",
                "64k",
                "-ac",
                "1",
                pattern,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg parçalama hatası: {proc.stderr.strip()}")
        chunks = sorted(tmp_dir.glob("chunk_*.mp3"))
        return [(path, idx * float(chunk_seconds)) for idx, path in enumerate(chunks)]

    def transcribe_file(self, audio_path: Path, language: str = "tr") -> list[Segment]:
        if audio_path.stat().st_size <= MAX_SINGLE_UPLOAD_BYTES:
            return self._post_chunk(audio_path, language=language, offset_seconds=0.0)

        all_segments: list[Segment] = []
        with tempfile.TemporaryDirectory(prefix="mp_api_") as tmp:
            chunks = self._split_large_audio(audio_path, Path(tmp))
            for chunk_path, offset in chunks:
                all_segments.extend(self._post_chunk(chunk_path, language=language, offset_seconds=offset))
        return all_segments
