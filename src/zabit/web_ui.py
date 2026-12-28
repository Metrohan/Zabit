"""Localhost-only HTTP control panel and API for zabit."""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from zabit.audio_devices import list_audio_devices, measure_audio_level
from zabit.calendar_watcher import authenticate_google_calendar
from zabit.config import WHISPER_PROFILES, default_config_dir, default_config_path, default_data_dir, save_config
from zabit.controller import PipelineController, PipelineState
from zabit.hardware import HardwareReport, detect_hardware
from zabit.privacy import is_loopback_url, privacy_status
from zabit.retention import AUDIO_EXTENSIONS
from zabit.summarizer import SUPPORTED_SUMMARIZERS
from zabit.web_page import render_dashboard_html

# Panel /api/status'u 2,5 saniyede bir cagiriyor; donanim o hizda degismez.
HARDWARE_CACHE_SECONDS = 30.0


class WebUIServer:
    """Runs the local 127.0.0.1 web panel backed by PipelineController."""

    def __init__(
        self,
        controller: PipelineController,
        *,
        config_path: Path | None = None,
        recordings_dir: Path | None = None,
        host: str = "127.0.0.1",
        port: int = 8765,
        auth_fn: Callable[[Path, Path], Any] = authenticate_google_calendar,
    ) -> None:
        if host not in ("127.0.0.1", "localhost"):
            raise ValueError("Web UI güvenlik gereği yalnızca 127.0.0.1 üzerinde dinleyebilir.")
        self.controller = controller
        self.config_path = config_path or default_config_path()
        self.recordings_dir = recordings_dir or (default_data_dir() / "recordings")
        self.host = host
        self.port = port
        self._auth_fn = auth_fn
        self.csrf_token = secrets.token_urlsafe(24)

        self._auth_lock = threading.Lock()
        self._auth_in_progress = False
        self._auth_error: str | None = None

        self._hw_cache: HardwareReport | None = None
        self._hw_cache_at = 0.0

        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        bound_port = self._httpd.server_address[1] if self._httpd else self.port
        return f"http://{self.host}:{bound_port}/"

    def _cached_hardware(self, claude_command: str) -> HardwareReport:
        """Detect hardware at most once per HARDWARE_CACHE_SECONDS.

        The panel polls /api/status every 2.5 seconds and this report costs an
        `nvidia-smi` process every time. Hardware does not change at that rate,
        and on Windows each of those processes also allocated a console window
        before `_proc` started suppressing them. Externally installed tools
        (ffmpeg appearing on PATH, for instance) still show up, just a cache
        window later.
        """
        now = time.monotonic()
        cached = self._hw_cache
        if cached is not None and (now - self._hw_cache_at) < HARDWARE_CACHE_SECONDS:
            return cached
        report = detect_hardware(claude_command)
        self._hw_cache = report
        self._hw_cache_at = now
        return report

    def build_status_payload(self) -> dict[str, Any]:
        cfg = self.controller.cfg
        hw = self._cached_hardware(cfg.claude.command)
        resolved = cfg.resolve_whisper(gpu=hw.gpu, detect_gpu=False)

        with self._auth_lock:
            auth_in_progress = self._auth_in_progress
            auth_error = self._auth_error

        last_rep = self.controller.last_report
        return {
            "state": self.controller.state.value,
            "processing_stage": self.controller.processing_stage,
            "live_notes": self.controller.live_notes,
            "privacy": privacy_status(cfg),
            "last_error": self.controller.last_error,
            "last_summary_markdown": self.controller.last_summary_markdown,
            "last_share_text": self.controller.last_share_text,
            "last_report": (
                {
                    "note_path": str(last_rep.note_path),
                    "tasks_added": last_rep.tasks_added,
                    "synced": last_rep.synced,
                }
                if last_rep
                else None
            ),
            "hardware": {
                "os_name": hw.os_name,
                "cpu_cores": hw.cpu_cores,
                "gpu": {"name": hw.gpu.name, "vram_mb": hw.gpu.vram_mb} if hw.gpu else None,
                "ffmpeg": bool(hw.ffmpeg_path),
                "claude": bool(hw.claude_path),
                "recommended_profile": hw.recommended_profile,
                "recommended_compute_type": hw.recommended_compute_type,
            },
            "profiles": [
                {
                    "name": p.name,
                    "model": p.model,
                    "device": p.device,
                    "compute_type": p.compute_type,
                    "description": p.description,
                }
                for p in WHISPER_PROFILES.values()
            ],
            "resolved_whisper": {
                "backend": resolved.backend,
                "profile": resolved.profile,
                "model": resolved.model,
                "device": resolved.device,
                "compute_type": resolved.compute_type,
                "api_model": resolved.api_model,
            },
            "google": {
                "has_credentials": cfg.calendar.credentials_file.exists(),
                "is_authenticated": cfg.calendar.token_file.exists(),
                "credentials_path": str(cfg.calendar.credentials_file),
                "token_path": str(cfg.calendar.token_file),
                "auth_in_progress": auth_in_progress,
                "auth_error": auth_error,
            },
            "config": {
                "general": {
                    "self_name": cfg.general.self_name,
                    "language": cfg.general.language,
                    "offline": cfg.general.offline,
                },
                "vault": {
                    "path": str(cfg.vault.path),
                    "meetings_subdir": cfg.vault.meetings_subdir,
                    "auto_sync": cfg.vault.auto_sync,
                },
                "recorder": {
                    "backend": cfg.recorder.backend,
                    "mic_device": cfg.recorder.mic_device,
                    "monitor_device": cfg.recorder.monitor_device,
                    "obs_host": cfg.recorder.obs_host,
                    "obs_port": cfg.recorder.obs_port,
                    "has_obs_password": bool(cfg.recorder.obs_password),
                    "retention_days": cfg.recorder.retention_days,
                    "auto_detect_calls": cfg.recorder.auto_detect_calls,
                    "call_detect_seconds": cfg.recorder.call_detect_seconds,
                },
                "whisper": {
                    "backend": cfg.whisper.backend,
                    "profile": cfg.whisper.profile,
                    "model": cfg.whisper.model,
                    "device": cfg.whisper.device,
                    "compute_type": cfg.whisper.compute_type,
                    "vad_filter": cfg.whisper.vad_filter,
                    "dual_channel": cfg.whisper.dual_channel,
                    "api_base_url": cfg.whisper.api_base_url,
                    "api_model": cfg.whisper.api_model,
                    "api_key_env": cfg.whisper.api_key_env,
                },
                "calendar": {
                    "enabled": cfg.calendar.enabled,
                    "poll_interval_seconds": cfg.calendar.poll_interval_seconds,
                    "lead_minutes": cfg.calendar.lead_minutes,
                    "only_with_link_or_attendees": cfg.calendar.only_with_link_or_attendees,
                },
                "claude": {
                    "provider": cfg.claude.provider,
                    "fallback_providers": list(cfg.claude.fallback_providers),
                    "ollama_base_url": cfg.claude.ollama_base_url,
                    "ollama_model": cfg.claude.ollama_model,
                    "api_base_url": cfg.claude.api_base_url,
                    "api_model": cfg.claude.api_model,
                    "api_key_env": cfg.claude.api_key_env,
                    "save_draft_on_failure": cfg.claude.save_draft_on_failure,
                },
            },
        }

    def apply_config_update(self, body: dict[str, Any]) -> dict[str, Any]:
        cfg = self.controller.cfg

        gen = body.get("general") or {}
        offline = bool(gen.get("offline", cfg.general.offline))
        # Validate before mutating anything, so a rejected request changes nothing.
        if offline != cfg.general.offline:
            with self._auth_lock:
                busy = self._auth_in_progress
            if busy or self.controller.state != PipelineState.IDLE:
                raise ValueError("Offline mode can only be changed while idle (no recording or sign-in).")
        if offline or cfg.offline_forced:
            rec_in = body.get("recorder") or {}
            backend = str(rec_in.get("backend", cfg.recorder.backend))
            host = str(rec_in.get("obs_host") or cfg.recorder.obs_host).strip()
            if backend == "obs" and not is_loopback_url(host):
                raise ValueError(f"Offline mode: remote OBS host {host!r} is not allowed.")
        cfg.general.offline = offline
        if "self_name" in gen and str(gen["self_name"]).strip():
            cfg.general.self_name = str(gen["self_name"]).strip()
        if "language" in gen and str(gen["language"]).strip():
            cfg.general.language = str(gen["language"]).strip()

        vault = body.get("vault") or {}
        if "path" in vault and str(vault["path"]).strip():
            cfg.vault.path = Path(str(vault["path"]).strip()).expanduser()
        if "meetings_subdir" in vault and str(vault["meetings_subdir"]).strip():
            cfg.vault.meetings_subdir = str(vault["meetings_subdir"]).strip()
        if "auto_sync" in vault:
            cfg.vault.auto_sync = bool(vault["auto_sync"])

        rec = body.get("recorder") or {}
        if "backend" in rec:
            backend = str(rec["backend"]).strip()
            if backend not in ("native", "obs"):
                raise ValueError("Geçersiz kayıt motoru (native veya obs olmalı).")
            cfg.recorder.backend = backend
        if "obs_host" in rec and str(rec["obs_host"]).strip():
            cfg.recorder.obs_host = str(rec["obs_host"]).strip()
        if "obs_port" in rec:
            cfg.recorder.obs_port = int(rec["obs_port"])
        if "obs_password" in rec and str(rec["obs_password"]) != "":
            cfg.recorder.obs_password = str(rec["obs_password"])
        if "retention_days" in rec:
            cfg.recorder.retention_days = max(0, int(rec["retention_days"]))
        if "mic_device" in rec:
            cfg.recorder.mic_device = str(rec["mic_device"] or "").strip()
        if "monitor_device" in rec:
            cfg.recorder.monitor_device = str(rec["monitor_device"] or "").strip()
        if "auto_detect_calls" in rec:
            cfg.recorder.auto_detect_calls = bool(rec["auto_detect_calls"])
        if "call_detect_seconds" in rec:
            cfg.recorder.call_detect_seconds = max(2, int(rec["call_detect_seconds"]))

        wh = body.get("whisper") or {}
        if "backend" in wh:
            w_backend = str(wh["backend"]).strip()
            if w_backend not in ("local", "api"):
                raise ValueError("Geçersiz Whisper backend (local veya api olmalı).")
            cfg.whisper.backend = w_backend
        if "profile" in wh:
            profile = str(wh["profile"]).strip()
            valid = {"auto", "custom", *WHISPER_PROFILES.keys()}
            if profile not in valid:
                raise ValueError(f"Geçersiz Whisper profili: {profile}")
            cfg.whisper.profile = profile
        if "model" in wh:
            cfg.whisper.model = str(wh["model"]).strip() if wh["model"] else None
        if "device" in wh:
            cfg.whisper.device = str(wh["device"]).strip() if wh["device"] else None
        if "compute_type" in wh:
            cfg.whisper.compute_type = str(wh["compute_type"]).strip() if wh["compute_type"] else None
        if "vad_filter" in wh:
            cfg.whisper.vad_filter = bool(wh["vad_filter"])
        if "dual_channel" in wh:
            cfg.whisper.dual_channel = bool(wh["dual_channel"])
        if "api_base_url" in wh and str(wh["api_base_url"]).strip():
            cfg.whisper.api_base_url = str(wh["api_base_url"]).strip()
        if "api_model" in wh and str(wh["api_model"]).strip():
            cfg.whisper.api_model = str(wh["api_model"]).strip()
        if "api_key_env" in wh and str(wh["api_key_env"]).strip():
            cfg.whisper.api_key_env = str(wh["api_key_env"]).strip()

        cal = body.get("calendar") or {}
        if "enabled" in cal:
            cfg.calendar.enabled = bool(cal["enabled"])
        if "poll_interval_seconds" in cal:
            cfg.calendar.poll_interval_seconds = max(15, int(cal["poll_interval_seconds"]))
        if "lead_minutes" in cal:
            cfg.calendar.lead_minutes = max(0, int(cal["lead_minutes"]))
        if "only_with_link_or_attendees" in cal:
            cfg.calendar.only_with_link_or_attendees = bool(cal["only_with_link_or_attendees"])

        cl = body.get("claude") or {}
        if "provider" in cl:
            prov = str(cl["provider"]).strip().lower()
            if prov not in SUPPORTED_SUMMARIZERS:
                raise ValueError(f"Geçersiz özetleyici: {prov}")
            cfg.claude.provider = prov
        if "fallback_providers" in cl and isinstance(cl["fallback_providers"], list):
            cleaned: list[str] = []
            for p in cl["fallback_providers"]:
                name = str(p).strip().lower()
                if name and name in SUPPORTED_SUMMARIZERS and name not in cleaned:
                    cleaned.append(name)
            cfg.claude.fallback_providers = cleaned
        if "ollama_base_url" in cl and str(cl["ollama_base_url"]).strip():
            cfg.claude.ollama_base_url = str(cl["ollama_base_url"]).strip()
        if "ollama_model" in cl and str(cl["ollama_model"]).strip():
            cfg.claude.ollama_model = str(cl["ollama_model"]).strip()
        if "api_base_url" in cl and str(cl["api_base_url"]).strip():
            cfg.claude.api_base_url = str(cl["api_base_url"]).strip()
        if "api_model" in cl and str(cl["api_model"]).strip():
            cfg.claude.api_model = str(cl["api_model"]).strip()
        if "api_key_env" in cl and str(cl["api_key_env"]).strip():
            cfg.claude.api_key_env = str(cl["api_key_env"]).strip()
        if "save_draft_on_failure" in cl:
            cfg.claude.save_draft_on_failure = bool(cl["save_draft_on_failure"])

        save_config(cfg, self.config_path)
        return self.build_status_payload()

    def save_google_credentials(self, raw_json: str) -> None:
        try:
            parsed = json.loads(raw_json)
        except json.JSONDecodeError as exc:
            raise ValueError("Geçerli bir JSON dosyası değil.") from exc

        if not isinstance(parsed, dict) or ("installed" not in parsed and "web" not in parsed):
            raise ValueError("Google OAuth Desktop credentials.json biçimi geçersiz ('installed' anahtarı yok).")

        dest = self.controller.cfg.calendar.credentials_file
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(parsed, indent=2), encoding="utf-8")
        try:
            os.chmod(dest, 0o600)
        except OSError:
            pass

    def start_google_login(self) -> None:
        if self.controller.cfg.is_offline:
            raise ValueError("Offline mode is on: Google sign-in is disabled.")
        with self._auth_lock:
            if self._auth_in_progress:
                return
            self._auth_in_progress = True
            self._auth_error = None

        creds = self.controller.cfg.calendar.credentials_file
        token = self.controller.cfg.calendar.token_file

        def _worker() -> None:
            try:
                self._auth_fn(creds, token)
            except Exception as exc:
                with self._auth_lock:
                    self._auth_error = str(exc)
            finally:
                with self._auth_lock:
                    self._auth_in_progress = False

        threading.Thread(target=_worker, daemon=True).start()

    def google_logout(self) -> None:
        token = self.controller.cfg.calendar.token_file
        if token.exists():
            token.unlink()
        with self._auth_lock:
            self._auth_error = None

    def list_recordings(self, limit: int = 25) -> list[dict[str, Any]]:
        """List local audio recordings newest-first with transcript cache status."""
        if not self.recordings_dir.is_dir():
            return []
        entries: list[tuple[float, Path]] = []
        for item in self.recordings_dir.iterdir():
            if item.is_file() and item.suffix.lower() in AUDIO_EXTENSIONS:
                try:
                    entries.append((item.stat().st_mtime, item))
                except OSError:
                    continue
        entries.sort(key=lambda pair: pair[0], reverse=True)
        out: list[dict[str, Any]] = []
        for mtime, path in entries[:limit]:
            cache = path.with_suffix(path.suffix + ".transcript.txt")
            out.append(
                {
                    "filename": path.name,
                    "size_kb": round(path.stat().st_size / 1024, 1),
                    "mtime": int(mtime),
                    "has_transcript": cache.exists(),
                }
            )
        return out

    def resolve_recording_path(self, filename: str) -> Path:
        """Strictly resolve a recording filename inside recordings_dir (blocks path traversal)."""
        clean = filename.strip()
        if not clean or Path(clean).name != clean or "/" in clean or "\\" in clean:
            raise ValueError("Geçersiz kayıt dosya adı.")
        base = self.recordings_dir.resolve()
        candidate = (base / clean).resolve()
        if candidate.parent != base or not candidate.is_file():
            raise ValueError("Kayıt dosyası bulunamadı.")
        if candidate.suffix.lower() not in AUDIO_EXTENSIONS:
            raise ValueError("Desteklenmeyen dosya türü.")
        return candidate

    def _make_handler(self):
        server_ref = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, _format: str, *_args: Any) -> None:  # pragma: no cover - quiet server
                return

            def _send_json(self, status: int, payload: dict[str, Any]) -> None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)

            def _check_csrf_and_origin(self) -> bool:
                origin = self.headers.get("Origin")
                if origin and not (
                    origin.startswith(f"http://127.0.0.1:")
                    or origin.startswith(f"http://localhost:")
                ):
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Origin reddedildi."})
                    return False

                token = self.headers.get("X-CSRF-Token", "")
                if not secrets.compare_digest(token, server_ref.csrf_token):
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Geçersiz CSRF token."})
                    return False
                return True

            def _read_json_body(self) -> dict[str, Any]:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0:
                    return {}
                if length > 256 * 1024:
                    raise ValueError("İstek gövdesi çok büyük.")
                raw = self.rfile.read(length).decode("utf-8")
                data = json.loads(raw) if raw.strip() else {}
                if not isinstance(data, dict):
                    raise ValueError("JSON nesnesi bekleniyor.")
                return data

            def do_GET(self) -> None:
                if self.path in ("/", "/index.html"):
                    html = render_dashboard_html(server_ref.csrf_token).encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(html)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(html)
                    return

                if self.path == "/api/status":
                    self._send_json(HTTPStatus.OK, server_ref.build_status_payload())
                    return

                if self.path == "/api/recordings":
                    self._send_json(HTTPStatus.OK, {"recordings": server_ref.list_recordings()})
                    return

                if self.path == "/api/audio/devices":
                    self._send_json(HTTPStatus.OK, list_audio_devices())
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Bulunamadı."})

            def do_POST(self) -> None:
                if not self._check_csrf_and_origin():
                    return

                try:
                    body = self._read_json_body()
                    if self.path == "/api/config":
                        updated = server_ref.apply_config_update(body)
                        self._send_json(HTTPStatus.OK, updated)
                        return
                    if self.path == "/api/google/credentials":
                        server_ref.save_google_credentials(str(body.get("content", "")))
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return
                    if self.path == "/api/google/login":
                        server_ref.start_google_login()
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return
                    if self.path == "/api/google/logout":
                        server_ref.google_logout()
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return
                    if self.path == "/api/recording/start":
                        title = str(body.get("title", "")).strip() or None
                        started = server_ref.controller.start_recording(title=title)
                        if not started:
                            self._send_json(HTTPStatus.CONFLICT, {"error": "Kayıt veya işleme zaten aktif."})
                            return
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return
                    if self.path == "/api/recording/stop":
                        server_ref.controller.stop_and_process(background=True)
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return
                    if self.path == "/api/recording/toggle":
                        st = server_ref.controller.state
                        if st == PipelineState.IDLE:
                            title = str(body.get("title", "")).strip() or None
                            server_ref.controller.start_recording(title=title)
                            self._send_json(HTTPStatus.OK, {"action": "started"})
                            return
                        if st == PipelineState.RECORDING:
                            server_ref.controller.stop_and_process(background=True)
                            self._send_json(HTTPStatus.OK, {"action": "stopped"})
                            return
                        self._send_json(HTTPStatus.CONFLICT, {"error": "İşleme devam ediyor."})
                        return
                    if self.path == "/api/notes":
                        server_ref.controller.set_live_notes(str(body.get("notes", "")))
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return
                    if self.path == "/api/audio/test":
                        source_id = str(body.get("source_id", "")).strip() or None
                        metrics = measure_audio_level(source_id, duration=2.0)
                        self._send_json(HTTPStatus.OK, metrics)
                        return
                    if self.path == "/api/recordings/reprocess":
                        if server_ref.controller.state != PipelineState.IDLE:
                            self._send_json(HTTPStatus.CONFLICT, {"error": "Kayıt veya işleme zaten aktif."})
                            return
                        rec_path = server_ref.resolve_recording_path(str(body.get("filename", "")))
                        title = str(body.get("title", "")).strip() or None
                        server_ref.controller.reprocess_recording(rec_path, title=title, background=True)
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Bulunamadı."})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

        return _Handler

    def _runtime_file(self) -> Path:
        return self.config_path.parent / "runtime.json"

    def start(self) -> str:
        """Start the HTTP server on a background daemon thread and return its URL."""
        if self._httpd is not None:
            return self.url
        self._httpd = ThreadingHTTPServer((self.host, self.port), self._make_handler())
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        try:
            rt = self._runtime_file()
            rt.parent.mkdir(parents=True, exist_ok=True)
            rt.write_text(
                json.dumps({"url": self.url.rstrip("/"), "csrf": self.csrf_token}),
                encoding="utf-8",
            )
            os.chmod(rt, 0o600)
        except OSError:
            pass
        return self.url

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        try:
            rt = self._runtime_file()
            if rt.exists():
                rt.unlink()
        except OSError:
            pass
