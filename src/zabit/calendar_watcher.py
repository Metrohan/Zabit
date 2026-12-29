"""Read-only Google Calendar watcher for upcoming meeting detection."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from zabit.config import CalendarConfig

CALENDAR_SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]

_MEETING_URL_RE = re.compile(
    r"https?://(?:meet\.google\.com|[\w.-]*zoom\.us|teams\.microsoft\.com|[\w.-]*webex\.com)/\S+",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class CalendarEvent:
    """Normalized calendar event for meeting recording and Claude context."""

    event_id: str
    title: str
    start: datetime
    end: datetime
    attendees: list[str] = field(default_factory=list)
    description: str = ""
    meeting_url: str | None = None
    self_declined: bool = False


def _parse_iso_datetime(value: str) -> datetime:
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def parse_calendar_event(raw: dict[str, Any]) -> CalendarEvent | None:
    """Convert a Google Calendar API event dict to CalendarEvent, or None if not timed/active."""
    if raw.get("status") == "cancelled":
        return None

    start_raw = (raw.get("start") or {}).get("dateTime")
    end_raw = (raw.get("end") or {}).get("dateTime")
    if not start_raw or not end_raw:
        # All-day event (only has "date"), skip
        return None

    event_id = str(raw.get("id") or "").strip()
    if not event_id:
        return None

    title = str(raw.get("summary") or "Adsız Toplantı").strip()
    description = str(raw.get("description") or "").strip()

    attendees: list[str] = []
    self_declined = False
    for att in raw.get("attendees") or []:
        if not isinstance(att, dict):
            continue
        if att.get("self") and att.get("responseStatus") == "declined":
            self_declined = True
        label = str(att.get("displayName") or att.get("email") or "").strip()
        if label:
            attendees.append(label)

    meeting_url = raw.get("hangoutLink")
    if not meeting_url:
        conf = raw.get("conferenceData") or {}
        for ep in conf.get("entryPoints") or []:
            if isinstance(ep, dict) and ep.get("entryPointType") == "video" and ep.get("uri"):
                meeting_url = str(ep["uri"])
                break
    if not meeting_url:
        haystack = f"{raw.get('location') or ''} {description}"
        match = _MEETING_URL_RE.search(haystack)
        if match:
            meeting_url = match.group(0)

    return CalendarEvent(
        event_id=event_id,
        title=title,
        start=_parse_iso_datetime(start_raw),
        end=_parse_iso_datetime(end_raw),
        attendees=attendees,
        description=description,
        meeting_url=str(meeting_url) if meeting_url else None,
        self_declined=self_declined,
    )


def is_recordable_meeting(event: CalendarEvent, *, only_with_link_or_attendees: bool = True) -> bool:
    """Return True if the event looks like a real meeting worth prompting for."""
    if event.self_declined:
        return False
    if not only_with_link_or_attendees:
        return True
    return bool(event.meeting_url) or len(event.attendees) >= 2


def find_due_events(
    events: list[CalendarEvent],
    *,
    now: datetime,
    notified_ids: set[str],
    lead_minutes: int = 1,
    only_with_link_or_attendees: bool = True,
) -> list[CalendarEvent]:
    """Select unnotified meetings starting within `lead_minutes` or currently in progress."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    horizon = now + timedelta(minutes=lead_minutes)
    due: list[CalendarEvent] = []
    for ev in events:
        if ev.event_id in notified_ids:
            continue
        if not is_recordable_meeting(ev, only_with_link_or_attendees=only_with_link_or_attendees):
            continue
        if ev.start <= horizon and ev.end > now:
            due.append(ev)
    due.sort(key=lambda e: e.start)
    return due


# Someone who closes the Google window must get the sign-in button back.
SIGN_IN_TIMEOUT_SECONDS = 300


def google_client_problem(client: Any) -> str | None:
    """Why this credentials.json content cannot sign anyone in, or None.

    A file that merely exists proved nothing: a placeholder with one-letter
    values passed as "ready" and the sign-in then failed without a word.
    """
    if not isinstance(client, dict) or not isinstance(client.get("installed"), dict):
        if isinstance(client, dict) and "web" in client:
            return "Bu bir web uygulaması kimliği. Google Cloud'da türü 'Masaüstü uygulaması' olan bir kimlik oluştur."
        return "Google OAuth Desktop credentials.json biçimi geçersiz ('installed' anahtarı yok)."
    values = client["installed"]
    if not str(values.get("client_id", "")).endswith(".apps.googleusercontent.com") or not all(
        values.get(key) for key in ("client_secret", "auth_uri", "token_uri")
    ):
        return "Bu dosya gerçek bir Google kimliği değil. Google Cloud'dan indirdiğin JSON dosyasını değiştirmeden yükle."
    return None


