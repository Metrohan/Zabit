"""Cross-platform system tray icon powered by pystray + Pillow."""

from __future__ import annotations

import os
import platform
import subprocess
from typing import Callable

from zabit.config import WHISPER_PROFILES
from zabit.controller import PipelineController, PipelineState
from zabit.desktop_app import open_app_window
from zabit import _proc

_STATE_COLORS = {
    PipelineState.IDLE: "#64748b",        # slate gray
    PipelineState.RECORDING: "#ef4444",   # red
    PipelineState.PROCESSING: "#f59e0b",  # amber
}

_STATE_LABELS = {
    PipelineState.IDLE: "Beklemede",
    PipelineState.RECORDING: "Kayıtta",
    PipelineState.PROCESSING: "İşleniyor (Whisper/Claude)...",
}


def _make_icon_image(color_hex: str, size: int = 64):
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = 6
    draw.ellipse((pad, pad, size - pad, size - pad), fill=color_hex, outline="#0f172a", width=3)
    return img


def _open_file_in_os(path_str: str) -> None:
    system = platform.system().lower()
    if system == "windows":
        os.startfile(path_str)  # type: ignore[attr-defined]
    elif system == "darwin":
        _proc.popen(["open", path_str])
    else:
        _proc.popen(["xdg-open", path_str])


def run_tray(
    controller: PipelineController,
    *,
    panel_url: str | None = None,
    on_quit: Callable[[], None] | None = None,
    open_panel: Callable[[], None] | None = None,
) -> None:
    """Start the blocking pystray event loop."""
    try:
        import pystray
        from pystray import Menu, MenuItem
    except ImportError as exc:
        raise RuntimeError(
            'Sistem tepsisi için pystray ve Pillow kurulu olmalı: pip install -e ".[tray]"'
        ) from exc

    icon_holder: dict[str, pystray.Icon] = {}

    def _refresh_icon(state: PipelineState) -> None:
        # The controller calls this from its own notify thread, so a slow or
        # stuck pystray call costs an icon update and nothing else. Every call
        # here is still guarded: an exception on this path used to travel back
        # into the recording code that changed the state.
        ic = icon_holder.get("icon")
        if ic is None:
            return
        try:
            ic.icon = _make_icon_image(_STATE_COLORS[state])
            ic.title = f"zabit - {_STATE_LABELS[state]}"
        except Exception:
            return
        try:
            ic.update_menu()
        except Exception:
            pass

    controller._on_state_change = _refresh_icon

    def _status_text(_item) -> str:
        return f"Durum: {_STATE_LABELS[controller.state]}"

    def _start_manual(_icon, _item) -> None:
        controller.start_recording(title="Manuel Toplantı")

    def _stop_and_process(_icon, _item) -> None:
        controller.stop_and_process(background=True)

    def _open_panel(_icon, _item) -> None:
        if open_panel:
            open_panel()
        elif panel_url:
            open_app_window(panel_url)

    def _open_last_note(_icon, _item) -> None:
        rep = controller.last_report
        if rep and rep.note_path.exists():
            _open_file_in_os(str(rep.note_path))

    def _make_recorder_setter(backend: str):
        def _cb(_icon, _item) -> None:
            controller.switch_recorder_backend(backend)
            _refresh_icon(controller.state)

        return _cb

    def _make_profile_setter(profile: str):
        def _cb(_icon, _item) -> None:
            controller.switch_whisper_profile(profile)
            _refresh_icon(controller.state)

        return _cb

    def _make_whisper_backend_setter(backend: str):
        def _cb(_icon, _item) -> None:
            controller.switch_whisper_backend(backend)
            _refresh_icon(controller.state)

        return _cb

    def _quit(icon, _item) -> None:
        if on_quit:
            on_quit()
        icon.stop()

    recorder_menu = Menu(
        MenuItem(
            "Native (PipeWire / WASAPI)",
            _make_recorder_setter("native"),
            checked=lambda _i: controller.cfg.recorder.backend == "native",
            radio=True,
        ),
        MenuItem(
            "OBS Studio (obs-websocket)",
            _make_recorder_setter("obs"),
            checked=lambda _i: controller.cfg.recorder.backend == "obs",
            radio=True,
        ),
    )

    profile_items = [
        MenuItem(
            "auto (donanıma göre)",
            _make_profile_setter("auto"),
            checked=lambda _i: controller.cfg.whisper.profile == "auto",
            radio=True,
        )
    ]
    for pname in WHISPER_PROFILES:
        profile_items.append(
            MenuItem(
                pname,
                _make_profile_setter(pname),
                checked=lambda _i, p=pname: controller.cfg.whisper.profile == p,
                radio=True,
            )
        )

    whisper_backend_menu = Menu(
        MenuItem(
            "Yerel (faster-whisper)",
            _make_whisper_backend_setter("local"),
            checked=lambda _i: controller.cfg.whisper.backend == "local",
            radio=True,
        ),
        MenuItem(
            "API (Groq / OpenAI / GPU sunucu)",
            _make_whisper_backend_setter("api"),
            checked=lambda _i: controller.cfg.whisper.backend == "api",
            radio=True,
        ),
    )

    menu = Menu(
        MenuItem(_status_text, lambda _i, _m: None, enabled=False),
        MenuItem(
            "Paneli Aç (Ayarlar & Google Giriş)",
            _open_panel,
            enabled=lambda _i: bool(panel_url),
        ),
        Menu.SEPARATOR,
        MenuItem(
            "Kaydı Başlat (Manuel)",
            _start_manual,
            enabled=lambda _i: controller.state != PipelineState.RECORDING,
        ),
        MenuItem(
            "Kaydı Durdur ve İşle",
            _stop_and_process,
            enabled=lambda _i: controller.state == PipelineState.RECORDING,
        ),
        MenuItem(
            "Son Toplantı Notunu Aç",
            _open_last_note,
            enabled=lambda _i: controller.last_report is not None,
        ),
        Menu.SEPARATOR,
        MenuItem("Kayıt Motoru", recorder_menu),
        MenuItem("Whisper Profili", Menu(*profile_items)),
        MenuItem("Whisper Backend", whisper_backend_menu),
        Menu.SEPARATOR,
        MenuItem("Çıkış", _quit),
    )

    icon = pystray.Icon(
        "zabit",
        _make_icon_image(_STATE_COLORS[controller.state]),
        f"zabit - {_STATE_LABELS[controller.state]}",
        menu,
    )
    icon_holder["icon"] = icon
    icon.run()
