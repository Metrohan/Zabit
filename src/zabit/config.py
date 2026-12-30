"""Cross-platform configuration management and Whisper profile resolution."""

from __future__ import annotations

import os
import platform
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import tomli_w

from zabit.hardware import GpuInfo, detect_nvidia_gpu, recommend_profile_for_gpu


@dataclass(frozen=True, slots=True)
class WhisperProfile:
    name: str
    model: str
    device: str
    compute_type: str
    description: str


WHISPER_PROFILES: dict[str, WhisperProfile] = {
    "cpu-fast": WhisperProfile(
        name="cpu-fast",
        model="small",
        device="cpu",
        compute_type="int8",
        description="CPU-only laptops (e.g. Intel i5-12500): fast, ~500 MB RAM",
    ),
    "cpu-balanced": WhisperProfile(
        name="cpu-balanced",
        model="medium",
        device="cpu",
        compute_type="int8",
        description="Fast CPU (no GPU): higher accuracy, ~1.5 GB RAM",
    ),
    "gpu-fast": WhisperProfile(
        name="gpu-fast",
        model="large-v3-turbo",
        device="cuda",
        compute_type="float16",
        description="NVIDIA GPU (e.g. RTX 3060 Ti 8 GB): very fast + high accuracy, ~3 GB VRAM",
    ),
    "gpu-max": WhisperProfile(
        name="gpu-max",
        model="large-v3",
        device="cuda",
        compute_type="float16",
        description="8+ GB VRAM NVIDIA GPU: maximum accuracy, ~4.5 GB VRAM",
    ),
}


def default_config_dir() -> Path:
    if platform.system().lower() == "windows":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return base / "zabit"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "zabit"


def default_data_dir() -> Path:
    if platform.system().lower() == "windows":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return base / "zabit"
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return base / "zabit"


def default_config_path() -> Path:
    return default_config_dir() / "config.toml"


@dataclass(slots=True)
class GeneralConfig:
    self_name: str = "Me"
    language: str = "en"
    surface_when_ready: str = "note"  # "note" = open it | "notification" = toast only
    # Where recordings, transcripts, summaries and logs live. Empty means the
    # OS data directory (%LOCALAPPDATA%\zabit on Windows), which keeps the repo
    # clean. Point it inside a checkout to keep everything in one place; that
    # directory then has to be in .gitignore, and `git clean -xdf` will delete
    # it, so it is a choice and not the default.
    data_dir: str = ""
    offline: bool = False  # no-LLM draft only, zero outbound network calls
    # Ask what kind of meeting it was before summarising, summarise with that
    # kind's own sections, and keep each meeting in a folder of its own (see
    # meeting_types). Off: one note per meeting in the original shape.
    ask_meeting_type: bool = False


@dataclass(slots=True)
class VaultConfig:
    path: Path = field(default_factory=lambda: Path.home() / "Documents" / "Notes")
    projects_dir: str = "Projects"
    meetings_subdir: str = "Meetings"
    inbox_dir: str = "Inbox"
    approval_queue: str = "Pending-Tasks.md"
    auto_sync: bool = True
    # Some vaults ban the em dash outright and enforce it with a commit hook.
    # Measured on 28 Dec in this one: every note Zabit wrote tripped that hook
    # (three em dashes in a real meeting's note, two in a verification note),
    # so the user could not commit without editing the note by hand first.
    avoid_em_dash: bool = False


@dataclass(slots=True)
class RecorderConfig:
    backend: str = "native"  # "native" | "obs"
    mic_device: str = ""  # empty = OS default
    monitor_device: str = ""  # empty = OS default sink monitor / loopback
    obs_host: str = "127.0.0.1"
    obs_port: int = 4455
    obs_password: str = ""
    retention_days: int = 14  # 0 = keep recordings forever
    auto_detect_calls: bool = True
    call_detect_seconds: int = 5
    auto_start_calls: bool = False  # True = record without asking when a call app takes the mic
    auto_stop_calls: bool = True  # stop and summarise once it gives the mic back
    call_release_seconds: int = 90  # how long the mic must stay released before stopping
    call_cooldown_seconds: int = 120  # minimum gap before the same app can trigger again
    # A recording nobody stops has no end: the call watch only stops what it
    # started itself, a hand-started recording is never released by anyone, and
    # the file grows at 219 MB/h. These two give the stop an owner that is not a
    # person. 0 disables each.
    max_recording_minutes: int = 240  # stop and summarise once a recording runs this long
    remind_every_minutes: int = 0  # notify every N minutes while recording


