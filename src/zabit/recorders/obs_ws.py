"""OBS Studio recorder backend via built-in obs-websocket v5 (OBS 28+)."""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Any

from zabit.recorders.base import RecordingSession


class OBSWebSocketRecorder:
    """Controls OBS Studio recording over obs-websocket v5."""

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 4455,
        password: str = "",
        timeout: float = 5.0,
        client_factory: Any | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.password = password
        self.timeout = timeout
        self._client_factory = client_factory
        self._client: Any = None
        self._recording = False
        self._fallback_output: Path | None = None

    @property
    def is_recording(self) -> bool:
        return self._recording

    def _connect(self) -> Any:
        if self._client is not None:
            return self._client
        if self._client_factory is not None:
            self._client = self._client_factory(
                host=self.host,
                port=self.port,
                password=self.password,
                timeout=self.timeout,
            )
            return self._client
        try:
            import obsws_python as obs
        except ImportError as exc:
            raise RuntimeError(
                'OBS backend için obsws-python kurulu olmalı: pip install -e ".[obs]"'
            ) from exc
        self._client = obs.ReqClient(
            host=self.host,
            port=self.port,
            password=self.password,
            timeout=self.timeout,
        )
        return self._client

    def start(self, output_path: Path | None = None) -> RecordingSession:
        if self._recording:
            raise RuntimeError("OBS kaydı zaten devam ediyor.")

        client = self._connect()
        status = client.get_record_status()
        if getattr(status, "output_active", False):
            raise RuntimeError("OBS şu anda zaten kayıt yapıyor.")

        client.start_record()
        self._recording = True
        self._fallback_output = output_path

        # OBS chooses its own output path based on OBS settings; resolved on stop().
        placeholder = output_path or Path("obs-managed-output")
        return RecordingSession(
            output_path=placeholder,
            backend="obs-websocket",
            started_at=datetime.now(),
            channels=2,
        )

    def stop(self) -> Path:
        if not self._recording:
            raise RuntimeError("Aktif bir OBS kaydı yok.")

        client = self._connect()
        resp = client.stop_record()
        self._recording = False

        raw_path = getattr(resp, "output_path", None)
        if not raw_path:
            if self._fallback_output and self._fallback_output.exists():
                return self._fallback_output
            raise RuntimeError("OBS kayıt dosya yolunu döndürmedi.")

        out_path = Path(str(raw_path))
        # Give OBS a moment to flush/finalize container trailer if needed
        deadline = time.monotonic() + 5.0
        while not out_path.exists() and time.monotonic() < deadline:
            time.sleep(0.1)

        if not out_path.exists():
            raise RuntimeError(f"OBS çıktı dosyası bulunamadı: {out_path}")
        return out_path
