"""Zabıt's own window, for `zabit ui`.

The panel used to be shown by starting whichever Chromium browser was found
with `--app=<url>`. That window belonged to the browser: closing it left Zabıt
running unseen, and the taskbar showed the browser. Here the window is part of
the Zabıt process (pywebview), so closing it closes Zabıt.

One exception, so a meeting is never lost to a stray click: while a recording
or its processing is under way, closing only hides the window. Zabıt finishes
the work and then ends by itself; starting it again in the meantime brings the
window back (see `show_running_window` in desktop_app).

pywebview is optional (`pip install -e ".[window]"`). Without it `zabit ui`
opens the browser window it always did.
"""

from __future__ import annotations

import json
import os
import platform
import threading
import time
from importlib import resources
from pathlib import Path
from typing import Callable

TITLE = "Zabıt"
_APP_ID = "Metrohan.Zabit"
_WM_SETICON = 0x0080
_TICK = 1.0  # seconds between two looks at whether hidden work has ended


def available() -> bool:
    try:
        import webview  # noqa: F401
    except Exception:  # a broken install must fall back, not stop the panel
        return False
    return True


def _windows_identity() -> None:
    """Give the process its own taskbar entry instead of Python's."""
    if platform.system().lower() != "windows":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(_APP_ID)
    except Exception:
        pass


def _windows_handle(window) -> int:
    try:
        return int(window.native.Handle.ToInt64())
    except Exception:
        return 0


def _windows_icon(window) -> None:
    if platform.system().lower() != "windows":
        return
    try:
        import ctypes

        hwnd = _windows_handle(window)
        if not hwnd:
            return
        user32 = ctypes.windll.user32
        user32.LoadImageW.restype = ctypes.c_void_p
        user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
        with resources.as_file(resources.files("zabit") / "night" / "zabit.ico") as ico:
            for which, size in ((0, 16), (1, 32)):  # ICON_SMALL, ICON_BIG
                handle = user32.LoadImageW(None, str(ico), 1, size, size, 0x0010)  # IMAGE_ICON, LR_LOADFROMFILE
                if handle:
                    user32.SendMessageW(hwnd, _WM_SETICON, which, handle)
    except Exception:
        pass


def _windows_to_front(window) -> None:
    if platform.system().lower() != "windows":
        return
    try:
        import ctypes

        hwnd = _windows_handle(window)
        if hwnd:
            ctypes.windll.user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
    except Exception:
        pass


def _viewer_file(config_dir: Path) -> Path:
    return config_dir / "window.json"


def focus_viewer(config_dir: Path) -> bool:
    """Bring forward the window that already shows a daemon's panel, if one is open.

    Such a window lives in a process of its own (the daemon has none), so it is
    found through the note it left in the config directory. Windows only.
    """
    if platform.system().lower() != "windows":
        return False
    try:
        import ctypes

        note = json.loads(_viewer_file(config_dir).read_text(encoding="utf-8"))
        hwnd, pid = int(note["hwnd"]), int(note["pid"])
        user32 = ctypes.windll.user32
        owner = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(owner))
        if not user32.IsWindow(ctypes.c_void_p(hwnd)) or owner.value != pid:
            return False  # a note left by a window that is gone
        if user32.IsIconic(ctypes.c_void_p(hwnd)):
            user32.ShowWindow(ctypes.c_void_p(hwnd), 9)  # SW_RESTORE
        user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
        return True
    except Exception:
        return False


def _question_waiting(url: str) -> bool:
    """Whether the Zabıt behind this panel is waiting for an answer from the person."""
    try:
        import httpx

        resp = httpx.get(f"{url.rstrip('/')}/api/meeting/pending", timeout=2.0, trust_env=False)
        return resp.status_code == 200 and bool(resp.json().get("awaiting"))
    except Exception:
        return False


def run_viewer(url: str, *, storage_dir: Path, config_dir: Path) -> None:
    """Show a panel that another process serves. Closing this window ends only the window."""
    note = _viewer_file(config_dir)

    def opened(window) -> None:
        hwnd = _windows_handle(window)
        if hwnd:
            try:
                note.write_text(json.dumps({"pid": os.getpid(), "hwnd": hwnd}), encoding="utf-8")
            except OSError:
                pass

    try:
        run_window(
            url,
            storage_dir=storage_dir,
            busy=lambda: False,
            on_shown=opened,
            must_stay=lambda: _question_waiting(url),
        )
    finally:
        try:
            if json.loads(note.read_text(encoding="utf-8")).get("pid") == os.getpid():
                note.unlink()
        except (OSError, ValueError, AttributeError):
            pass


def run_window(
    url: str,
    *,
    storage_dir: Path,
    busy: Callable[[], bool],
    on_hidden: Callable[[], None] | None = None,
    register_show: Callable[[Callable[[], bool]], None] | None = None,
    on_shown: Callable[[object], None] | None = None,
    must_stay: Callable[[], bool] | None = None,
) -> None:
    """Show the panel in Zabıt's own window; returns when Zabıt should end.

    Must be called on the main thread. `busy()` says whether a recording or its
    processing is under way; `register_show` receives the function that brings
    a hidden window back. While `must_stay()` is true the window does not
    close at all: a meeting is waiting to be told what kind it was, and its
    summary is not written until someone answers.
    """
    import webview

    _windows_identity()
    state = {"hidden": False, "ending": False}
    window = webview.create_window(TITLE, url, width=1140, height=860, min_size=(720, 520), background_color="#0a0b16")

    def remind() -> None:
        try:
            window.evaluate_js("window.zabitNight && window.zabitNight.turHatirlat()")
        except Exception:
            pass

    def closing():
        if state["ending"]:
            return True
        if must_stay is not None and must_stay():
            threading.Thread(target=remind, daemon=True).start()
            return False
        if not busy():
            return True
        state["hidden"] = True
        # Hiding from inside the handler would call back into the thread that
        # is waiting for this answer.
        threading.Thread(target=window.hide, daemon=True).start()
        if on_hidden:
            threading.Thread(target=on_hidden, daemon=True).start()
        return False

    def show() -> bool:
        if state["ending"]:
            return False
        state["hidden"] = False
        window.show()
        window.restore()
        _windows_to_front(window)
        return True

    def end_when_done() -> None:
        while not state["ending"]:
            time.sleep(_TICK)
            if state["hidden"] and not busy():
                state["ending"] = True
                window.destroy()

    window.events.closing += closing
    def shown() -> None:
        _windows_icon(window)
        if on_shown:
            on_shown(window)

    window.events.shown += shown
    if register_show:
        register_show(show)
    storage_dir.mkdir(parents=True, exist_ok=True)
    # Not private: the panel keeps its language and unsent notes in localStorage.
    webview.start(end_when_done, private_mode=False, storage_path=str(storage_dir))
    state["ending"] = True
