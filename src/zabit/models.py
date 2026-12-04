"""Core data models for zabit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class Segment:
    """Single timestamped speech segment."""

    start: float
    end: float
    text: str
    speaker: str | None = None


@dataclass(slots=True)
class MeetingMetadata:
    """Context about the meeting (from Google Calendar, CLI flags, or live notes)."""

    title: str
    date: str  # YYYY-MM-DD
    attendees: list[str] = field(default_factory=list)
    description: str = ""
    user_notes: str = ""


@dataclass(slots=True)
class ActionItem:
    """Single action item assigned to a person."""

    title: str
    owner: str
    deadline: str = "belirsiz"
    description: str = ""


@dataclass(slots=True)
class SummaryResult:
    """Structured output returned by the summarizer."""

    project: str  # Matched project folder name or "inbox"
    summary_markdown: str
    my_tasks: list[ActionItem] = field(default_factory=list)
    raw_output: str = ""
    provider_used: str = ""
