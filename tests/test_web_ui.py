"""Tests for the local 127.0.0.1 Web UI server, CSRF/Origin checks, Google auth, and Whisper config."""

import json
import time
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from zabit.config import AppConfig, CalendarConfig, VaultConfig, load_config
from zabit.controller import PipelineController
from zabit.models import SummaryResult
from zabit.recorders.base import RecordingSession
from zabit.web_ui import WebUIServer


GOOGLE_CLIENT = {
    "installed": {
        "client_id": "1-a.apps.googleusercontent.com",
        "client_secret": "s",
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
    }
}


class _QuietNotifier:
    def info(self, title: str, body: str) -> None:
        return

    def prompt_start_recording(self, meeting_title: str, time_label: str) -> bool:
        return False


class _StubRecorder:
    def __init__(self, out: Path):
        self._out = out
        self.is_recording = False

    def start(self, output_path: Path | None = None) -> RecordingSession:
        self.is_recording = True
        return RecordingSession(
            output_path=self._out,
            backend="stub",
            started_at=datetime.now(),
            channels=2,
        )

    def stop(self) -> Path:
        self.is_recording = False
        self._out.write_bytes(b"RIFF0000WAVE")
        return self._out


def test_web_ui_rejects_non_loopback_host(tmp_path: Path):
    cfg = AppConfig(vault=VaultConfig(path=tmp_path, auto_sync=False))
    ctrl = PipelineController(cfg, notifier=_QuietNotifier())
    with pytest.raises(ValueError, match="127.0.0.1"):
        WebUIServer(ctrl, host="0.0.0.0")


def test_web_ui_status_csrf_config_and_google_flow(tmp_path: Path):
    creds_path = tmp_path / "credentials.json"
    token_path = tmp_path / "token.json"
    cfg_path = tmp_path / "config.toml"

    cfg = AppConfig(
        vault=VaultConfig(path=tmp_path, auto_sync=False),
        calendar=CalendarConfig(credentials_file=creds_path, token_file=token_path),
    )
    ctrl = PipelineController(
        cfg,
        notifier=_QuietNotifier(),
        recorder_factory=lambda _c: _StubRecorder(tmp_path / "rec.wav"),
    )

    def fake_auth(c_path: Path, t_path: Path) -> None:
        assert c_path.exists()
        t_path.write_text('{"token":"fake"}', encoding="utf-8")

    server = WebUIServer(ctrl, config_path=cfg_path, port=0, auth_fn=fake_auth)
    base_url = server.start().rstrip("/")

    try:
        with httpx.Client(base_url=base_url, timeout=5.0) as client:
            # 1. Dashboard HTML embeds CSRF token
            r_html = client.get("/")
            assert r_html.status_code == 200
            assert server.csrf_token in r_html.text

            # 2. Status JSON exposes hardware, profiles, google state
            r_status = client.get("/api/status")
            assert r_status.status_code == 200
            st = r_status.json()
            assert st["state"] == "idle"
            assert st["google"]["has_credentials"] is False
            assert st["google"]["is_authenticated"] is False
            assert any(p["name"] == "gpu-fast" for p in st["profiles"])

            # 3. POST without CSRF token or with evil Origin must fail with 403
            r_no_csrf = client.post("/api/config", json={"whisper": {"profile": "gpu-fast"}})
            assert r_no_csrf.status_code == 403

            r_bad_origin = client.post(
                "/api/config",
                headers={"X-CSRF-Token": server.csrf_token, "Origin": "https://evil.example"},
                json={"whisper": {"profile": "gpu-fast"}},
            )
            assert r_bad_origin.status_code == 403

            headers = {"X-CSRF-Token": server.csrf_token}

            # 4. Valid config update persists Whisper profile & OBS recorder to config.toml
            r_cfg = client.post(
                "/api/config",
                headers=headers,
                json={
                    "whisper": {"backend": "local", "profile": "gpu-fast", "vad_filter": True},
                    "recorder": {"backend": "obs", "obs_host": "127.0.0.1", "obs_port": 4455},
                },
            )
            assert r_cfg.status_code == 200
            assert r_cfg.json()["config"]["whisper"]["profile"] == "gpu-fast"
            reloaded = load_config(cfg_path)
            assert reloaded.whisper.profile == "gpu-fast"
            assert reloaded.recorder.backend == "obs"

            # 5. Google credentials upload validates JSON structure
            r_bad_cred = client.post(
                "/api/google/credentials",
                headers=headers,
                json={"content": '{"not_oauth": true}'},
            )
            assert r_bad_cred.status_code == 400

            # A placeholder is not "ready": neither uploaded nor already on disk.
            placeholder = json.dumps({"installed": {"client_id": "x", "client_secret": "x"}})
            r_fake = client.post("/api/google/credentials", headers=headers, json={"content": placeholder})
            assert r_fake.status_code == 400 and not creds_path.exists()
            creds_path.write_text(placeholder, encoding="utf-8")
            google = client.get("/api/status").json()["google"]
            assert (google["has_credentials"], google["credentials_unusable"]) == (False, True)
            assert client.post("/api/google/login", headers=headers, json={}).status_code == 400
            web = client.post("/api/google/credentials", headers=headers, json={"content": '{"web": {}}'})
            assert web.status_code == 400 and "web" in web.json()["error"]

            r_good_cred = client.post(
                "/api/google/credentials",
                headers=headers,
                json={"content": json.dumps(GOOGLE_CLIENT)},
            )
            assert r_good_cred.status_code == 200
            assert creds_path.exists()

            # 6. Google login runs fake_auth in background and creates token.json
            r_login = client.post("/api/google/login", headers=headers, json={})
            assert r_login.status_code == 200
            for _ in range(30):
                if token_path.exists():
                    break
                time.sleep(0.05)
            assert token_path.exists()
            assert client.get("/api/status").json()["google"]["is_authenticated"] is True

            # 7. Google logout removes token.json
            r_logout = client.post("/api/google/logout", headers=headers, json={})
            assert r_logout.status_code == 200
            assert not token_path.exists()

            # 8. Manual recording start via API
            r_rec = client.post("/api/recording/start", headers=headers, json={"title": "UI Test"})
            assert r_rec.status_code == 200
            assert client.get("/api/status").json()["state"] == "recording"
    finally:
        server.stop()


