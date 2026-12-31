"""Native desktop window launcher (--app mode) and global hotkey toggle helper."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
import webbrowser
from pathlib import Path

import httpx

from zabit.config import default_config_dir
from zabit import _proc

_LINUX_APP_BROWSERS = (
    "chromium-browser",
    "chromium",
    "google-chrome",
    "google-chrome-stable",
    "brave-browser",
    "microsoft-edge",
)

_WINDOWS_APP_BROWSERS = (
    "msedge",
    "chrome",
    "brave",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
)


def find_app_mode_browser() -> str | None:
    """Find a Chromium-based browser that supports chromeless `--app=<url>` windows."""
    candidates = _WINDOWS_APP_BROWSERS if platform.system().lower() == "windows" else _LINUX_APP_BROWSERS
    for cand in candidates:
        found = shutil.which(cand)
        if found:
            return found
        if Path(cand).is_file():
            return cand
    return None


def open_app_window(url: str, *, force_browser_tab: bool = False) -> str:
    """Open Zabıt UI as a chromeless native-feeling app window, falling back to browser tab."""
    if not force_browser_tab:
        browser = find_app_mode_browser()
        if browser:
            try:
                _proc.popen(
                    [browser, f"--app={url}", "--window-size=1140,860"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return f"app-window ({Path(browser).name})"
            except OSError:
                pass
    webbrowser.open(url)
    return "browser-tab"


def is_zabit_panel(url: str) -> bool:
    """Whether a Zabıt panel answers at this address (and not some other program)."""
    try:
        resp = httpx.get(
            f"{url.rstrip('/')}/api/night/status",
            timeout=3.0,
            trust_env=False,  # loopback only: never route through an HTTP proxy
        )
        return resp.status_code == 200 and bool(resp.json().get("instance_id"))
    except (httpx.HTTPError, ValueError, AttributeError):
        return False


def show_running_window(config_dir: Path | None = None) -> bool:
    """Ask a running Zabıt to bring its own window to the front; False if it has none."""
    try:
        data = json.loads(((config_dir or default_config_dir()) / "runtime.json").read_text(encoding="utf-8"))
        resp = httpx.post(
            f"{str(data['url']).rstrip('/')}/api/window/show",
            headers={"X-CSRF-Token": str(data["csrf"]), "Content-Type": "application/json"},
            json={},
            timeout=5.0,
            trust_env=False,  # loopback only: never route through an HTTP proxy
        )
        return resp.status_code == 200 and bool(resp.json().get("shown"))
    except (OSError, KeyError, ValueError, AttributeError, httpx.HTTPError):
        return False


def toggle_running_daemon(config_dir: Path | None = None, *, title: str | None = None) -> str:
    """Toggle recording on a running `zabit daemon` or `zabit ui` instance via runtime.json."""
    rt_path = (config_dir or default_config_dir()) / "runtime.json"
    if not rt_path.exists():
        raise RuntimeError(
            "Çalışan bir zabit daemon/ui oturumu bulunamadı (runtime.json yok). "
            "Önce 'zabit daemon' veya 'zabit ui' başlat."
        )
    data = json.loads(rt_path.read_text(encoding="utf-8"))
    url = str(data["url"]).rstrip("/")
    csrf = str(data["csrf"])
    resp = httpx.post(
        f"{url}/api/recording/toggle",
        headers={"X-CSRF-Token": csrf, "Content-Type": "application/json"},
        json={"title": title or ""},
        timeout=20.0,
        trust_env=False,  # loopback only: never route through an HTTP proxy
    )
    payload = resp.json() if resp.content else {}
    if resp.status_code >= 400:
        raise RuntimeError(str(payload.get("error") or f"HTTP {resp.status_code}"))
    return str(payload.get("action") or "ok")
