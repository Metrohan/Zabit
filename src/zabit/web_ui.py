"""Localhost-only HTTP control panel and API for zabit."""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import socket
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

from zabit import controller as controller_module
from zabit.meeting_types import clean_types, remove_type, save_type
from zabit.audio_devices import list_audio_devices, measure_audio_level, test_output_device
from zabit.calendar_watcher import (
    authenticate_google_calendar,
    google_client_problem,
    has_google_client,
)
from zabit import datastore
from zabit.config import WHISPER_PROFILES, default_config_dir, default_config_path, default_data_dir, save_config
from zabit.controller import PipelineController, PipelineState
from zabit.hardware import HardwareReport, detect_hardware
from zabit.night_panel import NightPanel, read_asset, render_night_html
from zabit.privacy import is_loopback_url, privacy_status
from zabit.retention import AUDIO_EXTENSIONS, is_empty_side_file
from zabit.summarizer import SUPPORTED_SUMMARIZERS
from zabit.web_page import render_dashboard_html

# Panel /api/status'u 2,5 saniyede bir cagiriyor; donanim o hizda degismez.
HARDWARE_CACHE_SECONDS = 30.0


# How much of an unwanted request body is read before the connection is let
# go: enough to cover the panel's own requests, far below the 256 KiB the JSON
# reader accepts, so a huge body is refused rather than absorbed.
_MAX_DRAIN_BYTES = 1024 * 1024


