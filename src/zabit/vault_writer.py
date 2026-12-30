"""Obsidian / Markdown second-brain writer: meeting note, approval queue, and optional sync."""

from __future__ import annotations

import platform
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from zabit.config import VaultConfig
from zabit.meeting_types import TYPES
from zabit.models import ActionItem, MeetingMetadata, SummaryResult
from zabit import _proc

_TR_MAP = str.maketrans(
    {
        "ç": "c",
        "Ç": "c",
        "ğ": "g",
        "Ğ": "g",
        "ı": "i",
        "İ": "i",
        "I": "i",
        "ö": "o",
        "Ö": "o",
        "ş": "s",
        "Ş": "s",
        "ü": "u",
        "Ü": "u",
    }
)


@dataclass(frozen=True, slots=True)
class WriteReport:
    note_path: Path
    queue_path: Path | None
    tasks_added: int
    synced: bool
    sync_message: str
    # Every note written for the meeting, by type; empty for a single-note meeting.
    notes: tuple[tuple[str, Path], ...] = ()


def slugify(text: str, max_len: int = 60) -> str:
    """Convert a meeting title into a filesystem-safe ASCII kebab-case slug."""
    normalized = text.translate(_TR_MAP).lower()
    normalized = re.sub(r"[^a-z0-9]+", "-", normalized).strip("-")
    if not normalized:
        return "toplanti"
    return normalized[:max_len].rstrip("-") or "toplanti"


def list_vault_projects(vault_cfg: VaultConfig) -> list[str]:
    """Discover existing project folder names under `🏰 300-Projects/`."""
    projects_root = vault_cfg.path / vault_cfg.projects_dir
    if not projects_root.is_dir():
        return []
    return sorted(
        entry.name
        for entry in projects_root.iterdir()
        if entry.is_dir() and not entry.name.startswith(".")
    )


def _unique_path(directory: Path, stem: str, suffix: str = ".md") -> Path:
    candidate = directory / f"{stem}{suffix}"
    if not candidate.exists():
        return candidate
    idx = 2
    while True:
        candidate = directory / f"{stem}-{idx}{suffix}"
        if not candidate.exists():
            return candidate
        idx += 1


def render_meeting_note(
    metadata: MeetingMetadata,
    summary: SummaryResult,
    transcript: str,
    *,
    matched_project: str,
    language: str = "en",
    created: str | None = None,
) -> str:
    """Render the full Markdown note for the vault.

    `date` is the day of the meeting; `created` and `modified` are about the
    note itself, which may be written days later from a recovered recording.
    """
    today = date.today().isoformat()
    attendees_yaml = ", ".join(metadata.attendees) if metadata.attendees else ""
    is_tr = language.lower().startswith("tr")
    transcript_label = "Ham Transkript" if is_tr else "Raw Transcript"
    tags_yaml = "[toplanti, transkript]" if is_tr else "[meeting, transcript]"
    lines = [
        "---",
        f"title: {metadata.title}",
        f"date: {metadata.date}",
        f"created: {created or today}",
        f"modified: {today}",
        "status: active",
        f"project: {matched_project}",
        f"attendees: [{attendees_yaml}]",
        f"summarizer: {summary.provider_used or 'claude'}",
        "type: meeting",
        f"tags: {tags_yaml}",
        "---",
        "",
        f"# {metadata.title} ({metadata.date})",
        "",
        summary.summary_markdown.strip(),
        "",
        "---",
        "",
        "<details>",
        f"<summary>{transcript_label}</summary>",
        "",
        "```text",
        transcript.strip(),
        "```",
        "",
        "</details>",
        "",
    ]
    return "\n".join(lines)


def _created_of(note_path: Path) -> str | None:
    """The `created` day in an existing note's frontmatter, if it carries one."""
    if not note_path.exists():
        return None
    header = re.match(r"---\n(.*?)\n---\n", note_path.read_text(encoding="utf-8"), re.S)
    found = re.search(r"^created: *(\d{4}-\d{2}-\d{2})$", header.group(1), re.M) if header else None
    return found.group(1) if found else None