@dataclass(slots=True)
class WhisperConfig:
    backend: str = "local"  # "local" | "api"
    profile: str = "auto"  # "auto" | "cpu-fast" | "cpu-balanced" | "gpu-fast" | "gpu-max" | "custom"
    model: str | None = None
    device: str | None = None
    compute_type: str | None = None
    vad_filter: bool = True
    dual_channel: bool = True
    api_base_url: str = "https://api.groq.com/openai/v1"
    api_model: str = "whisper-large-v3-turbo"
    api_key_env: str = "GROQ_API_KEY"


@dataclass(slots=True)
class CalendarConfig:
    enabled: bool = True
    calendar_id: str = "primary"
    poll_interval_seconds: int = 60
    lead_minutes: int = 1
    only_with_link_or_attendees: bool = True
    credentials_file: Path = field(default_factory=lambda: default_config_dir() / "credentials.json")
    token_file: Path = field(default_factory=lambda: default_config_dir() / "token.json")


@dataclass(slots=True)
class ClaudeConfig:
    provider: str = "claude"  # "claude" | "codex" | "ollama" | "openai-api"
    fallback_providers: list[str] = field(default_factory=lambda: ["codex"])
    command: str = "claude"
    codex_command: str = "codex"
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:7b"
    api_base_url: str = "https://api.openai.com/v1"
    api_model: str = "gpt-4o-mini"
    api_key_env: str = "OPENAI_API_KEY"
    timeout_seconds: int = 300
    save_draft_on_failure: bool = True


@dataclass(slots=True)
class ResolvedWhisper:
    backend: str
    profile: str
    model: str
    device: str
    compute_type: str
    vad_filter: bool
    dual_channel: bool
    api_base_url: str
    api_model: str
    api_key_env: str
    offline: bool = False


