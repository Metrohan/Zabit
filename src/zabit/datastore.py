"""Where a run's artefacts are written, and how old layouts stay readable.

Zabit used to keep a transcript beside its audio file as `<name>.wav.transcript.txt`
and wrote no summary copy or log at all. The outputs of a meeting were therefore
spread between the OS data directory and the notes vault, and nothing recorded
what the daemon did between them.

This module gives the data directory four folders:

    recordings/    the audio
    transcripts/   the transcript, one .txt per recording
    summaries/     a copy of the note that went to the vault
    logs/          one file per day of daemon output

`transcript_path` still finds a transcript left by an older version, so an
existing recordings folder keeps working and `zb kurtar` does not re-transcribe
what has already been done.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

RECORDINGS = "recordings"
TRANSCRIPTS = "transcripts"
SUMMARIES = "summaries"
LOGS = "logs"


def legacy_transcript_path(audio_path: Path) -> Path:
    """Where versions before 28 Dec 2026 wrote the transcript."""
    return audio_path.with_suffix(audio_path.suffix + ".transcript.txt")


def transcript_path(audio_path: Path, data_dir: Path | None = None) -> Path:
    """Where this recording's transcript is, reading an older layout too.

    An existing file wins wherever it is: moving the folder must not make Zabit
    transcribe an hour of audio again, and must not make the orphan scan report
    a meeting that was summarised weeks ago.
    """
    eski = legacy_transcript_path(audio_path)
    if eski.exists():
        return eski
    if data_dir is None:
        return eski
    yeni = data_dir / TRANSCRIPTS / f"{audio_path.stem}.txt"
    return yeni


def write_transcript(audio_path: Path, text: str, data_dir: Path | None = None) -> Path | None:
    """Write the transcript, empty text included, and return where it went.

    An empty transcript is a result, not a missing step: without the file the
    orphan scan reports the same recording forever and every `zb kurtar`
    transcribes the same silence again.
    """
    hedef = transcript_path(audio_path, data_dir)
    try:
        hedef.parent.mkdir(parents=True, exist_ok=True)
        hedef.write_text(text, encoding="utf-8")
        return hedef
    except (OSError, ValueError):
        return None


def write_summary_copy(
    data_dir: Path,
    *,
    title: str,
    markdown: str,
    note_path: Path | None = None,
    when: datetime | None = None,
) -> Path | None:
    """Keep a dated copy of the note that went to the vault.

    The vault is the note's home; this copy is the run's own record, so a note
    moved, renamed or edited by hand later can still be compared against what
    the summariser actually produced.
    """
    ts = when or datetime.now()
    slug = "".join(c if c.isalnum() or c in "-_" else "-" for c in title.lower())[:60].strip("-")
    hedef = data_dir / SUMMARIES / f"{ts:%Y-%m-%d_%H-%M-%S}-{slug or 'toplanti'}.md"
    govde = markdown
    if note_path is not None:
        govde = f"<!-- vault: {note_path} -->\n{markdown}"
    try:
        hedef.parent.mkdir(parents=True, exist_ok=True)
        hedef.write_text(govde, encoding="utf-8")
        return hedef
    except (OSError, ValueError):
        return None


def log_path(data_dir: Path, when: datetime | None = None) -> Path:
    """Today's log file."""
    ts = when or datetime.now()
    return data_dir / LOGS / f"zabit-{ts:%Y-%m-%d}.log"


def append_log(data_dir: Path, line: str, when: datetime | None = None) -> None:
    """Append one timestamped line; never raise, because logging must not break a run."""
    ts = when or datetime.now()
    try:
        yol = log_path(data_dir, ts)
        yol.parent.mkdir(parents=True, exist_ok=True)
        with yol.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(f"[{ts:%H:%M:%S}] {line}\n")
    except (OSError, ValueError):
        pass