def _format_todo_line(task: ActionItem, note_stem: str, *, language: str = "en") -> str:
    desc = task.description.strip()
    source_word = "Kaynak" if language.lower().startswith("tr") else "Source"
    source_ref = f"({source_word}: [[{note_stem}]])"
    full_desc = f"{desc} {source_ref}".strip() if desc else source_ref
    return f"- [ ] {task.title} | deadline: {task.deadline} | {full_desc}"


def append_approval_queue(
    vault_cfg: VaultConfig,
    tasks: list[ActionItem],
    *,
    meeting_title: str,
    meeting_date: str,
    project: str,
    note_stem: str,
    language: str = "en",
) -> Path | None:
    """Append user's own action items to the vault approval queue in Markdown checkbox format."""
    if not tasks:
        return None

    queue_path = vault_cfg.path / vault_cfg.approval_queue
    queue_path.parent.mkdir(parents=True, exist_ok=True)

    if not queue_path.exists():
        if language.lower().startswith("tr"):
            header = (
                "# Onay Bekleyen Toplantı Görevleri\n\n"
                "<!--\n"
                "Zabıt tarafından otomatik çıkarılan görevler burada birikir.\n"
                "Onaylanan maddeler ana görev listenize taşınır.\n"
                "-->\n\n"
            )
        else:
            header = (
                "# Pending Meeting Tasks\n\n"
                "<!--\n"
                "Action items extracted automatically by Zabit land here for review.\n"
                "Move approved items into your main task list.\n"
                "-->\n\n"
            )
        queue_path.write_text(header, encoding="utf-8")

    section_lines = [
        f"## {meeting_date} · {meeting_title} (`{project}`)",
        "",
        *[_format_todo_line(t, note_stem, language=language) for t in tasks],
        "",
    ]
    govde = "\n".join(section_lines) + "\n"
    # The queue lives in the same vault as the note, so it is held to the same
    # rule; a task line is where a model is most likely to reach for a dash.
    if vault_cfg.avoid_em_dash:
        govde = enforce_no_em_dash(govde)
    with queue_path.open("a", encoding="utf-8") as fh:
        fh.write(govde)
    return queue_path