@dataclass(slots=True)
class AppConfig:
    general: GeneralConfig = field(default_factory=GeneralConfig)
    vault: VaultConfig = field(default_factory=VaultConfig)
    recorder: RecorderConfig = field(default_factory=RecorderConfig)
    whisper: WhisperConfig = field(default_factory=WhisperConfig)
    calendar: CalendarConfig = field(default_factory=CalendarConfig)
    claude: ClaudeConfig = field(default_factory=ClaudeConfig)
    offline_forced: bool = False  # set by --offline for this run; never written to disk

    @property
    def is_offline(self) -> bool:
        return self.offline_forced or self.general.offline

    def resolve_data_dir(self) -> Path:
        """The configured data directory, or the OS default when unset."""
        ham = (self.general.data_dir or "").strip()
        return Path(ham).expanduser() if ham else default_data_dir()

    def data_subdir(self, name: str) -> Path:
        """One of the data directory's folders, created on first use."""
        yol = self.resolve_data_dir() / name
        yol.mkdir(parents=True, exist_ok=True)
        return yol

    def resolve_whisper(self, gpu: GpuInfo | None = None, detect_gpu: bool = True) -> ResolvedWhisper:
        """Resolve profile + explicit overrides into concrete Whisper runtime settings."""
        w = self.whisper
        if w.profile == "auto":
            detected = gpu if gpu is not None else (detect_nvidia_gpu() if detect_gpu else None)
            profile_name, auto_compute = recommend_profile_for_gpu(detected)
            base = WHISPER_PROFILES[profile_name]
            resolved_model = w.model or base.model
            resolved_device = w.device or base.device
            resolved_compute = w.compute_type or auto_compute
        elif w.profile in WHISPER_PROFILES:
            base = WHISPER_PROFILES[w.profile]
            profile_name = base.name
            resolved_model = w.model or base.model
            resolved_device = w.device or base.device
            resolved_compute = w.compute_type or base.compute_type
        elif w.profile == "custom":
            profile_name = "custom"
            resolved_model = w.model or "small"
            resolved_device = w.device or "cpu"
            if w.compute_type:
                resolved_compute = w.compute_type
            else:
                resolved_compute = "float16" if resolved_device == "cuda" else "int8"
        else:
            valid = ", ".join(["auto", *WHISPER_PROFILES.keys(), "custom"])
            raise ValueError(f"Geçersiz Whisper profili: {w.profile!r}. Geçerli değerler: {valid}")

        if resolved_device == "auto":
            detected = gpu if gpu is not None else (detect_nvidia_gpu() if detect_gpu else None)
            resolved_device = "cuda" if detected is not None else "cpu"
        if resolved_compute == "auto":
            resolved_compute = "float16" if resolved_device == "cuda" else "int8"

        return ResolvedWhisper(
            backend="local" if self.is_offline else w.backend,
            offline=self.is_offline,
            profile=profile_name,
            model=resolved_model,
            device=resolved_device,
            compute_type=resolved_compute,
            vad_filter=w.vad_filter,
            dual_channel=w.dual_channel,
            api_base_url=w.api_base_url,
            api_model=w.api_model,
            api_key_env=w.api_key_env,
        )

    def to_toml_dict(self) -> dict[str, Any]:
        whisper_tbl: dict[str, Any] = {
            "backend": self.whisper.backend,
            "profile": self.whisper.profile,
            "vad_filter": self.whisper.vad_filter,
            "dual_channel": self.whisper.dual_channel,
            "api_base_url": self.whisper.api_base_url,
            "api_model": self.whisper.api_model,
            "api_key_env": self.whisper.api_key_env,
        }
        if self.whisper.model is not None:
            whisper_tbl["model"] = self.whisper.model
        if self.whisper.device is not None:
            whisper_tbl["device"] = self.whisper.device
        if self.whisper.compute_type is not None:
            whisper_tbl["compute_type"] = self.whisper.compute_type

        return {
            "general": {
                "self_name": self.general.self_name,
                "language": self.general.language,
                "surface_when_ready": self.general.surface_when_ready,
                "data_dir": self.general.data_dir,
                "offline": self.general.offline,
                "ask_meeting_type": self.general.ask_meeting_type,
            },
            "vault": {
                "path": str(self.vault.path),
                "projects_dir": self.vault.projects_dir,
                "meetings_subdir": self.vault.meetings_subdir,
                "inbox_dir": self.vault.inbox_dir,
                "approval_queue": self.vault.approval_queue,
                "avoid_em_dash": self.vault.avoid_em_dash,
                "auto_sync": self.vault.auto_sync,
            },
            "recorder": {
                "backend": self.recorder.backend,
                "mic_device": self.recorder.mic_device,
                "monitor_device": self.recorder.monitor_device,
                "obs_host": self.recorder.obs_host,
                "obs_port": self.recorder.obs_port,
                "obs_password": self.recorder.obs_password,
                "retention_days": self.recorder.retention_days,
                "auto_detect_calls": self.recorder.auto_detect_calls,
                "call_detect_seconds": self.recorder.call_detect_seconds,
                "auto_start_calls": self.recorder.auto_start_calls,
                "auto_stop_calls": self.recorder.auto_stop_calls,
                "call_release_seconds": self.recorder.call_release_seconds,
                "call_cooldown_seconds": self.recorder.call_cooldown_seconds,
                "max_recording_minutes": self.recorder.max_recording_minutes,
                "remind_every_minutes": self.recorder.remind_every_minutes,
            },
            "whisper": whisper_tbl,
            "calendar": {
                "enabled": self.calendar.enabled,
                "calendar_id": self.calendar.calendar_id,
                "poll_interval_seconds": self.calendar.poll_interval_seconds,
                "lead_minutes": self.calendar.lead_minutes,
                "only_with_link_or_attendees": self.calendar.only_with_link_or_attendees,
                "credentials_file": str(self.calendar.credentials_file),
                "token_file": str(self.calendar.token_file),
            },
            "claude": {
                "provider": self.claude.provider,
                "fallback_providers": list(self.claude.fallback_providers),
                "command": self.claude.command,
                "codex_command": self.claude.codex_command,
                "ollama_base_url": self.claude.ollama_base_url,
                "ollama_model": self.claude.ollama_model,
                "api_base_url": self.claude.api_base_url,
                "api_model": self.claude.api_model,
                "api_key_env": self.claude.api_key_env,
                "timeout_seconds": self.claude.timeout_seconds,
                "save_draft_on_failure": self.claude.save_draft_on_failure,
            },
        }


