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

import hashlib
import json
import re
from datetime import date, datetime
from pathlib import Path

from zabit.models import MeetingMetadata

RECORDINGS = "recordings"
TRANSCRIPTS = "transcripts"
SUMMARIES = "summaries"
LOGS = "logs"


def legacy_transcript_path(audio_path: Path) -> Path:
    """Where versions before 28 Dec 2026 wrote the transcript."""
    return audio_path.with_suffix(audio_path.suffix + ".transcript.txt")


def _artefact_stem(audio_path: Path, data_dir: Path) -> str:
    """File name, without extension, for what belongs to this audio file.

    Our own recordings carry a timestamp and keep their plain name, which
    scripts/zabit-shell.ps1 relies on. Any other file may share its name with
    another one ("meeting.wav" in two folders), so its path is part of the name.
    """
    tam = audio_path.expanduser().resolve()
    if tam.parent == (data_dir / RECORDINGS).expanduser().resolve():
        return audio_path.stem
    return f"{audio_path.stem}-{hashlib.sha256(str(tam).encode('utf-8')).hexdigest()[:10]}"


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
    yeni = data_dir / TRANSCRIPTS / f"{_artefact_stem(audio_path, data_dir)}.txt"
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


_RECORDING_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})_\d{2}-\d{2}-\d{2}(?:-(.+))?$")


def _meeting_path(audio_path: Path, data_dir: Path) -> Path:
    return data_dir / TRANSCRIPTS / f"{_artefact_stem(audio_path, data_dir)}.json"


def _read_meeting(audio_path: Path, data_dir: Path) -> dict:
    try:
        veri = json.loads(_meeting_path(audio_path, data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return veri if isinstance(veri, dict) else {}


def forget_meeting(audio_path: Path, data_dir: Path) -> None:
    """Drop what was remembered about a recording that was thrown away."""
    try:
        _meeting_path(audio_path, data_dir).unlink()
    except OSError:
        pass


def save_meeting(
    audio_path: Path,
    metadata: MeetingMetadata,
    data_dir: Path,
    *,
    note_path: Path | None = None,
    gaps: list[dict] | None = None,
    marks: list[dict] | None = None,
) -> None:
    """Remember what a recording is called and which note came out of it.

    The file name keeps only an ASCII slug, so a recording recovered after a
    crash or summarised again had no title, date or live notes of its own.
    The note's hash tells a note nobody touched from one edited by hand.
    Never raises: this is a convenience, the recording is not.
    """
    veri = _read_meeting(audio_path, data_dir)
    veri.update(
        title=metadata.title,
        date=metadata.date,
        attendees=list(metadata.attendees),
        description=metadata.description,
        user_notes=metadata.user_notes,
    )
    # Left out when unknown: "nothing went missing" and "nobody measured" are
    # different answers, and the panel shows them differently.
    if gaps is not None:
        veri["gaps"] = gaps
    if marks is not None:
        veri["marks"] = marks
    try:
        if note_path is not None:
            veri["note"] = str(note_path)
            veri["note_sha256"] = hashlib.sha256(note_path.read_bytes()).hexdigest()
        hedef = _meeting_path(audio_path, data_dir)
        hedef.parent.mkdir(parents=True, exist_ok=True)
        hedef.write_text(json.dumps(veri, ensure_ascii=False, indent=1), encoding="utf-8")
    except (OSError, ValueError):
        pass


def meeting_record(audio_path: Path, data_dir: Path) -> dict:
    """Everything saved about a recording; an empty dict when nothing was."""
    return _read_meeting(audio_path, data_dir)


def load_meeting(audio_path: Path, data_dir: Path) -> MeetingMetadata:
    """The meeting behind a recording: what was saved, else what the name says."""
    veri = _read_meeting(audio_path, data_dir)
    ad = _RECORDING_NAME.match(audio_path.stem)
    baslik = (ad.group(2) or "").replace("-", " ").strip().capitalize() if ad else ""
    return MeetingMetadata(
        title=str(veri.get("title") or baslik or audio_path.stem),
        date=str(veri.get("date") or (ad.group(1) if ad else date.today().isoformat())),
        attendees=[str(a) for a in veri.get("attendees") or []],
        description=str(veri.get("description") or ""),
        user_notes=str(veri.get("user_notes") or ""),
    )


def replaceable_note(audio_path: Path, data_dir: Path) -> Path | None:
    """The note written earlier for this recording, if nobody has changed it since."""
    veri = _read_meeting(audio_path, data_dir)
    try:
        yol = Path(veri["note"])
        if hashlib.sha256(yol.read_bytes()).hexdigest() == veri["note_sha256"]:
            return yol
    except (KeyError, TypeError, OSError, ValueError):
        pass
    return None


def update_meeting_record(audio_path: Path, data_dir: Path, **fields: object) -> None:
    """Set fields in what is remembered about a recording; None removes one. Never raises."""
    veri = _read_meeting(audio_path, data_dir)
    for key, value in fields.items():
        if value is None:
            veri.pop(key, None)
        else:
            veri[key] = value
    try:
        hedef = _meeting_path(audio_path, data_dir)
        hedef.parent.mkdir(parents=True, exist_ok=True)
        hedef.write_text(json.dumps(veri, ensure_ascii=False, indent=1), encoding="utf-8")
    except (OSError, ValueError, TypeError):
        pass


def recordings_awaiting_type(data_dir: Path) -> list[Path]:
    """Recordings transcribed but never summarised: nobody had said what kind of meeting they were."""
    found: list[Path] = []
    try:
        records = sorted((data_dir / TRANSCRIPTS).glob("*.json"))
    except OSError:
        return found
    for record in records:
        try:
            veri = json.loads(record.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(veri, dict) and veri.get("awaiting_type") and veri.get("audio"):
            found.append(Path(str(veri["audio"])))
    return found


def remember_folder(
    audio_path: Path, data_dir: Path, folder: Path, notes: tuple[tuple[str, Path], ...]
) -> None:
    """Remember the meeting's folder and each note in it, with the hash it was written with."""
    kept = _read_meeting(audio_path, data_dir).get("notes")
    kept = dict(kept) if isinstance(kept, dict) else {}
    for kind, path in notes:
        try:
            kept[kind] = {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        except OSError:
            continue
    update_meeting_record(audio_path, data_dir, folder=str(folder), notes=kept)


def replaceable_folder(audio_path: Path, data_dir: Path) -> tuple[Path | None, dict[str, Path]]:
    """The folder written earlier for this recording, and the notes in it nobody has changed since."""
    veri = _read_meeting(audio_path, data_dir)
    try:
        folder = Path(veri["folder"])
    except (KeyError, TypeError):
        return None, {}
    if not folder.is_dir():
        return None, {}
    untouched: dict[str, Path] = {}
    notes = veri.get("notes")
    for kind, note in (notes.items() if isinstance(notes, dict) else ()):
        try:
            path = Path(note["path"])
            if hashlib.sha256(path.read_bytes()).hexdigest() == note["sha256"]:
                untouched[str(kind)] = path
        except (KeyError, TypeError, OSError):
            continue
    return folder, untouched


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
