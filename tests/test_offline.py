"""Offline mode must never reach an external summarizer or the network."""

from __future__ import annotations

import socket
from pathlib import Path
from unittest.mock import patch

import pytest

from zabit import cli, summarizer
from zabit.config import AppConfig, load_config, save_config
from zabit.controller import PipelineController
from zabit.models import Segment
from zabit.privacy import is_loopback_url, privacy_status
from zabit.web_ui import WebUIServer
from zabit.privacy import check_recorder_allowed
from types import SimpleNamespace

SUMMARIZERS = [f"summarize_with_{n}" for n in ("claude", "codex", "ollama", "openai_api")]


class _Notifier:
    def info(self, *_args):
        pass


@pytest.fixture
def forbidden():
    """Fail on any summarizer call or socket connection."""
    boom = AssertionError("outbound call in offline mode")
    patches = [patch.object(summarizer, n, side_effect=boom) for n in SUMMARIZERS]
    patches.append(patch.object(socket.socket, "connect", side_effect=boom))
    mocks = [p.start() for p in patches]
    yield mocks
    patch.stopall()


def _cfg(tmp_path: Path) -> AppConfig:
    cfg = AppConfig()
    cfg.vault.path = tmp_path / "vault"
    cfg.vault.path.mkdir()
    cfg.claude.fallback_providers = ["codex", "ollama", "openai-api"]
    cfg.whisper.backend = "api"
    cfg.whisper.profile = "cpu-fast"
    cfg.general.offline = True
    return cfg


def test_controller_writes_draft_without_any_summarizer(tmp_path, forbidden):
    cfg = _cfg(tmp_path)
    backends = []

    def transcribe(resolved, *_args):
        backends.append((resolved.backend, resolved.offline))
        return [Segment(start=0.0, end=1.0, text="secret roadmap")]

    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"x")
    controller = PipelineController(cfg, notifier=_Notifier(), transcribe_fn=transcribe)
    with patch("zabit.vault_writer.run_beyin_sync") as sync:
        controller.reprocess_recording(audio, background=False)

    assert controller.last_error is None
    assert backends == [("local", True)]
    assert "secret roadmap" in controller.last_report.note_path.read_text(encoding="utf-8")
    assert not any(m.called for m in forbidden)
    sync.assert_not_called()


@pytest.mark.parametrize("flag_first", [True, False])
def test_cli_offline_flag(tmp_path, forbidden, capsys, flag_first):
    cfg = _cfg(tmp_path)
    cfg.general.offline = False  # only the flag turns it on
    cfg_path = save_config(cfg, tmp_path / "config.toml")
    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"x")
    audio.with_suffix(".wav.transcript.txt").write_text("hello", encoding="utf-8")

    command = ["process", str(audio), "--dry-run"]
    command = ["--offline", *command] if flag_first else [*command, "--offline"]
    assert cli.main(["--config", str(cfg_path), *command]) == 0

    out = capsys.readouterr().out
    assert "[privacy] Transcript & audio: local" in out
    assert "offline-draft" in out
    assert not any(m.called for m in forbidden)
    assert load_config(cfg_path).general.offline is False


def test_web_toggle_persists_and_blocks_google(tmp_path):
    cfg = AppConfig()
    server = WebUIServer(PipelineController(cfg), config_path=tmp_path / "config.toml")
    server.apply_config_update({"general": {"offline": True}})
    assert load_config(tmp_path / "config.toml").general.offline is True
    with pytest.raises(ValueError):
        server.start_google_login()


def test_forced_offline_is_not_saved_or_undone_by_ui(tmp_path):
    cfg = AppConfig(offline_forced=True)
    server = WebUIServer(PipelineController(cfg), config_path=tmp_path / "config.toml")
    status = server.apply_config_update({"general": {"offline": False}})
    assert status["privacy"]["offline"] and status["privacy"]["forced"]
    assert load_config(tmp_path / "config.toml").general.offline is False


def test_privacy_labels():
    cfg = AppConfig()
    assert privacy_status(cfg)["label"] == "External LLM API: claude, codex"
    cfg.claude.provider, cfg.claude.fallback_providers = "ollama", []
    assert privacy_status(cfg)["label"] == "Transcript & audio: local"
    cfg.claude.ollama_model = "gpt-oss:120b-cloud"
    assert privacy_status(cfg)["external"]
    assert is_loopback_url("http://127.0.0.1:11434")
    assert not is_loopback_url("https://localhost.example.com/v1")
def test_offline_blocks_remote_obs():
    cfg = AppConfig()
    cfg.general.offline = True
    cfg.recorder.backend = "obs"
    cfg.recorder.obs_host = "192.168.1.100"

    with pytest.raises(ValueError, match="remote OBS host"):
        check_recorder_allowed(cfg)



def test_cli_offline_disables_vault_sync(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)
    cfg.general.offline = True
    cfg_path = save_config(cfg, tmp_path / "config.toml")

    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"x")
    audio.with_suffix(".wav.transcript.txt").write_text(
        "hello", encoding="utf-8"
    )

    captured = {}

    def fake_write_to_vault(*args, **kwargs):
        captured["do_sync"] = kwargs.get("do_sync")
        return SimpleNamespace(
            note_path=tmp_path / "note.md",
            queue_path=None,
            tasks_added=0,
            sync_message="Skipped",
        )

    monkeypatch.setattr(cli, "write_to_vault", fake_write_to_vault)

    assert cli.main([
        "--config", str(cfg_path),
        "process", str(audio),
    ]) == 0

    assert captured["do_sync"] is False