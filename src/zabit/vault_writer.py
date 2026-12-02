"""Obsidian / Markdown second-brain writer: meeting note, approval queue, and optional sync."""

from __future__ import annotations

import platform
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from zabit.config import VaultConfig
from zabit.models import ActionItem, MeetingMetadata, SummaryResult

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
) -> str:
    """Render the full Markdown note for the vault."""
    attendees_yaml = ", ".join(metadata.attendees) if metadata.attendees else ""
    lines = [
        "---",
        f"title: {metadata.title}",
        f"date: {metadata.date}",
        f"project: {matched_project}",
        f"attendees: [{attendees_yaml}]",
        f"summarizer: {summary.provider_used or 'claude'}",
        "type: meeting",
        "tags: [toplanti, transkript]",
        "---",
        "",
        f"# {metadata.title} ({metadata.date})",
        "",
        summary.summary_markdown.strip(),
        "",
        "---",
        "",
        "<details>",
        "<summary>Ham Transkript</summary>",
        "",
        "```text",
        transcript.strip(),
        "```",
        "",
        "</details>",
        "",
    ]
    return "\n".join(lines)


def _format_todo_line(task: ActionItem, note_stem: str) -> str:
    desc = task.description.strip()
    source_ref = f"(Kaynak: [[{note_stem}]])"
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
) -> Path | None:
    """Append user's own action items to the vault approval queue in Markdown checkbox format."""
    if not tasks:
        return None

    queue_path = vault_cfg.path / vault_cfg.approval_queue
    queue_path.parent.mkdir(parents=True, exist_ok=True)

    if not queue_path.exists():
        header = (
            "# Onay Bekleyen Toplantı Görevleri\n\n"
            "<!--\n"
            "Toplantı pipeline'ı tarafından otomatik çıkarılan görevler burada birikir.\n"
            "Onaylanan maddeler `🎯 100-Command-Center/Todo.md` içine taşınır.\n"
            "-->\n\n"
        )
        queue_path.write_text(header, encoding="utf-8")

    section_lines = [
        f"## {meeting_date} · {meeting_title} (`{project}`)",
        "",
        *[_format_todo_line(t, note_stem) for t in tasks],
        "",
    ]
    with queue_path.open("a", encoding="utf-8") as fh:
        fh.write("\n".join(section_lines) + "\n")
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
        proc = subprocess.run(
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


def write_to_vault(
    vault_cfg: VaultConfig,
    metadata: MeetingMetadata,
    summary: SummaryResult,
    transcript: str,
    *,
    do_sync: bool | None = None,
) -> WriteReport:
    """Write the meeting note and approval queue items into the vault."""
    known_projects = set(list_vault_projects(vault_cfg))
    if summary.project in known_projects:
        matched_project = summary.project
        target_dir = vault_cfg.path / vault_cfg.projects_dir / matched_project / "Toplantilar"
    else:
        matched_project = "inbox"
        target_dir = vault_cfg.path / vault_cfg.inbox_dir

    target_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{metadata.date}-{slugify(metadata.title)}"
    note_path = _unique_path(target_dir, stem)

    note_content = render_meeting_note(
        metadata,
        summary,
        transcript,
        matched_project=matched_project,
    )
    note_path.write_text(note_content, encoding="utf-8")

    queue_path = append_approval_queue(
        vault_cfg,
        summary.my_tasks,
        meeting_title=metadata.title,
        meeting_date=metadata.date,
        project=matched_project,
        note_stem=note_path.stem,
    )

    should_sync = vault_cfg.auto_sync if do_sync is None else do_sync
    if should_sync:
        synced, sync_msg = run_beyin_sync(vault_cfg.path)
    else:
        synced, sync_msg = (False, "auto_sync kapalı.")

    return WriteReport(
        note_path=note_path,
        queue_path=queue_path,
        tasks_added=len(summary.my_tasks),
        synced=synced,
        sync_message=sync_msg,
    )
