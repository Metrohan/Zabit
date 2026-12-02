# Zabıt (`zabit`)

[Türkçe Dokümantasyon (README.tr.md)](README.tr.md)

A **local-first, cross-platform (Windows & Linux)** meeting transcription and second-brain pipeline. It watches your Google Calendar, prompts you to record dual-channel audio (your microphone + system audio), transcribes locally with hardware-aware Whisper profiles (CPU or NVIDIA CUDA), summarizes and extracts per-person action items via **Claude CLI / Codex CLI / Ollama / OpenAI-compatible API**, and writes structured Markdown notes directly into your **Obsidian or Markdown vault**.

## Features

- **Cross-Platform Dual-Channel Audio Capture:**
  - **Native (default):** Linux PipeWire/PulseAudio (`ffmpeg`) and Windows WASAPI loopback (`pyaudiowpatch`) — records your mic on the **Left** channel and remote participants on the **Right** channel for zero-cost speaker attribution (`Me` vs `Other`).
  - **OBS Studio (optional):** Built-in `obs-websocket` v5 integration (OBS 28+), switchable from the Web UI or config.
- **Hardware-Aware Whisper Profiles (`faster-whisper` + API):**
  - Automatically detects NVIDIA GPU & VRAM (`nvidia-smi`) and picks the optimal profile — or pick manually:
    | Profile | Target Hardware | Model | Device / Compute | Approx. Memory |
    | --- | --- | --- | --- | --- |
    | `cpu-fast` | CPU-only laptop (e.g. i5-12500) | `small` | `cpu` / `int8` | ~500 MB RAM |
    | `cpu-balanced` | Fast CPU (no GPU) | `medium` | `cpu` / `int8` | ~1.5 GB RAM |
    | `gpu-fast` | NVIDIA GPU (e.g. RTX 3060 Ti 8 GB) | `large-v3-turbo` | `cuda` / `float16` | ~3 GB VRAM |
    | `gpu-max` | 8+ GB VRAM NVIDIA GPU | `large-v3` | `cuda` / `float16` | ~4.5 GB VRAM |
    | `custom` | Any | `tiny`..`large-v3` | `cpu` / `cuda` | Configurable |
  - Built-in Silero VAD (`vad_filter=True`) skips silence and prevents Whisper hallucinations.
  - Optional **OpenAI-compatible API** backend (Groq, OpenAI, or self-hosted GPU Whisper server).
- **Rate-Limit Proof Multi-LLM Summarization:**
  - Primary + automatic fallback chain: **Claude CLI** (`claude -p`) → **Codex CLI** (`codex exec`) → **Ollama** (local/offline) → **OpenAI-compatible API**.
  - Caches raw `.transcript.txt` right next to the audio file so Whisper never has to re-run.
  - If all LLMs fail, writes a clean draft note with the full transcript to your vault Inbox — zero data loss.
- **Local Web Control Panel + System Tray:**
  - Zero-dependency offline Web UI on `http://127.0.0.1:8765` (CSRF + Origin protected) for Google OAuth sign-in, Whisper profile cards, recorder selection, and live start/stop controls.
  - System tray icon (`pystray`) with live state colors (Gray=idle, Red=recording, Amber=processing).
- **Obsidian / Markdown Vault Integration:**
  - Auto-matches meetings to existing folders under `Projects/` (or falls back to `Inbox/`).
  - Appends only *your* action items to a `Pending-Tasks.md` approval queue in clean Markdown checkbox format.

## Architecture

```text
Google Calendar (read-only OAuth2 poll)
   │
   ▼  Meeting starting
Desktop Notification ("Start / Skip") + System Tray + Local Web UI (127.0.0.1:8765)
   │
   ▼
Audio Recorder (Native PipeWire/WASAPI dual-channel  OR  OBS WebSocket v5)
   │
   ▼
Whisper Transcriber (Local faster-whisper CPU/CUDA  OR  OpenAI-compatible API)
   │  └─ Caches raw .transcript.txt next to audio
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

This opens `http://127.0.0.1:8765` in your browser where you can:
1. Check your detected hardware & pick a Whisper profile (`auto`, `cpu-fast`, `gpu-fast`, etc.).
2. Upload your Google Cloud Desktop OAuth `credentials.json` and click **Google ile Giriş Yap / Sign in with Google**.
3. Set your Obsidian/Markdown vault path, recorder (`native` or `obs`), and summarizer fallback chain (`claude`, `codex`, `ollama`, `openai-api`).

### 3. CLI Usage

```bash
zabit doctor                  # Check hardware, audio devices, ffmpeg, claude, vault
zabit profiles                # List built-in Whisper hardware profiles
zabit init                    # Generate config.toml with auto-detected defaults
zabit calendar-auth           # Authenticate Google Calendar (read-only)
zabit daemon                  # Run background calendar watcher + tray + Web UI
zabit record --process        # Record manually and process immediately on stop
zabit process meeting.mp4 --title "Weekly Sync" --dry-run
```

### 4. Auto-Start on Login

- **Linux (`systemd --user`):** `bash scripts/install-linux-systemd.sh`
- **Windows (Startup shortcut, windowless `pythonw.exe`):** `powershell -ExecutionPolicy Bypass -File scripts\install-windows-startup.ps1`

## Security & Privacy

See [SECURITY.md](SECURITY.md) for details on local-first data handling, `127.0.0.1` CSRF/Origin enforcement, `calendar.readonly` OAuth scope, and `<transcript>` prompt-injection defenses.

## License

MIT — see [LICENSE](LICENSE).
