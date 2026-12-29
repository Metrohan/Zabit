# Zabıt — Local-First AI Meeting Recorder, Whisper Transcriber & Obsidian Summarizer

[![CI](https://github.com/Metrohan/Zabit/actions/workflows/ci.yml/badge.svg)](https://github.com/Metrohan/Zabit/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-3776ab.svg)](https://www.python.org/)
[![Platform: Linux | Windows](https://img.shields.io/badge/platform-Linux%20%7C%20Windows-lightgrey.svg)](#quick-start)

> **Local-first, open-source alternative to cloud meeting bots (Otter.ai, Fireflies, Read.ai, Granola).**
> No bot joins your Google Meet, Zoom, or Microsoft Teams call. Audio is captured and transcribed locally with **faster-whisper** (CPU or NVIDIA CUDA), and optionally summarized into per-person action items via **Ollama (100% offline)**, **Claude / Codex / OpenAI-compatible API**, or **no-LLM draft mode** directly into your **Obsidian** or Markdown vault.

> [!NOTE]
> **Privacy boundary & consent:** Keeping audio local does **not** mean transcripts stay local if you enable a cloud LLM (`claude`, `codex`, `openai-api`). See [Privacy Boundary, Offline Mode & Consent](#privacy-boundary-offline-mode--consent) below before recording. Because no visible bot joins the call, always inform participants and obtain consent where required.

[Türkçe Dokümantasyon (README.tr.md)](README.tr.md)

![Zabıt Night Panel — Local Control Panel](docs/dashboard.png)

---

## Try it with a 90-second meeting

Follow [the Linux CPU demo](docs/demo/README.md) to turn [example audio](docs/demo/field-notes-meeting.mp3) into [a transcript](docs/demo/field-notes-transcript.txt) and [an Obsidian meeting note](docs/demo/2026-12-08-field-notes-preview-check-in.md). The meeting and its voices are synthetic.

## Why Zabıt?

| Feature | Zabıt (Open Source) | Cloud Meeting Bots (Otter, Fireflies, etc.) |
| --- | --- | --- |
| **Bot joins your call?** | **No** — records locally via PipeWire / WASAPI / OBS | Yes — visible bot participant in Meet/Zoom/Teams |
| **Audio privacy** | **100% local** (offline `faster-whisper` CPU/GPU) | Uploaded to third-party servers |
| **Works on CPU & GPU?** | **Yes** — auto-selects `cpu-fast` or `gpu-fast` (`cuda`) | Cloud only |
| **Speaker separation** | **Dual-channel** (Left = Mic, Right = System audio) | Server-side diarization |
| **LLM lock-in / rate limits** | **Multi-LLM fallback** (`Claude → Codex → Ollama → API → Draft`) | Single vendor |
| **Notes ownership** | **Plain Markdown** in your Obsidian / Git vault | Proprietary web dashboard |
| **Cost** | **Free & MIT licensed** | Monthly per-seat subscription |

## Key Features

- **Cross-Platform Dual-Channel Audio Capture (Linux & Windows):**
  - **Native (default):** Linux PipeWire/PulseAudio (`ffmpeg`) and Windows WASAPI loopback (`pyaudiowpatch`) — records your microphone on the **Left** channel and remote participants on the **Right** channel for zero-overhead speaker attribution (`Me` vs `Other`).
  - **Device picker & resilience:** Pick microphone and system audio devices in the panel, recover recordings if a channel drops mid-call, and log audio gaps for diagnostics.
  - **Spontaneous call detection:** Watches active microphone clients (Meet, Zoom, Teams, Discord, Slack, etc.) and asks before recording by default (`auto_start_calls = false`).
  - **OBS Studio (optional):** Built-in `obs-websocket` v5 integration (OBS 28+), switchable from the Web UI or config.
- **Hardware-Aware Whisper Profiles (`faster-whisper` + OpenAI-compatible API):**
  - Automatically detects NVIDIA GPU & VRAM (`nvidia-smi`) and chooses the optimal profile — or pick manually:
    | Profile | Target Hardware | Model | Device / Compute | Approx. Memory |
    | --- | --- | --- | --- | --- |
    | `cpu-fast` | CPU-only laptop (e.g. Intel i5-12500) | `small` | `cpu` / `int8` | ~500 MB RAM |
    | `cpu-balanced` | Fast CPU (no GPU) | `medium` | `cpu` / `int8` | ~1.5 GB RAM |
    | `gpu-fast` | NVIDIA GPU (e.g. RTX 3060 Ti 8 GB) | `large-v3-turbo` | `cuda` / `float16` | ~3 GB VRAM |
    | `gpu-max` | 8+ GB VRAM NVIDIA GPU | `large-v3` | `cuda` / `float16` | ~4.5 GB VRAM |
    | `custom` | Any | `tiny`..`large-v3` | `cpu` / `cuda` | Configurable |
  - **Isolated worker process:** Local Whisper runs in a dedicated child process (`zabit.transcribers.worker`) that exits after each recording, releasing RAM and CUDA VRAM back to the OS so the background daemon stays lightweight.
  - Built-in **Silero VAD** (`vad_filter=True`) skips silence and eliminates Whisper hallucinations.
  - Optional **OpenAI-compatible Whisper API** backend (Groq, OpenAI, or self-hosted GPU Whisper server).
- **Rate-Limit Proof Multi-LLM Summarization:**
  - Primary + automatic fallback chain: **Claude CLI** (`claude -p`) → **Codex CLI** (`codex exec`) → **Ollama** (local/offline) → **OpenAI-compatible API**.
  - Caches raw `.transcript.txt` right next to the audio file so Whisper never has to re-run; re-processing updates the existing note in place instead of creating duplicates.
  - If all LLMs fail, writes a clean draft note with the full transcript to your vault `Inbox/` — zero data loss.
- **Pixel-Art Night Panel + Classic UI + System Tray:**
  - **Main UI (`http://127.0.0.1:8765/`):** A fully offline pixel-art room with bundled typefaces (no external network requests). The room's lighting reflects what Zabıt is doing, clicking objects opens settings tabs (`Notes`, `History`, `Calendar`, `Audio`, `Transcript`, `Vault, summary`, `Privacy`, `Problems`), and the idle monitor plays an endless rooftop scene.
  - **Live recording tools:** Dual-channel live audio trace (you on top, other side below), live meeting notes prioritized in the summary, "Mark moment" timestamps, EN/TR language switch, live privacy badge, and one-click offline toggle.
  - **Native app window & classic panel:** `zabit ui` opens as a chromeless native `--app` window when Chromium/Edge/Brave is available (`--browser-tab` forces a regular tab). The classic dashboard remains available at `/classic`.
  - **System tray (`pystray`):** Cross-platform tray icon with live state colors (Gray = idle, Red = recording, Amber = processing) and CSRF + Origin protected loopback API.
- **Obsidian / Markdown Second-Brain Integration:**
  - Auto-matches meetings to existing project folders under `Projects/` (or falls back to `Inbox/`).
  - Writes structured YAML frontmatter (`title`, `date`, `created`, `modified`, `status: active`, `project`, `attendees`, `summarizer`, `type`, `tags`) and a collapsible `<details>` raw transcript.
  - Appends only *your* action items to a `Pending-Tasks.md` approval queue in clean Markdown checkbox format.

## Architecture

```text
Google Calendar (read-only OAuth2 poll)  +  Spontaneous Call Detector
   │
   ▼  Meeting starting
Desktop Notification ("Start / Skip") + System Tray + Night Panel (127.0.0.1:8765)
   │
   ▼
Audio Recorder (Native PipeWire/WASAPI dual-channel  OR  OBS WebSocket v5)
   │
   ▼
Whisper Transcriber (Isolated local faster-whisper worker  OR  OpenAI-compatible API)
   │  └─ Caches raw .transcript.txt next to audio & releases RAM/VRAM on exit
   ▼
Multi-LLM Summarizer (Claude CLI -> Codex CLI -> Ollama -> OpenAI API -> Draft Fallback)
   │  └─ Prompt-injection safe <transcript> boundary
   ▼
Obsidian / Markdown Vault
   ├─ Projects/<matched>/Toplantilar/YYYY-MM-DD-<slug>.md  (or Inbox/)
   └─ Pending-Tasks.md (approval queue for your own action items)
```

## Quick Start

### 1. Install

**Linux (CPU-only):**
```bash
git clone https://github.com/Metrohan/Zabit.git
cd Zabit
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[cpu,tray,calendar]"
```

**Windows (NVIDIA CUDA GPU — e.g. RTX 3060 Ti):**
```powershell
git clone https://github.com/Metrohan/Zabit.git
cd Zabit
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[cuda,windows,tray,calendar]"
```

> Add `obs` to extras (`pip install -e ".[obs]"`) if you want OBS Studio WebSocket recording.
> `ffmpeg` and `ffprobe` should be available on your `PATH`.

### 2. Launch the Web Control Panel

```bash
zabit ui
```

Opens `http://127.0.0.1:8765` (as a native app window if Chromium/Edge/Brave is installed, or in your browser; classic UI at `/classic`) where you can:
1. Inspect detected CPU/GPU hardware and pick a Whisper profile (`auto`, `cpu-fast`, `gpu-fast`, etc.).
2. Choose your microphone and system audio devices, and watch the live dual-channel audio trace.
3. Upload your Google Cloud Desktop OAuth `credentials.json` and sign in with Google Calendar (read-only).
4. Set your Obsidian/Markdown vault path, recorder (`native` or `obs`), and LLM fallback chain (`claude`, `codex`, `ollama`, `openai-api`).

### 3. CLI Usage

```bash
zabit doctor                  # Check hardware, audio devices, ffmpeg, claude, vault
zabit profiles                # List built-in Whisper hardware profiles
zabit init                    # Generate config.toml with auto-detected defaults
zabit calendar-auth           # Authenticate Google Calendar (read-only)
zabit ui                      # Open the local Night Panel (--browser-tab for regular tab)
zabit daemon                  # Run background calendar watcher + call detector + tray + UI
zabit toggle                  # Start/stop recording on a running daemon/ui (for hotkeys)
zabit record --process        # Record manually and process immediately on stop
zabit process meeting.mp4 --title "Weekly Sync" --dry-run
```

### 4. Desktop Launcher, Global Hotkey & Auto-Start

- **Desktop shortcut & hotkey (`zabit toggle`):**
  - **Linux:** `bash scripts/install-linux-desktop.sh` (installs `.desktop` launcher + icon; bind `zabit toggle` to e.g. `Super+Alt+Z`)
  - **Windows:** `powershell -ExecutionPolicy Bypass -File scripts\install-windows-desktop.ps1` (Start Menu shortcuts + `Ctrl+Alt+Z` toggle hotkey)
- **Auto-start on login:**
  - **Linux (`systemd --user`):** `bash scripts/install-linux-systemd.sh`
  - **Windows (Startup shortcut, windowless `pythonw.exe`):** `powershell -ExecutionPolicy Bypass -File scripts\install-windows-startup.ps1`

### 5. One-Word Recording from the Terminal (Windows)

```powershell
pwsh -File scripts\install-windows-shell.ps1 -Alias zb
```

Writes your machine-specific values to `.env` (git-ignored), sets `ZABIT_HOME`, and
adds a marked block to your PowerShell profile. In a new shell:

```
zb                 # start recording (type it again to stop and summarise)
zb "Weekly Sync"   # start with a title
zb durum           # state, stage, channel levels, unprocessed recordings
zb kurtar          # process a recording left behind by a dead daemon
zb son             # open the latest meeting note
zb panel           # open the local control panel
zb kapat           # stop the background daemon
```

The first `zb` starts the daemon if none is running, so a recording survives the
terminal that began it.

### Recording Limits

A recording nobody stops has no end of its own: the call watch only stops
recordings it started, so one started by hand keeps growing at about 219 MB an
hour. `[recorder] max_recording_minutes` (default 240, `0` disables) stops and
summarises such a recording, and `remind_every_minutes` can notify you while it
runs. Both are enforced inside the daemon, so they cover call recordings too.

### Back-to-back meetings

A new recording can start while the previous one is still being transcribed or
summarised. Recordings are processed one at a time, in the order they ended, so
only one Whisper model is on the GPU.

## Testing & Development

Zabıt ships with a cross-platform unit test suite (230+ tests) covering audio capture & recovery, offline privacy guards, isolated Whisper workers, multi-LLM fallbacks, vault writing, calendar polling, and both the Night Panel and Classic Web UI. CI runs automatically on **Ubuntu and Windows** across **Python 3.11 and 3.12**.

```bash
pip install -e ".[dev]"
pytest -v
```

- Platform-specific or optional-dependency tests (e.g. Windows-only checks or `numpy`-dependent worker tests) are automatically skipped when not applicable.
- The Night Panel frontend (`src/zabit/night/*.js`) uses plain browser JavaScript with no build step; you can syntax-check it with:
  ```bash
  node --check src/zabit/night/*.js
  ```

See [CONTRIBUTING.md](CONTRIBUTING.md) for development guidelines.

## Frequently Asked Questions (FAQ)

- **Does a bot join my Google Meet, Zoom, or Microsoft Teams call?**
  No. Zabıt captures audio directly from your OS (PipeWire on Linux, WASAPI loopback on Windows, or OBS Studio), so it works with any call app without inviting a third-party bot.
- **Can I transcribe meetings offline without a GPU?**
  Yes. The `cpu-fast` profile runs `faster-whisper` (`small`, `int8`) with Silero VAD on standard CPUs (e.g. Intel i5) using ~500 MB RAM. On NVIDIA GPUs (e.g. RTX 3060 Ti), `gpu-fast` automatically uses `large-v3-turbo` on CUDA `float16`.
- **What happens if Claude hits a rate limit during summarization?**
  Zabıt caches the raw `.transcript.txt` immediately after Whisper finishes, automatically tries your fallback chain (`codex` → `ollama` → `openai-api`), and if every provider fails, writes a clean draft note with the full transcript to your `Inbox/` so you never lose a meeting.
- **Does it work with Obsidian?**
  Yes. Point `vault.path` to any Obsidian or plain Markdown folder. Notes include YAML frontmatter (`date`, `created`, `modified`, `status`), collapsible `<details>` raw transcript, and wiki-linked tasks in `Pending-Tasks.md`.

## Privacy Boundary, Offline Mode & Consent

Audio staying on your machine does **not** automatically mean your text transcript stays local. What leaves your machine depends strictly on the backends you configure:

| Component / Backend | Leaves Your Machine? | Data Sent |
| --- | --- | --- |
| **Audio capture** (PipeWire / WASAPI / OBS) | No | None (saved locally) |
| **Local `faster-whisper`** (default) | No | None (CPU/CUDA local) |
| **Whisper API** (optional, opt-in) | **Yes** | Recorded audio file → configured Whisper API endpoint |
| **Summarizer: None / Draft-only** | No | None (100% offline; writes `.transcript.txt` + Markdown draft to `Inbox/`) |
| **Summarizer: `ollama`** (local) | No | None (100% offline via local Ollama server) |
| **Summarizer: `claude` / `codex` / `openai-api`** | **Yes** | **Meeting text transcript** → selected external LLM provider |
| **Google Calendar** (optional) | Metadata only | Read-only OAuth2 poll (`calendar.readonly`); no audio/transcript sent |

### Running 100% Offline (No External APIs)
Turn on offline mode with `--offline` (for example `zabit ui --offline` or `zabit process meeting.wav --offline`), the Web UI checkbox, or `offline = true` under `[general]`.

It skips every LLM (including local Ollama) and writes a transcript draft to `Inbox/`. It also forces local Whisper, blocks model downloads, and disables Google Calendar, remote OBS and `beyin.py sync`. Download your Whisper model once with offline mode off first.

The Web UI badge and the CLI `[privacy]` line show "Transcript & audio: local" or which external APIs will receive data. To summarize locally with Ollama, leave offline mode off and set `provider = "ollama"` with `fallback_providers = []`.

### Recording & Participant Consent
Because Zabıt records local system audio without joining the call as a visible bot, remote participants receive **no automatic platform notification** that they are being recorded. You are responsible for informing participants and obtaining consent in accordance with applicable laws and workplace policies.

## Security & Privacy

See [SECURITY.md](SECURITY.md) for details on local-first data handling, external API boundaries, `127.0.0.1` CSRF/Origin enforcement, `calendar.readonly` OAuth scope, and `<transcript>` prompt-injection defenses.

## License

MIT — see [LICENSE](LICENSE).
