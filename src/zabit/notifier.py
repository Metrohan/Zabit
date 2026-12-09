"""Cross-platform desktop notifications and recording start confirmation prompt."""

from __future__ import annotations

import platform
import shutil
import subprocess
from typing import Protocol
from zabit import _proc


class Notifier(Protocol):
    """Protocol for desktop notifications and interactive recording prompts."""

    def info(self, title: str, body: str) -> None:
        ...

    def prompt_start_recording(self, meeting_title: str, time_label: str) -> bool:
        ...


class DesktopNotifier:
    """Uses notify-send on Linux and winotify/tkinter on Windows."""

    def __init__(self, app_name: str = "zabit") -> None:
        self.app_name = app_name
        self._os = platform.system().lower()

    def info(self, title: str, body: str) -> None:
        if self._os == "linux":
            notify_send = shutil.which("notify-send")
            if notify_send:
                _proc.run(
                    [notify_send, "--app-name", self.app_name, title, body],
                    check=False,
                    timeout=5,
                )
                return
        elif self._os == "windows":
            try:
                from winotify import Notification

                toast = Notification(app_id=self.app_name, title=title, msg=body)
                toast.show()
                return
            except Exception:
                pass
        print(f"[{self.app_name}] {title}: {body}")

    def prompt_start_recording(self, meeting_title: str, time_label: str) -> bool:
        """Ask the user whether to start recording an upcoming meeting."""
        if self._os == "linux":
            return self._prompt_linux(meeting_title, time_label)
        if self._os == "windows":
            return self._prompt_tkinter(meeting_title, time_label)
        return self._prompt_tkinter(meeting_title, time_label)

    def _prompt_linux(self, meeting_title: str, time_label: str) -> bool:
        notify_send = shutil.which("notify-send")
        if not notify_send:
            return False
        try:
            proc = _proc.run(
                [
                    notify_send,
                    "--app-name",
                    self.app_name,
                    "--urgency=normal",
                    "--expire-time=60000",
                    "--action=start=Kaydı Başlat",
                    "--action=skip=Atla",
                    "--wait",
                    f"Toplantı Başlıyor ({time_label})",
                    f"{meeting_title}\nSes kaydı başlatılsın mı?",
                ],
                capture_output=True,
                text=True,
                timeout=65,
                check=False,
            )
            return proc.stdout.strip() == "start"
        except (OSError, subprocess.SubprocessError):
            return False

    def _prompt_tkinter(self, meeting_title: str, time_label: str) -> bool:
        try:
            import tkinter as tk
            from tkinter import messagebox

            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            answer = messagebox.askyesno(
                f"{self.app_name} — Toplantı Başlıyor ({time_label})",
                f"{meeting_title}\n\nSes kaydı başlatılsın mı?",
                parent=root,
            )
            root.destroy()
            return bool(answer)
        except Exception:
            return False