def run_beyin_sync(vault_path: Path) -> tuple[bool, str]:
    """Run `beyin.py sync` in the vault root if beyin.py is present."""
    beyin_script = vault_path / "beyin.py"
    if not beyin_script.exists():
        return (False, "beyin.py bulunamadı; sync atlandı.")

    if platform.system().lower() == "windows":
        cmd = ["py", "-3", str(beyin_script), "sync"]
    else:
        cmd = [sys.executable, str(beyin_script), "sync"]

    try:
        proc = _proc.run(
            cmd,
            cwd=str(vault_path),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return (False, f"beyin.py sync çalıştırılamadı: {exc}")

    if proc.returncode == 0:
        return (True, "beyin.py sync başarılı.")
    detail = (proc.stderr or proc.stdout).strip().splitlines()
    first_line = detail[0] if detail else f"çıkış {proc.returncode}"
    return (False, f"beyin.py sync tamamlanamadı: {first_line}")


def enforce_no_em_dash(text: str) -> str:
    """Turn em and en dashes into the hyphen the vault allows.

    The rule is already in the summariser's prompt, and the model follows it
    most of the time: measured 28 Dec, a note written with the rule switched on
    still carried one em dash and the vault's own hook rejected it. A rule an
    LLM is asked to follow is not a guarantee, so the guarantee is made here.

    The replacement is deliberately the narrowest one that keeps the sentence
    intact: an em dash sets off a parenthetical, and a spaced hyphen reads the
    same way, which is why the vault allows it. Nothing else about the text is
    touched.
    """
    return text.replace("\u2014", "-").replace("\u2013", "-")


def write_to_vault(
    vault_cfg: VaultConfig,
    metadata: MeetingMetadata,
    summary: SummaryResult,
    transcript: str,
    *,
    do_sync: bool | None = None,
    language: str = "en",
    replace: Path | None = None,
) -> WriteReport:
    """Write the meeting note and approval queue items into the vault.

    `replace` is the untouched note of an earlier run over the same recording:
    it is written over where it stands, and its tasks are not queued twice.
    """
    known_projects = set(list_vault_projects(vault_cfg))
    if summary.project in known_projects:
        matched_project = summary.project
        subdir = vault_cfg.meetings_subdir.strip() or "Meetings"
        target_dir = vault_cfg.path / vault_cfg.projects_dir / matched_project / subdir
    else:
        matched_project = "inbox"
        target_dir = vault_cfg.path / vault_cfg.inbox_dir

    if replace is not None:
        target_dir = replace.parent
        if target_dir == vault_cfg.path / vault_cfg.inbox_dir:
            matched_project = "inbox"
        else:
            matched_project = target_dir.parent.name
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{metadata.date}-{slugify(metadata.title)}"
    note_path = replace or _unique_path(target_dir, stem)

    note_content = render_meeting_note(
        metadata,
        summary,
        transcript,
        matched_project=matched_project,
        language=language,
        created=_created_of(replace) if replace else None,
    )
    if vault_cfg.avoid_em_dash:
        note_content = enforce_no_em_dash(note_content)
    note_path.write_text(note_content, encoding="utf-8")

    tasks = summary.my_tasks
    if replace is not None:
        # The model words the same task differently each time, so comparing
        # titles would not find the duplicates. The source link does.
        queue = vault_cfg.path / vault_cfg.approval_queue
        if queue.exists() and f"[[{note_path.stem}]]" in queue.read_text(encoding="utf-8"):
            tasks = []
    queue_path = append_approval_queue(
        vault_cfg,
        tasks,
        meeting_title=metadata.title,
        meeting_date=metadata.date,
        project=matched_project,
        note_stem=note_path.stem,
        language=language,
    )

    should_sync = vault_cfg.auto_sync if do_sync is None else do_sync
    if should_sync:
        synced, sync_msg = run_beyin_sync(vault_cfg.path)
    else:
        synced, sync_msg = (False, "auto_sync kapalı.")

    return WriteReport(
        note_path=note_path,
        queue_path=queue_path,
        tasks_added=len(tasks),
        synced=synced,
        sync_message=sync_msg,
    )


# --- one folder per meeting ----------------------------------------------------


def _unique_dir(parent: Path, stem: str) -> Path:
    candidate = parent / stem
    idx = 2
    while candidate.exists():
        candidate = parent / f"{stem}-{idx}"
        idx += 1
    return candidate


def transcript_note_name(language: str) -> str:
    return "transkript" if language.lower().startswith("tr") else "transcript"


def render_transcript_note(metadata: MeetingMetadata, transcript: str, *, project: str, language: str) -> str:
    today = date.today().isoformat()
    is_tr = language.lower().startswith("tr")
    lines = [
        "---",
        f"title: {metadata.title} ({'transkript' if is_tr else 'transcript'})",
        f"date: {metadata.date}",
        f"created: {today}",
        f"modified: {today}",
        "status: active",
        f"project: {project}",
        "type: transcript",
        f"tags: {'[toplanti, transkript]' if is_tr else '[meeting, transcript]'}",
        "---",
        "",
        f"# {metadata.title} ({metadata.date})",
        "",
        "```text",
        transcript.strip(),
        "```",
        "",
    ]
    return "\n".join(lines)


def render_typed_note(
    metadata: MeetingMetadata,
    summary: SummaryResult,
    *,
    meeting_type: str,
    type_source: str,
    project: str,
    transcript_link: str,
    language: str,
    created: str | None = None,
) -> str:
    """One summary of a meeting, in the shape of one type; the transcript is linked, not repeated."""
    today = date.today().isoformat()
    is_tr = language.lower().startswith("tr")
    attendees_yaml = ", ".join(metadata.attendees) if metadata.attendees else ""
    kind = TYPES[meeting_type].name(language)
    lines = [
        "---",
        f"title: {metadata.title} ({kind})",
        f"date: {metadata.date}",
        f"created: {created or today}",
        f"modified: {today}",
        "status: active",
        f"project: {project}",
        f"attendees: [{attendees_yaml}]",
        f"summarizer: {summary.provider_used or 'claude'}",
        "type: meeting",
        f"meeting_type: {meeting_type}",
        f"meeting_type_source: {type_source}",
        f"tags: {'[toplanti]' if is_tr else '[meeting]'}",
        "---",
        "",
        f"# {metadata.title} ({metadata.date})",
        "",
        f"*{kind}* · [[{transcript_link}|{'Ham transkript' if is_tr else 'Raw transcript'}]]",
        "",
        summary.summary_markdown.strip(),
        "",
    ]
    return "\n".join(lines)


def write_meeting_folder(
    vault_cfg: VaultConfig,
    metadata: MeetingMetadata,
    summaries: list[tuple[str, SummaryResult]],
    transcript: str,
    *,
    type_source: str = "user",
    do_sync: bool | None = None,
    language: str = "en",
    folder: Path | None = None,
    untouched: dict[str, Path] | None = None,
) -> WriteReport:
    """Write a meeting as a folder: the transcript once, and one note per type.

    `summaries` is [(type key, summary)], in the order the person chose them;
    the first one decides the project and supplies the tasks, so asking for a
    second shape does not queue every task twice.

    `folder` is the folder of an earlier run over the same recording, and
    `untouched` the notes in it that nobody has edited since: those are written
    over. A note that was edited by hand is kept, and the new one goes beside it.
    """
    if not summaries:
        raise ValueError("write_meeting_folder: at least one summary is needed")
    first = summaries[0][1]
    known_projects = set(list_vault_projects(vault_cfg))
    if folder is not None:
        parent = folder.parent
        project = "inbox" if parent == vault_cfg.path / vault_cfg.inbox_dir else parent.parent.name
    elif first.project in known_projects:
        project = first.project
        parent = vault_cfg.path / vault_cfg.projects_dir / project / (vault_cfg.meetings_subdir.strip() or "Meetings")
    else:
        project = "inbox"
        parent = vault_cfg.path / vault_cfg.inbox_dir
    if folder is None:
        parent.mkdir(parents=True, exist_ok=True)
        folder = _unique_dir(parent, f"{metadata.date}-{slugify(metadata.title)}")
    folder.mkdir(parents=True, exist_ok=True)

    def clean(text: str) -> str:
        return enforce_no_em_dash(text) if vault_cfg.avoid_em_dash else text

    transcript_path = folder / f"{transcript_note_name(language)}.md"
    if not transcript_path.exists():
        transcript_path.write_text(
            clean(render_transcript_note(metadata, transcript, project=project, language=language)), encoding="utf-8"
        )
    # The folder is part of the link: every meeting has a note called "egitim".
    transcript_link = f"{folder.name}/{transcript_path.stem}"

    untouched = untouched or {}
    written: list[tuple[str, Path]] = []
    for key, summary in summaries:
        stem = TYPES[key].file_stem(language)
        target = folder / f"{stem}.md"
        if target.exists() and untouched.get(key) != target:
            target = _unique_path(folder, stem)
        target.write_text(
            clean(
                render_typed_note(
                    metadata,
                    summary,
                    meeting_type=key,
                    type_source=type_source,
                    project=project,
                    transcript_link=transcript_link,
                    language=language,
                    created=_created_of(target),
                )
            ),
            encoding="utf-8",
        )
        written.append((key, target))

    first_note = written[0][1]
    tasks = first.my_tasks
    queue = vault_cfg.path / vault_cfg.approval_queue
    if queue.exists() and f"[[{folder.name}/" in queue.read_text(encoding="utf-8"):
        tasks = []  # this meeting's tasks are already waiting there
    queue_path = append_approval_queue(
        vault_cfg,
        tasks,
        meeting_title=metadata.title,
        meeting_date=metadata.date,
        project=project,
        note_stem=f"{folder.name}/{first_note.stem}",
        language=language,
    )

    should_sync = vault_cfg.auto_sync if do_sync is None else do_sync
    synced, sync_msg = run_beyin_sync(vault_cfg.path) if should_sync else (False, "auto_sync kapalı.")
    return WriteReport(
        note_path=first_note,
        queue_path=queue_path,
        tasks_added=len(tasks),
        synced=synced,
        sync_message=sync_msg,
        notes=tuple(written),
    )