def has_google_client(credentials_path: Path) -> bool:
    try:
        return google_client_problem(json.loads(credentials_path.read_text(encoding="utf-8"))) is None
    except (OSError, ValueError):
        return False


def authenticate_google_calendar(credentials_path: Path, token_path: Path) -> Any:
    """Run or refresh Desktop OAuth2 read-only credentials for Google Calendar."""
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as exc:
        raise RuntimeError(
            'Google Calendar bağımlılıkları kurulu değil: pip install -e ".[calendar]"'
        ) from exc

    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), CALENDAR_SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not credentials_path.exists():
                raise FileNotFoundError(
                    f"Google OAuth credentials.json bulunamadı: {credentials_path}\n"
                    "Google Cloud Console -> Desktop App OAuth client indirip bu yola koy."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), CALENDAR_SCOPES)
            try:
                creds = flow.run_local_server(port=0, timeout_seconds=SIGN_IN_TIMEOUT_SECONDS)
            except AttributeError as exc:  # what the library raises when nobody answers
                raise RuntimeError("Beş dakika içinde Google onayı gelmedi. Yeniden dene.") from exc

        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(creds.to_json(), encoding="utf-8")
        try:
            os.chmod(token_path, 0o600)
        except OSError:
            pass

    return creds


class CalendarSignInNeeded(RuntimeError):
    """The saved sign-in no longer works; only the user can renew it."""


def saved_calendar_service(token_path: Path) -> Any:
    """Calendar service from the saved sign-in, never opening a browser.

    A panel that is merely open must not put a Google window on the screen,
    which is what authenticate_google_calendar does when the token is dead.
    """
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    try:
        creds = Credentials.from_authorized_user_file(str(token_path), CALENDAR_SCOPES)
        if not creds.valid:
            creds.refresh(Request())
    except (RefreshError, ValueError) as exc:
        raise CalendarSignInNeeded(str(exc)) from exc
    return build("calendar", "v3", credentials=creds, cache_discovery=False)


class GoogleCalendarWatcher:
    """Polls Google Calendar for upcoming meetings (read-only)."""

    def __init__(
        self,
        cfg: CalendarConfig,
        *,
        service: Any | None = None,
        interactive: bool = True,
    ) -> None:
        self.cfg = cfg
        self._service = service
        self._interactive = interactive

    @property
    def signed_in(self) -> bool:
        """False when asking Google would mean opening a sign-in page."""
        return self._service is not None or self.cfg.token_file.exists()

    def forget_service(self) -> None:
        """Drop the connection, so the next request uses the current sign-in."""
        self._service = None

    def _get_service(self) -> Any:
        if self._service is not None:
            return self._service
        if not self._interactive:
            self._service = saved_calendar_service(self.cfg.token_file)
            return self._service
        try:
            from googleapiclient.discovery import build
        except ImportError as exc:
            raise RuntimeError(
                'Google Calendar bağımlılıkları kurulu değil: pip install -e ".[calendar]"'
            ) from exc

        creds = authenticate_google_calendar(self.cfg.credentials_file, self.cfg.token_file)
        self._service = build("calendar", "v3", credentials=creds, cache_discovery=False)
        return self._service

    def fetch_upcoming(self, *, now: datetime | None = None, window_minutes: int = 15) -> list[CalendarEvent]:
        """Fetch active timed events overlapping [now - 5m, now + window_minutes]."""
        ref = now or datetime.now(timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)

        time_min = (ref - timedelta(minutes=5)).isoformat()
        time_max = (ref + timedelta(minutes=window_minutes)).isoformat()

        service = self._get_service()
        resp = (
            service.events()
            .list(
                calendarId=self.cfg.calendar_id,
                timeMin=time_min,
                timeMax=time_max,
                singleEvents=True,
                orderBy="startTime",
                maxResults=20,
            )
            .execute()
        )
        events: list[CalendarEvent] = []
        for item in resp.get("items") or []:
            parsed = parse_calendar_event(item)
            if parsed is not None:
                events.append(parsed)
        return events