class _SingleInstanceHTTPServer(ThreadingHTTPServer):
    """HTTP server that refuses to share its port with a second daemon.

    On Windows SO_REUSEADDR does not mean "reuse a port in TIME_WAIT", it means
    "let another socket bind the same port", so a second `zabit daemon` came up
    without an error and both processes listened on 8765. Requests then landed
    on whichever the OS picked: measured on 28 Dec with four daemons alive,
    GET /api/status answered from none of them and toggle was refused with a
    stale CSRF token from runtime.json. POSIX keeps the reuse it needs for a
    quick restart.
    """

    allow_reuse_address = os.name != "nt"

    def server_bind(self) -> None:  # pragma: no cover - exercised by the OS
        if os.name == "nt":
            with contextlib.suppress(OSError, AttributeError):
                self.socket.setsockopt(
                    socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1  # type: ignore[attr-defined]
                )
        super().server_bind()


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
        daemon: Any = None,
    ) -> None:
        if host not in ("127.0.0.1", "localhost"):
            raise ValueError("Web UI güvenlik gereği yalnızca 127.0.0.1 üzerinde dinleyebilir.")
        self.controller = controller
        self.config_path = config_path or default_config_path()
        self.recordings_dir = recordings_dir or (
            controller.cfg.resolve_data_dir() / "recordings"
        )
        self.host = host
        self.port = port
        self._auth_fn = auth_fn
        self.daemon = daemon
        self.csrf_token = secrets.token_urlsafe(24)
        # Not a secret, unlike the token: a page compares it with the one it was
        # rendered with, and a difference means the page is from another run.
        self.instance_id = secrets.token_hex(8)

        self._auth_lock = threading.Lock()
        self._auth_in_progress = False
        self._auth_error: str | None = None

        self._hw_cache: HardwareReport | None = None
        self._hw_cache_at = 0.0

        self.night = NightPanel(self)
        # Set by `zabit ui` when it owns a window: brings a hidden one back.
        self.show_window: Callable[[], bool] | None = None
        # Opens a window for a Zabit that has none of its own (the daemon).
        self.open_viewer: Callable[[], None] | None = None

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

    def request_attention(self) -> None:
        """Put the panel in front of the person: a question is waiting there."""
        show = self.show_window
        if show is not None and show():
            return
        if self.open_viewer is not None:
            self.open_viewer()

    def build_status_payload(self) -> dict[str, Any]:
        cfg = self.controller.cfg
        hw = self._cached_hardware(cfg.claude.command)
        resolved = cfg.resolve_whisper(gpu=hw.gpu, detect_gpu=False)

        with self._auth_lock:
            auth_in_progress = self._auth_in_progress
            auth_error = self._auth_error

        last_rep = self.controller.last_report
        watch: dict[str, Any] | None = None
        if self.daemon is not None:
            last = float(getattr(self.daemon, "last_call_check", 0.0) or 0.0)
            watch = {
                "checks": int(getattr(self.daemon, "call_checks", 0)),
                "seconds_since_check": round(time.time() - last, 1) if last else None,
                "seen_apps": list(getattr(self.daemon, "last_seen_apps", [])),
            }
        return {
            "instance_id": self.instance_id,
            "call_watch": watch,
            "state": self.controller.state.value,
            "processing_stage": self.controller.processing_stage,
            # Can be above zero while "state" is "recording": the last meeting
            # is still being summarised while this one records.
            "processing_count": self.controller.processing_count,
            "live_notes": self.controller.live_notes,
            "privacy": privacy_status(cfg),
            "last_error": self.controller.last_error,
            "channel_levels": self.controller.last_channel_levels,
            # Numbers for the live meter, from the same two measurements the
            # text report uses, so the bar and the sentence cannot disagree.
            "channel_meters": self.controller.channel_meters,
            # The shell's orphan scan needs to know which file is live, or it
            # reports the meeting being recorded as an unprocessed recording.
            "active_recording": (
                str(self.controller.active_recording_path)
                if self.controller.active_recording_path is not None
                else None
            ),
            "busy_recordings": [str(p) for p in self.controller.busy_recording_paths],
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
                "has_credentials": has_google_client(cfg.calendar.credentials_file),
                "credentials_unusable": cfg.calendar.credentials_file.exists()
                and not has_google_client(cfg.calendar.credentials_file),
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
                    "ask_meeting_type": cfg.general.ask_meeting_type,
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
                    "auto_start_calls": cfg.recorder.auto_start_calls,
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

    def build_levels_payload(self) -> dict[str, Any]:
        """The meter alone, cheap enough to be asked several times a second.

        The full status walks the hardware report and the whole configuration;
        a bar that follows a voice cannot wait 2.5 seconds between readings.
        """
        return {
            "instance_id": self.instance_id,
            "state": self.controller.state.value,
            "channel_meters": self.controller.channel_meters,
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
        if "ask_meeting_type" in gen:
            cfg.general.ask_meeting_type = bool(gen["ask_meeting_type"])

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
        if "auto_start_calls" in rec:
            cfg.recorder.auto_start_calls = bool(rec["auto_start_calls"])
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
        # Turned on here, the calendar used to stay unwatched until a restart.
        if self.daemon is not None and hasattr(self.daemon, "ensure_calendar_poller"):
            self.daemon.ensure_calendar_poller()
        if cal:
            self.night.forget_calendar()
        return self.build_status_payload()

    def save_google_credentials(self, raw_json: str) -> None:
        try:
            parsed = json.loads(raw_json)
        except json.JSONDecodeError as exc:
            raise ValueError("Geçerli bir JSON dosyası değil.") from exc

        problem = google_client_problem(parsed)
        if problem:
            raise ValueError(problem)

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
        if not has_google_client(self.controller.cfg.calendar.credentials_file):
            raise ValueError("Önce Google Cloud'dan indirdiğin kimlik dosyasını yükle.")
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
                self._calendar_sign_in_changed()
            except Exception as exc:
                with self._auth_lock:
                    self._auth_error = str(exc)
            finally:
                with self._auth_lock:
                    self._auth_in_progress = False

        threading.Thread(target=_worker, daemon=True).start()

    def _calendar_sign_in_changed(self) -> None:
        self.night.forget_calendar()
        watcher = getattr(self.daemon, "watcher", None)
        if hasattr(watcher, "forget_service"):
            watcher.forget_service()

    def google_logout(self) -> None:
        token = self.controller.cfg.calendar.token_file
        if token.exists():
            token.unlink()
        self._calendar_sign_in_changed()
        with self._auth_lock:
            self._auth_error = None

    def list_recordings(self, limit: int = 25) -> list[dict[str, Any]]:
        """List local audio recordings newest-first with transcript cache status."""
        if not self.recordings_dir.is_dir():
            return []
        entries: list[tuple[float, Path]] = []
        for item in self.recordings_dir.iterdir():
            if (
                item.is_file()
                and item.suffix.lower() in AUDIO_EXTENSIONS
                and not is_empty_side_file(item)
            ):
                try:
                    entries.append((item.stat().st_mtime, item))
                except OSError:
                    continue
        entries.sort(key=lambda pair: pair[0], reverse=True)
        out: list[dict[str, Any]] = []
        for mtime, path in entries[:limit]:
            cache = datastore.transcript_path(path, self.controller.cfg.resolve_data_dir())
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

            # Set once this request's body has been read, so draining it a
            # second time cannot swallow the next request on the connection.
            _body_read = False

            def handle_one_request(self) -> None:  # pragma: no cover - per-request reset
                self._body_read = False
                super().handle_one_request()

            def _drain_request_body(self) -> None:
                """Read and discard a request body nobody asked for.

                A reply written while the request body still sits unread in the
                socket makes the kernel send RST instead of FIN when the
                connection closes, and the client loses the reply it was in the
                middle of reading. Measured on 28 Dec: a CSRF rejection whose
                request carried a body failed five times in forty with
                `WinError 10053`, and the same rejection with an empty body
                failed none in forty. The user-visible cost is not the test: a
                panel holding a stale token got a transport error instead of
                "Geçersiz CSRF token", which is exactly when the message is
                needed.
                """
                if self._body_read:
                    return
                self._body_read = True
                try:
                    kalan = int(self.headers.get("Content-Length", "0") or 0)
                except ValueError:
                    return
                # A cap, because a rejected request is not owed unlimited
                # reading; past it the connection closes hard, which is the
                # right answer to a body that large.
                kalan = min(kalan, _MAX_DRAIN_BYTES)
                while kalan > 0:
                    parca = self.rfile.read(min(65536, kalan))
                    if not parca:
                        break
                    kalan -= len(parca)

            def _send_json(self, status: int, payload: dict[str, Any]) -> None:
                self._drain_request_body()
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)

            def _send_bytes(self, raw: bytes, kind: str) -> None:
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", kind)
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
                self._body_read = True
                raw = self.rfile.read(length).decode("utf-8")
                data = json.loads(raw) if raw.strip() else {}
                if not isinstance(data, dict):
                    raise ValueError("JSON nesnesi bekleniyor.")
                return data

            def do_GET(self) -> None:
                url = urlsplit(self.path)
                if url.path == "/classic":
                    html = render_dashboard_html(
                        server_ref.csrf_token, server_ref.instance_id
                    ).encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(html)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(html)
                    return

                # "/night" was the address while this panel was the second one.
                if url.path in ("/", "/index.html", "/night"):
                    self._send_bytes(
                        render_night_html(server_ref.csrf_token, server_ref.instance_id),
                        "text/html; charset=utf-8",
                    )
                    return

                if url.path.startswith("/night/"):
                    asset = read_asset(url.path[len("/night/"):])
                    if asset is not None:
                        self._send_bytes(*asset)
                        return

                if url.path == "/api/night/live":
                    since = parse_qs(url.query).get("since", ["0"])[0]
                    self._send_json(
                        HTTPStatus.OK, server_ref.night.live(int(since) if since.isdigit() else 0)
                    )
                    return

                if self.path == "/api/night/status":
                    self._send_json(HTTPStatus.OK, server_ref.night.status())
                    return

                if self.path == "/api/meeting/pending":
                    self._send_json(HTTPStatus.OK, {"awaiting": server_ref.controller.awaiting_type})
                    return

                if self.path == "/api/night/recordings":
                    self._send_json(HTTPStatus.OK, {"recordings": server_ref.night.recordings()})
                    return

                if self.path == "/api/night/devices":
                    self._send_json(HTTPStatus.OK, server_ref.night.devices())
                    return

                if self.path == "/api/status":
                    self._send_json(HTTPStatus.OK, server_ref.build_status_payload())
                    return

                if self.path == "/api/levels":
                    self._send_json(HTTPStatus.OK, server_ref.build_levels_payload())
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
                    if self.path == "/api/window/show":
                        show = server_ref.show_window
                        self._send_json(HTTPStatus.OK, {"shown": bool(show and show())})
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
                            self._send_json(HTTPStatus.CONFLICT, {"error": "Kayıt zaten sürüyor."})
                            return
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return
                    if self.path == "/api/recording/stop":
                        server_ref.controller.stop_and_process(background=True)
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return
                    if self.path == "/api/meeting/types":
                        types = clean_types(body.get("types"))
                        recording = str(body.get("recording") or "").strip() or None
                        if not server_ref.controller.set_meeting_types(types, recording):
                            self._send_json(
                                HTTPStatus.CONFLICT, {"error": "Bu kayıt için tür seçilemiyor."}
                            )
                            return
                        self._send_json(HTTPStatus.OK, {"ok": True, "types": types})
                        return
                    if self.path in ("/api/meeting/catalog", "/api/meeting/catalog/remove"):
                        data_dir = server_ref.controller.cfg.resolve_data_dir()
                        key = str(body.get("key") or "").strip()
                        if self.path.endswith("/remove"):
                            remove_type(data_dir, key)
                        else:
                            key = save_type(
                                data_dir,
                                key=key or None,
                                name=body.get("name"),
                                about=body.get("about"),
                                sections=body.get("sections"),
                            )
                        self._send_json(HTTPStatus.OK, {"ok": True, "key": key})
                        return
                    if self.path == "/api/recordings/open":
                        # The folder of one recording's notes, or of the last note written.
                        name = str(body.get("filename") or "").strip()
                        if name:
                            folder = server_ref.night.note_folder(server_ref.resolve_recording_path(name))
                        else:
                            folder = server_ref.night.last_note_folder()
                        if folder is None or not controller_module.open_document(folder):
                            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Açılacak not klasörü bulunamadı."})
                            return
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return
                    if self.path == "/api/recording/cancel":
                        if server_ref.controller.cancel_recording(background=True) is None:
                            self._send_json(HTTPStatus.CONFLICT, {"error": "Kayıt sürmüyor."})
                            return
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return
                    if self.path == "/api/recording/toggle":
                        if server_ref.controller.state == PipelineState.RECORDING:
                            server_ref.controller.stop_and_process(background=True)
                            self._send_json(HTTPStatus.OK, {"action": "stopped"})
                            return
                        # Idle, or still summarising the last meeting: both can record.
                        title = str(body.get("title", "")).strip() or None
                        if not server_ref.controller.start_recording(title=title):
                            self._send_json(HTTPStatus.CONFLICT, {"error": "Kayıt başlatılamadı, tekrar dene."})
                            return
                        self._send_json(HTTPStatus.OK, {"action": "started"})
                        return
                    if self.path == "/api/notes":
                        server_ref.controller.set_live_notes(str(body.get("notes", "")))
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return
                    if self.path == "/api/marks/add":
                        mark = server_ref.controller.add_mark(str(body.get("label", "")))
                        if mark is None:
                            self._send_json(HTTPStatus.CONFLICT, {"error": "Kayıt sürmüyor."})
                            return
                        self._send_json(HTTPStatus.OK, mark)
                        return
                    if self.path in ("/api/marks/rename", "/api/marks/remove"):
                        mark_id = int(body.get("id", 0))
                        done = (
                            server_ref.controller.rename_mark(mark_id, str(body.get("label", "")))
                            if self.path.endswith("rename")
                            else server_ref.controller.remove_mark(mark_id)
                        )
                        if not done:
                            self._send_json(HTTPStatus.NOT_FOUND, {"error": "İşaret bulunamadı."})
                            return
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return
                    if self.path == "/api/error/dismiss":
                        server_ref.controller.dismiss_error()
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return
                    if self.path == "/api/error/retry":
                        server_ref.night.retry_failed()
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return
                    if self.path == "/api/audio/test":
                        # The recorder owns the audio devices while it runs.
                        if server_ref.controller.state == PipelineState.RECORDING:
                            self._send_json(
                                HTTPStatus.CONFLICT,
                                {"error": "Kayıt sürerken deneme yapılamaz, seviyeler zaten görünüyor."},
                            )
                            return
                        source_id = str(body.get("source_id", "")).strip() or None
                        metrics = measure_audio_level(source_id, duration=2.0)
                        self._send_json(HTTPStatus.OK, metrics)
                        return
                    if self.path == "/api/audio/test-output":
                        if server_ref.controller.state == PipelineState.RECORDING:
                            self._send_json(
                                HTTPStatus.CONFLICT,
                                {"error": "Kayıt sürerken deneme yapılamaz, ses kayda karışırdı."},
                            )
                            return
                        monitor_id = str(body.get("monitor_id", "")).strip() or None
                        self._send_json(HTTPStatus.OK, test_output_device(monitor_id, duration=2.0))
                        return
                    if self.path == "/api/recordings/reprocess":
                        # With the kinds named there is nothing to ask, so it may line up
                        # behind work under way; without them it starts only when idle.
                        types = clean_types(body.get("types"))
                        if server_ref.controller.state != PipelineState.IDLE and not types:
                            self._send_json(HTTPStatus.CONFLICT, {"error": "Kayıt veya işleme zaten aktif."})
                            return
                        rec_path = server_ref.resolve_recording_path(str(body.get("filename", "")))
                        title = str(body.get("title", "")).strip() or None
                        started = server_ref.controller.reprocess_recording(
                            rec_path, title=title, background=True, types=types, queue=bool(types)
                        )
                        if started is None:
                            self._send_json(HTTPStatus.CONFLICT, {"error": "Bu kayıt zaten işleniyor."})
                            return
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
        try:
            self._httpd = _SingleInstanceHTTPServer((self.host, self.port), self._make_handler())
        except OSError as exc:
            raise RuntimeError(
                f"{self.host}:{self.port} zaten dinleniyor: başka bir zabit daemon/ui çalışıyor olabilir. "
                "Çalışanı kullan ya da kapat; ikinci bir kopya portu paylaşıp istekleri böler."
            ) from exc
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        self.night.start()
        self.controller.on_attention = self.request_attention
        self.controller.resume_type_questions()
        try:
            rt = self._runtime_file()
            rt.parent.mkdir(parents=True, exist_ok=True)
            rt.write_text(
                json.dumps(
                    {
                        "url": self.url.rstrip("/"),
                        "csrf": self.csrf_token,
                        "pid": os.getpid(),
                    }
                ),
                encoding="utf-8",
            )
            os.chmod(rt, 0o600)
        except OSError:
            pass
        return self.url

    def stop(self) -> None:
        self.night.stop()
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
