"""UTC time windows and the public timeline response."""

import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from refshell.core.models import RefError


def now_utc() -> datetime:
    return datetime.now(UTC)


def timestamp(value: str) -> datetime:
    try:
        instant = datetime.fromisoformat(value)
        if instant.tzinfo is not None:
            return instant.astimezone(UTC)
    except (ValueError, OverflowError):
        pass
    raise RefError(
        "invalid_time", "Use an ISO timestamp with a time zone, like 2026-01-01T12:00:00Z."
    )


class Window(BaseModel):
    start: datetime
    end: datetime


def window(
    last: str | None, since: str | None, until: str | None, clock: Callable[[], datetime] = now_utc
) -> Window:
    if last is not None and (since is not None or until is not None):
        raise RefError("invalid_window", "Use --last alone or --since with an optional --until.")
    if until is not None and since is None:
        raise RefError("invalid_window", "Specify --since when using --until.")
    end = timestamp(until) if until is not None else clock().astimezone(UTC)
    if since is not None:
        start = timestamp(since)
    else:
        match = re.fullmatch(r"([1-9][0-9]{0,8})([mhd])", last if last is not None else "1d")
        if not match:
            raise RefError("invalid_duration", "Choose a positive duration such as 30m, 2h or 1d.")
        try:
            start = end - timedelta(
                seconds=int(match[1]) * {"m": 60, "h": 3600, "d": 86400}[match[2]]
            )
        except OverflowError:
            raise RefError("invalid_duration", "Choose a shorter duration.") from None
    if start >= end or start.year < 1970:
        raise RefError(
            "invalid_window", "Start in 1970 or later and choose an end after the start."
        )
    return Window(start=start, end=end)


class Change(BaseModel):
    path: str
    change: str
    previous_path: str | None = None


class TimelineEvent(BaseModel):
    event_id: str
    source: Literal["git", "execution", "file", "process", "port", "docker"]
    source_id: str
    source_time: datetime | None
    observed_at: datetime
    summary: str
    parents: list[str] = Field(default_factory=list)
    changes: list[Change] = Field(default_factory=list)
    changes_available: bool = True
    operation: str | None = None
    activity: str | None = None
    status: str | None = None
    exit_code: int | None = None
    duration_ms: int | None = None
    diff: str | None = None
    diff_truncated: bool = False

    def sort_key(self) -> tuple[datetime, str, str]:
        return self.source_time or self.observed_at, self.source, self.event_id


class Coverage(BaseModel):
    target: str
    head: str | None = None
    git_available: bool = False
    status_available: bool = False
    shallow: bool = False
    truncated: bool = False
    git_scope: str = (
        "Commits reachable from HEAD by commit time. Merges compare with the first parent."
    )
    executions: bool = False
    snapshots_available: bool = False
    tracking: list[dict[str, object]] = Field(default_factory=list)
    runtime_available: bool = False
    runtime: list[dict[str, object]] = Field(default_factory=list)
    docker: str = "not requested"
    notes: list[str] = Field(default_factory=list)


class Timeline(BaseModel):
    window: Window
    events: list[TimelineEvent] = Field(default_factory=list)
    current_changes: list[dict[str, str]] = Field(default_factory=list)
    coverage: Coverage
    collection: dict[str, object] | None = None
    analysis: dict[str, object] | None = None
