"""Tests for Markdown/Obsidian vault writer, Unicode slugification, and approval queue."""

from datetime import date
from pathlib import Path

from zabit.config import VaultConfig
from zabit.models import ActionItem, MeetingMetadata, SummaryResult
from zabit.vault_writer import slugify, write_to_vault


def test_slugify_turkish_and_unicode_characters():
    assert slugify("Çığır Açan Şehir Öğle Toplantısı!") == "cigir-acan-sehir-ogle-toplantisi"
    assert slugify("   ") == "toplanti"


def test_write_to_vault_matched_project_and_queue(tmp_path: Path):
    projects_dir = tmp_path / "Projects"
    (projects_dir / "acme-api").mkdir(parents=True)

    vault_cfg = VaultConfig(path=tmp_path, auto_sync=False)
    meta = MeetingMetadata(
        title="API Release Review",
        date="2026-12-02",
        attendees=["Alice", "Bob"],
    )
    summary = SummaryResult(
        project="acme-api",
        summary_markdown="## Executive Summary\n- Dry-run verified.",
        my_tasks=[
            ActionItem(
                title="Confirm migration window with Bob",
                owner="Alice",
                deadline="2026-12-04",
                description="Schedule maintenance slot",
            )
        ],
    )

    report = write_to_vault(vault_cfg, meta, summary, "[00:05] Alice: Sounds good.", language="en")
    assert report.note_path == projects_dir / "acme-api" / "Meetings" / "2026-12-02-api-release-review.md"
    assert report.note_path.exists()
    content = report.note_path.read_text(encoding="utf-8")
    assert "project: acme-api" in content
    assert "<summary>Raw Transcript</summary>" in content
    assert "[00:05] Alice: Sounds good." in content

    assert report.queue_path == tmp_path / "Pending-Tasks.md"
    assert report.tasks_added == 1
    queue_text = report.queue_path.read_text(encoding="utf-8")
    assert "- [ ] Confirm migration window with Bob | deadline: 2026-12-04 | Schedule maintenance slot (Source: [[2026-12-02-api-release-review]])" in queue_text

    # Collision check: second write with same title creates -2 suffix
    report2 = write_to_vault(vault_cfg, meta, summary, "[00:01] Alice: Again.", language="tr")
    assert report2.note_path.name == "2026-12-02-api-release-review-2.md"
    assert "<summary>Ham Transkript</summary>" in report2.note_path.read_text(encoding="utf-8")


def test_write_to_vault_unknown_project_goes_to_inbox(tmp_path: Path):
    vault_cfg = VaultConfig(path=tmp_path, auto_sync=False)
    meta = MeetingMetadata(title="General Sync", date="2026-12-02")
    summary = SummaryResult(
        project="unknown-project",
        summary_markdown="## Executive Summary\n- General discussion.",
        my_tasks=[],
    )
    report = write_to_vault(vault_cfg, meta, summary, "[00:01] Test.")
    assert report.note_path.parent == tmp_path / "Inbox"
    assert report.queue_path is None
    assert report.tasks_added == 0


def _header(note: Path) -> dict[str, str]:
    block = note.read_text(encoding="utf-8").split("---\n")[1]
    return dict(line.split(": ", 1) for line in block.splitlines())


def test_note_header_carries_its_own_dates_and_status(tmp_path: Path):
    vault_cfg = VaultConfig(path=tmp_path, auto_sync=False)
    meta = MeetingMetadata(title="Late Write-up", date="2020-01-02")
    summary = SummaryResult(project="", summary_markdown="created: 1999-01-01", my_tasks=[])
    today = date.today().isoformat()

    note = write_to_vault(vault_cfg, meta, summary, "[00:01] Test.").note_path
    header = _header(note)
    assert header["date"] == "2020-01-02"
    assert (header["created"], header["modified"], header["status"]) == (today, today, "active")

    # Rewriting keeps the day the note was first written.
    note.write_text(
        note.read_text(encoding="utf-8").replace(f"created: {today}", "created: 2020-01-05", 1),
        encoding="utf-8",
    )
    write_to_vault(vault_cfg, meta, summary, "[00:01] Test.", replace=note)
    header = _header(note)
    assert (header["created"], header["modified"]) == ("2020-01-05", today)

    # A note from before these fields existed has only the body's look-alike.
    note.write_text("---\ntitle: Old\n---\n\ncreated: 1999-01-01\n", encoding="utf-8")
    write_to_vault(vault_cfg, meta, summary, "[00:01] Test.", replace=note)
    assert _header(note)["created"] == today
