"""Shared fixtures.

Both autouse fixtures here exist because of measured accidents.

The first: the pipeline now ends by putting the finished note in front of the
user, and the test suite writes real notes into tmp_path. The first green run
after that change launched a dozen editor processes on the developer's desktop.
A test may never open a window.

The second: WebUIServer falls back to the real config directory when no
config_path is given, and it writes runtime.json there on start and deletes it
on stop. One test did exactly that. Measured on 28 Dec: a `pytest` run deleted
the runtime.json of the daemon that was recording a live meeting at the time,
which took the CSRF token with it; `zb` then reported "a process is listening on
8765 but the panel does not answer" and could not stop the recording. A test may
never touch the user's own configuration.
"""

import sys
from pathlib import Path

import pytest

from zabit import config as config_module
from zabit import controller as controller_module
from zabit import web_ui as web_ui_module
from zabit.recorders import base as recorders_base_module


@pytest.fixture(autouse=True)
def opened_documents(monkeypatch):
    """Replace the only function in the package that opens a desktop window."""
    opened = []

    def _fake_open(path):
        opened.append(path)
        return True

    monkeypatch.setattr(controller_module, "open_document", _fake_open)
    return opened


@pytest.fixture(autouse=True)
def no_window_toolkit(monkeypatch):
    """Hide pywebview from every test: `zabit ui` would open a real window with it.

    Measured on 30 Dec: a test that started a second `zabit ui` beside a running
    panel opened a Zabıt window on the developer's desktop and waited for a
    person to close it, so the suite never ended. A test that wants a window
    puts a stand-in in `sys.modules` itself.
    """
    monkeypatch.setitem(sys.modules, "webview", None)


@pytest.fixture(autouse=True)
def isolated_config_dir(tmp_path_factory, monkeypatch):
    """Point every default config/data path at a temporary directory."""
    base: Path = tmp_path_factory.mktemp("zabit-home")
    cfg_dir = base / "config"
    data_dir = base / "data"
    cfg_dir.mkdir()
    data_dir.mkdir()

    monkeypatch.setattr(config_module, "default_config_dir", lambda: cfg_dir)
    monkeypatch.setattr(config_module, "default_config_path", lambda: cfg_dir / "config.toml")
    monkeypatch.setattr(config_module, "default_data_dir", lambda: data_dir)
    # Imported by name elsewhere, so patching the source module is not enough.
    # recorders.base is in this list because leaving it out cost real files:
    # default_recording_path() still resolved to the user's own recordings
    # folder, and a test run dropped four fake WAVs next to a live meeting's.
    for mod in (web_ui_module, controller_module, recorders_base_module):
        for ad, deger in (
            ("default_config_dir", lambda: cfg_dir),
            ("default_config_path", lambda: cfg_dir / "config.toml"),
            ("default_data_dir", lambda: data_dir),
        ):
            if hasattr(mod, ad):
                monkeypatch.setattr(mod, ad, deger)
    return base
