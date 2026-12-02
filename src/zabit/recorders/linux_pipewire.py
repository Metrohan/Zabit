"""Linux PipeWire / PulseAudio dual-channel recorder powered by ffmpeg."""

from __future__ import annotations

import shutil
import signal
import subprocess
from datetime import datetime
from pathlib import Path

from zabit.recorders.base import RecordingSession, default_recording_path


def detect_linux_audio_sources() -> tuple[str | None, str | None]:
    """Detect (default_mic_source, default_sink_monitor) via pactl."""
    pactl = shutil.which("pactl")
    if not pactl:
        return ("default", None)

    def _run(*args: str) -> str:
        proc = subprocess.run(
            [pactl, *args],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return proc.stdout.strip() if proc.returncode == 0 else ""

    mic = _run("get-default-source") or "default"
    sink = _run("get-default-sink")
    monitor = f"{sink}.monitor" if sink else None

    # Verify monitor actually exists in pactl sources list
    if monitor:
        sources_out = _run("list", "short", "sources")
        if sources_out and monitor not in sources_out:
            monitor = None

    # Avoid recording monitor twice if default-source itself is a monitor
    if mic.endswith(".monitor"):
        return (None, mic)

    return (mic, monitor)


def build_ffmpeg_command(
    output_path: Path,
    *,
    mic_source: str | None,
    monitor_source: str | None,
    ffmpeg_path: str = "ffmpeg",
    sample_rate: int = 16000,
) -> tuple[list[str], int]:
    """Build ffmpeg PulseAudio/PipeWire capture command and return (cmd, channels)."""
    if mic_source and monitor_source:
        cmd = [
            ffmpeg_path,
            "-y",
            "-v",
            "error",
            "-f",
            "pulse",
            "-i",
            mic_source,
            "-f",
            "pulse",
            "-i",
            monitor_source,
            "-filter_complex",
            "[0:a]aformat=channel_layouts=mono[mic];[1:a]aformat=channel_layouts=mono[sys];[mic][sys]amerge=inputs=2[out]",
            "-map",
            "[out]",
            "-ar",
            str(sample_rate),
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            str(output_path),
        ]
        return (cmd, 2)

    single_source = mic_source or monitor_source or "default"
    cmd = [
        ffmpeg_path,
        "-y",
        "-v",
        "error",
        "-f",
        "pulse",
        "-i",
        single_source,
        "-ar",
        str(sample_rate),
        "-ac",
        "1",
        "-c:a",
        "pcm_s16le",
        str(output_path),
    ]
    return (cmd, 1)


class LinuxPipeWireRecorder:
    """Captures microphone (Left) + system audio monitor (Right) via PipeWire/PulseAudio."""

    def __init__(
        self,
        *,
        mic_source: str | None = None,
        monitor_source: str | None = None,
        sample_rate: int = 16000,
    ) -> None:
        self._explicit_mic = mic_source
        self._explicit_monitor = monitor_source
        self.sample_rate = sample_rate
        self._proc: subprocess.Popen[bytes] | None = None
        self._output_path: Path | None = None

    @property
    def is_recording(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self, output_path: Path | None = None) -> RecordingSession:
        if self.is_recording:
            raise RuntimeError("Kayıt zaten devam ediyor.")

        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("ffmpeg bulunamadı; Linux ses kaydı için ffmpeg kurulu olmalı.")

        target = output_path or default_recording_path(ext=".wav")
        target.parent.mkdir(parents=True, exist_ok=True)

        if self._explicit_mic is None and self._explicit_monitor is None:
            mic, monitor = detect_linux_audio_sources()
        else:
            mic, monitor = self._explicit_mic, self._explicit_monitor

        cmd, channels = build_ffmpeg_command(
            target,
            mic_source=mic,
            monitor_source=monitor,
            ffmpeg_path=ffmpeg,
            sample_rate=self.sample_rate,
        )

        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        self._output_path = target
        return RecordingSession(
            output_path=target,
            backend="native-linux-pipewire",
            started_at=datetime.now(),
            channels=channels,
        )

    def stop(self) -> Path:
        if self._proc is None or self._output_path is None:
            raise RuntimeError("Aktif bir kayıt yok.")

        proc = self._proc
        output = self._output_path
        self._proc = None
        self._output_path = None

        if proc.poll() is None:
            # Ask ffmpeg to finalize WAV header cleanly via 'q' on stdin
            try:
                if proc.stdin is not None:
                    proc.stdin.write(b"q\n")
                    proc.stdin.flush()
                    proc.stdin.close()
            except OSError:
                pass

            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=5)

        stderr_text = ""
        if proc.stderr is not None:
            try:
                stderr_text = proc.stderr.read().decode("utf-8", errors="replace").strip()
            finally:
                proc.stderr.close()

        if not output.exists() or output.stat().st_size == 0:
            raise RuntimeError(f"Kayıt dosyası oluşturulamadı: {stderr_text or output}")
        return output