def load_config(path: Path | None = None) -> AppConfig:
    """Load AppConfig from TOML if it exists; otherwise return defaults."""
    cfg_path = path or default_config_path()
    if not cfg_path.exists():
        return AppConfig()

    with cfg_path.open("rb") as fh:
        raw = tomllib.load(fh)

    gen_raw = raw.get("general", {})
    vault_raw = raw.get("vault", {})
    rec_raw = raw.get("recorder", {})
    wh_raw = raw.get("whisper", {})
    cal_raw = raw.get("calendar", {})
    cl_raw = raw.get("claude", {})

    cfg = AppConfig(
        general=GeneralConfig(
            self_name=str(gen_raw.get("self_name", "Me")),
            language=str(gen_raw.get("language", "en")),
            surface_when_ready=str(gen_raw.get("surface_when_ready", "note")),
            data_dir=str(gen_raw.get("data_dir", "")),
            offline=bool(gen_raw.get("offline", False)),
            ask_meeting_type=bool(gen_raw.get("ask_meeting_type", False)),
        ),
        vault=VaultConfig(
            path=Path(vault_raw.get("path", str(Path.home() / "Documents" / "Notes"))).expanduser(),
            projects_dir=str(vault_raw.get("projects_dir", "Projects")),
            meetings_subdir=str(vault_raw.get("meetings_subdir", "Meetings")),
            inbox_dir=str(vault_raw.get("inbox_dir", "Inbox")),
            approval_queue=str(vault_raw.get("approval_queue", "Pending-Tasks.md")),
            avoid_em_dash=bool(vault_raw.get("avoid_em_dash", False)),
            auto_sync=bool(vault_raw.get("auto_sync", True)),
        ),
        recorder=RecorderConfig(
            backend=str(rec_raw.get("backend", "native")),
            mic_device=str(rec_raw.get("mic_device", "")),
            monitor_device=str(rec_raw.get("monitor_device", "")),
            obs_host=str(rec_raw.get("obs_host", "127.0.0.1")),
            obs_port=int(rec_raw.get("obs_port", 4455)),
            obs_password=str(rec_raw.get("obs_password", "")),
            retention_days=int(rec_raw.get("retention_days", 14)),
            auto_detect_calls=bool(rec_raw.get("auto_detect_calls", True)),
            call_detect_seconds=max(2, int(rec_raw.get("call_detect_seconds", 5))),
            auto_start_calls=bool(rec_raw.get("auto_start_calls", False)),
            auto_stop_calls=bool(rec_raw.get("auto_stop_calls", True)),
            call_release_seconds=max(10, int(rec_raw.get("call_release_seconds", 90))),
            call_cooldown_seconds=max(10, int(rec_raw.get("call_cooldown_seconds", 120))),
            max_recording_minutes=max(0, int(rec_raw.get("max_recording_minutes", 240))),
            remind_every_minutes=max(0, int(rec_raw.get("remind_every_minutes", 0))),
        ),
        whisper=WhisperConfig(
            backend=str(wh_raw.get("backend", "local")),
            profile=str(wh_raw.get("profile", "auto")),
            model=wh_raw.get("model"),
            device=wh_raw.get("device"),
            compute_type=wh_raw.get("compute_type"),
            vad_filter=bool(wh_raw.get("vad_filter", True)),
            dual_channel=bool(wh_raw.get("dual_channel", True)),
            api_base_url=str(wh_raw.get("api_base_url", "https://api.groq.com/openai/v1")),
            api_model=str(wh_raw.get("api_model", "whisper-large-v3-turbo")),
            api_key_env=str(wh_raw.get("api_key_env", "GROQ_API_KEY")),
        ),
        calendar=CalendarConfig(
            enabled=bool(cal_raw.get("enabled", True)),
            calendar_id=str(cal_raw.get("calendar_id", "primary")),
            poll_interval_seconds=int(cal_raw.get("poll_interval_seconds", 60)),
            lead_minutes=int(cal_raw.get("lead_minutes", 1)),
            only_with_link_or_attendees=bool(cal_raw.get("only_with_link_or_attendees", True)),
            credentials_file=Path(
                cal_raw.get("credentials_file", str(default_config_dir() / "credentials.json"))
            ).expanduser(),
            token_file=Path(
                cal_raw.get("token_file", str(default_config_dir() / "token.json"))
            ).expanduser(),
        ),
        claude=ClaudeConfig(
            provider=str(cl_raw.get("provider", "claude")),
            fallback_providers=[
                str(p).strip()
                for p in cl_raw.get("fallback_providers", ["codex"])
                if str(p).strip()
            ],
            command=str(cl_raw.get("command", "claude")),
            codex_command=str(cl_raw.get("codex_command", "codex")),
            ollama_base_url=str(cl_raw.get("ollama_base_url", "http://127.0.0.1:11434")),
            ollama_model=str(cl_raw.get("ollama_model", "qwen2.5:7b")),
            api_base_url=str(cl_raw.get("api_base_url", "https://api.openai.com/v1")),
            api_model=str(cl_raw.get("api_model", "gpt-4o-mini")),
            api_key_env=str(cl_raw.get("api_key_env", "OPENAI_API_KEY")),
            timeout_seconds=int(cl_raw.get("timeout_seconds", 300)),
            save_draft_on_failure=bool(cl_raw.get("save_draft_on_failure", True)),
        ),
    )
    return cfg


def save_config(cfg: AppConfig, path: Path | None = None) -> Path:
    """Persist AppConfig to TOML, creating parent directories if needed."""
    cfg_path = path or default_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    with cfg_path.open("wb") as fh:
        tomli_w.dump(cfg.to_toml_dict(), fh)
    return cfg_path