def test_web_ui_recordings_list_and_reprocess_security(tmp_path: Path):
    rec_dir = tmp_path / "recordings"
    rec_dir.mkdir()
    sample_wav = rec_dir / "2026-12-03-demo.wav"
    sample_wav.write_bytes(b"RIFF0000WAVE")
    sample_cache = rec_dir / "2026-12-03-demo.wav.transcript.txt"
    sample_cache.write_text("[00:01] Alice: Reprocess test.", encoding="utf-8")

    cfg = AppConfig(vault=VaultConfig(path=tmp_path / "vault", auto_sync=False))
    ctrl = PipelineController(
        cfg,
        notifier=_QuietNotifier(),
        summarize_fn=lambda _tr, _meta, _proj: SummaryResult(
            project="inbox",
            summary_markdown="## Executive Summary\n- Reprocessed ok.",
            provider_used="codex",
        ),
    )
    server = WebUIServer(ctrl, recordings_dir=rec_dir, port=0)
    base_url = server.start().rstrip("/")

    try:
        with httpx.Client(base_url=base_url, timeout=5.0) as client:
            r_list = client.get("/api/recordings")
            assert r_list.status_code == 200
            recs = r_list.json()["recordings"]
            assert len(recs) == 1
            assert recs[0]["filename"] == "2026-12-03-demo.wav"
            assert recs[0]["has_transcript"] is True

            headers = {"X-CSRF-Token": server.csrf_token}
            # Path traversal must be rejected
            r_trav = client.post(
                "/api/recordings/reprocess",
                headers=headers,
                json={"filename": "../secret.wav"},
            )
            assert r_trav.status_code == 400

            # Valid reprocess reuses cached transcript and writes vault note
            r_ok = client.post(
                "/api/recordings/reprocess",
                headers=headers,
                json={"filename": "2026-12-03-demo.wav"},
            )
            assert r_ok.status_code == 200
            for _ in range(40):
                if ctrl.last_report is not None:
                    break
                time.sleep(0.05)
            assert ctrl.last_report is not None
            assert ctrl.last_report.note_path.exists()
    finally:
        server.stop()


def test_status_payload_caches_hardware_between_polls(tmp_path, monkeypatch):
    """The panel polls /api/status every 2.5s and each detection spawns nvidia-smi.

    Measured before the cache: a live nvidia-smi process was caught in 24 of 80
    samples across six polls. Hardware does not change at that rate, so the
    report is reused inside HARDWARE_CACHE_SECONDS and re-read after it.
    """
    from zabit import web_ui as web_ui_module

    cfg = AppConfig(vault=VaultConfig(path=tmp_path, auto_sync=False))
    ctrl = PipelineController(
        cfg,
        notifier=_QuietNotifier(),
        recorder_factory=lambda _c: _StubRecorder(tmp_path / "rec.wav"),
    )
    server = WebUIServer(ctrl, config_path=tmp_path / "config.toml", port=0)

    real_detect = web_ui_module.detect_hardware
    calls = {"n": 0}

    def counting_detect(claude_command: str):
        calls["n"] += 1
        return real_detect(claude_command)

    monkeypatch.setattr(web_ui_module, "detect_hardware", counting_detect)

    first = server._cached_hardware("claude")
    for _ in range(5):
        again = server._cached_hardware("claude")
        assert again is first
    assert calls["n"] == 1, "cache must collapse repeated polls into one detection"

    # Age the cache past its window: the next poll must detect again.
    server._hw_cache_at -= web_ui_module.HARDWARE_CACHE_SECONDS + 1.0
    server._cached_hardware("claude")
    assert calls["n"] == 2, "cache must expire, otherwise newly installed tools never appear"


