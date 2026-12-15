# Security & Privacy Policy

## Local-First Design

- **Audio & OAuth secrets stay local:** Raw recordings (`~/.local/share/zabit/recordings/` or `%LOCALAPPDATA%\zabit\recordings\`), `config.toml`, `credentials.json`, and `token.json` are stored outside your notes vault and excluded from git.
- **File permissions:** On POSIX systems, `credentials.json` and `token.json` are written with `0600` permissions.
- **Least-privilege Google Calendar scope:** Only `https://www.googleapis.com/auth/calendar.readonly` is requested; the app never creates, edits, or deletes calendar events.
- **Localhost-only Web UI:** `WebUIServer` refuses to bind to non-loopback addresses (`127.0.0.1` only), requires a per-session random `X-CSRF-Token` on every `POST` request, and rejects cross-origin `Origin` headers.
- **Prompt-injection boundary:** Raw meeting transcripts are treated as untrusted data wrapped in `<transcript>...</transcript>` delimiters with explicit instructions never to execute commands spoken during a meeting.

## Data Flow & External API Boundary

Local audio capture does **not** imply that text transcripts remain local when cloud LLM backends are enabled:

- **100% offline path:** Local `faster-whisper` + local `ollama` (or no-LLM draft-only output) sends zero audio or transcript data over the network.
- **External API paths (explicitly configured):**
  - Enabling `claude`, `codex`, or `openai-api` in the summarizer chain sends the **text transcript** to that third-party provider.
  - Enabling an OpenAI-compatible Whisper API backend sends the **recorded audio** to that endpoint.
- **Participant consent:** Because no visible bot joins the call, users must inform participants and obtain recording consent according to local regulations and organizational policy.

## Reporting a Vulnerability

If you discover a security issue, please open a private security advisory on GitHub (or contact the maintainer directly) rather than posting exploit details in a public issue.
