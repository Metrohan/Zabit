"""Single source of truth for what may leave this machine."""

from __future__ import annotations

import ipaddress
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

if TYPE_CHECKING:
    from zabit.config import AppConfig


def is_loopback_url(url: str) -> bool:
    """True only when the host is this machine (no DNS lookup, no substring match)."""
    host = (urlparse(url if "//" in url else f"//{url}").hostname or "").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def privacy_status(cfg: AppConfig) -> dict[str, Any]:
    """Describe where transcripts (and audio) go with the current settings."""
    llm: list[str] = []
    audio: str | None = None
    if not cfg.is_offline:
        cl = cfg.claude
        chain = [p.strip().lower() for p in [cl.provider, *cl.fallback_providers] if p.strip()]
        for name in dict.fromkeys(chain or ["claude"]):
            # Ollama forwards "-cloud" / ":cloud" models to remote servers, even via localhost.
            ollama_remote = name == "ollama" and (
                not is_loopback_url(cl.ollama_base_url)
                or cl.ollama_model.endswith(("-cloud", ":cloud"))
            )
            api_remote = name == "openai-api" and not is_loopback_url(cl.api_base_url)
            if name in ("claude", "codex") or ollama_remote or api_remote:
                llm.append(name)
        if cfg.whisper.backend == "api" and not is_loopback_url(cfg.whisper.api_base_url):
            audio = urlparse(cfg.whisper.api_base_url).hostname or cfg.whisper.api_base_url

    parts = []
    if llm:
        # Every provider in the fallback chain can receive the transcript, so list them all.
        parts.append(f"External LLM API: {', '.join(llm)}")
    if audio:
        parts.append(f"External audio API: {audio}")
    return {
        "offline": cfg.is_offline,
        "forced": cfg.offline_forced,
        "external": bool(parts),
        "llm_providers": llm,
        "audio_api": audio,
        "label": " + ".join(parts) or "Transcript & audio: local",
    }


def check_recorder_allowed(cfg: AppConfig) -> None:
    """Offline mode permits OBS only on this machine."""
    rec = cfg.recorder
    if cfg.is_offline and rec.backend == "obs" and not is_loopback_url(rec.obs_host):
        raise ValueError(f"Offline mode: remote OBS host {rec.obs_host!r} is not allowed.")
