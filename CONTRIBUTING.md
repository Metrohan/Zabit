# Contributing to zabit

Thanks for considering contributing!

## Development Setup

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest -v
```

## Guidelines

- Keep the core package cross-platform (**Linux & Windows**) with lazy imports for OS-specific or heavy optional dependencies (`faster-whisper`, `pyaudiowpatch`, `obsws-python`, `pystray`, `google-api-python-client`).
- Never commit personal config files, OAuth credentials, tokens, or audio recordings.
- Add or update unit tests in `tests/` for any behavior change and verify `pytest -v` passes before opening a PR.
