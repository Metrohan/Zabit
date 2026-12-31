"""Zabıt's own window: closing it ends Zabıt, but never in the middle of a meeting."""

import sys
import threading
import time
import types

import pytest

from zabit import app_window, desktop_app


class _Event:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self


class _Window:
    def __init__(self):
        self.events = types.SimpleNamespace(closing=_Event(), shown=_Event())
        self.calls = []
        self.gone = threading.Event()

    def hide(self):
        self.calls.append("hide")

    def show(self):
        self.calls.append("show")

    def restore(self):
        self.calls.append("restore")

    def destroy(self):
        self.calls.append("destroy")
        self.gone.set()

    def click_close(self):
        """What the toolkit does when the X is pressed: ask, then go if allowed."""
        allowed = all(h() is not False for h in self.events.closing.handlers)
        if allowed:
            self.gone.set()
        return allowed


@pytest.fixture
def toolkit(monkeypatch):
    """A stand-in for pywebview whose start() lasts until the window is gone."""
    window = _Window()
    seen = {"window": window}

    def start(func, **kwargs):
        seen["start"] = kwargs
        threading.Thread(target=func, daemon=True).start()
        assert window.gone.wait(10), "the window never closed"

    fake = types.SimpleNamespace(create_window=lambda *a, **k: seen.update(created=(a, k)) or window, start=start)
    monkeypatch.setitem(sys.modules, "webview", fake)
    monkeypatch.setattr(app_window, "_TICK", 0.01)
    return seen


def _run(tmp_path, busy, **more):
    done = threading.Event()
    threading.Thread(
        target=lambda: (app_window.run_window("http://127.0.0.1:1/", storage_dir=tmp_path / "w", busy=busy, **more), done.set()),
        daemon=True,
    ).start()
    return done


def _wait(condition, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


def test_closing_an_idle_window_ends_zabit(toolkit, tmp_path):
    done = _run(tmp_path, lambda: False)
    window = toolkit["window"]
    assert _wait(lambda: window.events.closing.handlers)
    assert window.click_close() is True
    assert done.wait(5)
    assert "hide" not in window.calls
    # The panel keeps its language and unsent notes in the browser's storage.
    assert toolkit["start"]["private_mode"] is False
    assert toolkit["start"]["storage_path"] == str(tmp_path / "w")


def test_closing_during_a_meeting_hides_and_ends_only_when_the_work_is_done(toolkit, tmp_path):
    work = {"busy": True}
    told, shows = [], []
    done = _run(tmp_path, lambda: work["busy"], on_hidden=lambda: told.append(1), register_show=shows.append)
    window = toolkit["window"]
    assert _wait(lambda: shows)

    assert window.click_close() is False, "a click must not end a recording"
    assert _wait(lambda: "hide" in window.calls and told == [1])
    time.sleep(0.2)
    assert not done.is_set() and "destroy" not in window.calls, "still working, so still alive"

    # Started again meanwhile: the window comes back and Zabıt stays after the work.
    assert shows[0]() is True
    assert window.calls[-2:] == ["show", "restore"]
    work["busy"] = False
    time.sleep(0.2)
    assert not done.is_set() and "destroy" not in window.calls, "shown again, so not ending by itself"

    # Closed once more during work, then the work ends: now Zabıt ends by itself.
    work["busy"] = True
    assert window.click_close() is False
    work["busy"] = False
    assert done.wait(5)
    assert window.calls[-1] == "destroy"
    assert shows[0]() is False, "an ending Zabıt has no window to show"


def test_without_the_toolkit_there_is_no_window_of_its_own(monkeypatch):
    monkeypatch.setitem(sys.modules, "webview", None)  # makes `import webview` fail
    assert app_window.available() is False


def test_the_icon_ships_with_the_package():
    from importlib import resources

    assert (resources.files("zabit") / "night" / "zabit.ico").read_bytes()[:4] == b"\x00\x00\x01\x00"


def test_show_running_window_is_false_when_nothing_runs(tmp_path):
    assert desktop_app.show_running_window(tmp_path) is False


def test_a_daemon_gets_one_window_and_a_second_ask_does_not_open_another(toolkit, tmp_path, monkeypatch):
    """`zabit ui` beside a running daemon becomes its window; it never opens a browser."""
    from zabit import cli
    from zabit.config import AppConfig, CalendarConfig, GeneralConfig, VaultConfig, save_config
    from zabit.controller import PipelineController
    from zabit.web_ui import WebUIServer

    cfg = AppConfig(
        general=GeneralConfig(language="tr", data_dir=str(tmp_path / "data")),
        vault=VaultConfig(path=tmp_path / "vault", auto_sync=False),
        calendar=CalendarConfig(enabled=False, credentials_file=tmp_path / "c.json", token_file=tmp_path / "t.json"),
    )
    cfg_path = save_config(cfg, tmp_path / "config.toml")
    running = WebUIServer(PipelineController(cfg), config_path=cfg_path, port=0)  # as a daemon: no window of its own
    url = running.start()
    port = running._httpd.server_address[1]
    browsers = []
    monkeypatch.setattr(cli, "open_app_window", lambda u, **_k: browsers.append(u) or "test")
    try:
        result = {}
        asked = threading.Thread(target=lambda: result.update(code=cli.main(["--config", str(cfg_path), "ui", "--port", str(port)])), daemon=True)
        asked.start()
        window = toolkit["window"]
        assert _wait(lambda: window.events.shown.handlers and "created" in toolkit)
        assert toolkit["created"][0][1] == url
        # Someone asks again while that window is open: it is brought forward instead.
        monkeypatch.setattr(app_window, "focus_viewer", lambda _dir: True)
        assert cli.main(["--config", str(cfg_path), "ui", "--port", str(port)]) == 0
        assert window.click_close() is True
        asked.join(5)
        assert result == {"code": 0} and browsers == []
        # Closing the window ended the window only.
        assert running._httpd is not None and running._runtime_file().exists()
    finally:
        running.stop()


def test_a_note_left_by_a_closed_window_brings_nothing_forward(tmp_path):
    (tmp_path / "window.json").write_text('{"pid": 4, "hwnd": 1}', encoding="utf-8")
    assert app_window.focus_viewer(tmp_path) is False
    assert app_window.focus_viewer(tmp_path / "none") is False


def test_the_window_does_not_close_while_a_question_waits(tmp_path, toolkit):
    waiting = {"on": True}
    window = toolkit["window"]
    window.evaluate_js = lambda code: window.calls.append(code)
    work = {"on": True}
    done = _run(tmp_path, busy=lambda: work["on"], must_stay=lambda: waiting["on"])
    assert _wait(lambda: window.events.closing.handlers)
    assert window.click_close() is False
    # Not hidden either: the question is on this window.
    assert _wait(lambda: any("turHatirlat" in c for c in window.calls))
    assert "hide" not in window.calls and not done.is_set()
    waiting["on"] = False
    assert window.click_close() is False and _wait(lambda: "hide" in window.calls)  # work goes on: hidden
    work["on"] = False
    assert _wait(done.is_set)