def test_a_rejected_request_still_delivers_its_reply(tmp_path: Path):
    """A 403 must reach the client, body and all.

    Root cause found on 28 Dec: `do_POST` answered a bad CSRF token without
    reading the request body, so the kernel sent RST instead of FIN when the
    connection closed and the client lost the reply mid-read
    (`WinError 10053`). It failed about five times in forty, and never once
    when the same request carried no body, which is what identified it.

    The cost was not the flaky test. A panel whose token had gone stale, which
    is exactly when this path runs, got a transport error instead of
    "Geçersiz CSRF token" and could not say what was wrong.

    One rejection reproduces it only sometimes, so this sends many: with the
    body left unread the chance of getting through all of them is about two in
    a hundred.
    """
    cfg = AppConfig()
    cfg.vault.path = tmp_path / "vault"
    controller = PipelineController(
        cfg,
        notifier=_QuietNotifier(),
        recorder_factory=lambda _c: _StubRecorder(tmp_path / "rec.wav"),
    )
    server = WebUIServer(controller, config_path=tmp_path / "config.toml", port=0)
    base_url = server.start()
    try:
        with httpx.Client(base_url=base_url, timeout=5.0) as client:
            govde = {"whisper": {"profile": "gpu-fast"}, "dolgu": "x" * 4096}
            for i in range(25):
                r = client.post("/api/config", json=govde)  # no CSRF header
                assert r.status_code == 403, f"{i}. istek {r.status_code} dondu"
                assert "CSRF" in r.json()["error"], f"{i}. istekte hata metni gelmedi"
    finally:
        server.stop()


def test_sending_a_reply_consumes_the_request_body(tmp_path: Path):
    """The mechanism behind the test above, measured without the network.

    `test_a_rejected_request_still_delivers_its_reply` exercises the real
    sockets but only catches this regression about half the time, because the
    RST is a race. This one is deterministic: it calls the handler's own
    `_send_json` with a body waiting in the read buffer and checks the buffer
    is empty afterwards. Both are kept: one measures the behaviour the user
    sees, the other the mechanism that produces it.
    """
    import io as _io

    cfg = AppConfig()
    cfg.vault.path = tmp_path / "vault"
    controller = PipelineController(cfg, notifier=_QuietNotifier())
    server = WebUIServer(controller, config_path=tmp_path / "config.toml", port=0)
    Handler = server._make_handler()

    sahte = Handler.__new__(Handler)  # no socket: only the two methods are used
    govde = b"x" * 4096
    sahte.rfile = _io.BytesIO(govde)
    sahte.wfile = _io.BytesIO()
    sahte.headers = {"Content-Length": str(len(govde))}
    sahte._body_read = False
    sahte.send_response = lambda *_a, **_k: None
    sahte.send_header = lambda *_a, **_k: None
    sahte.end_headers = lambda: None

    Handler._send_json(sahte, 403, {"error": "Geçersiz CSRF token."})

    assert sahte.rfile.read() == b"", "yanit gonderilirken istek govdesi okunmadan kaldi"
    assert sahte._body_read is True


def test_a_body_that_was_already_read_is_not_drained_twice(tmp_path: Path):
    """Draining must not eat what follows on a reused connection."""
    import io as _io

    cfg = AppConfig()
    cfg.vault.path = tmp_path / "vault"
    controller = PipelineController(cfg, notifier=_QuietNotifier())
    server = WebUIServer(controller, config_path=tmp_path / "config.toml", port=0)
    Handler = server._make_handler()

    sahte = Handler.__new__(Handler)
    sonraki_istek = b"GET /api/status HTTP/1.0\r\n\r\n"
    sahte.rfile = _io.BytesIO(sonraki_istek)
    sahte.wfile = _io.BytesIO()
    sahte.headers = {"Content-Length": "4096"}
    sahte._body_read = True  # the handler already read this request's body
    sahte.send_response = lambda *_a, **_k: None
    sahte.send_header = lambda *_a, **_k: None
    sahte.end_headers = lambda: None

    Handler._send_json(sahte, 200, {"ok": True})

    assert sahte.rfile.read() == sonraki_istek, "sonraki istek yutuldu"
