"""Read tracker coverage and bounded text comparisons for the requested scope."""

import difflib
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from refshell.adapters import filesystem as fs
from refshell.core.models import Local
from refshell.core.privacy import clean_output, redact
from refshell.core.storage import Store
from refshell.timeline.events import Change, Timeline, TimelineEvent
from refshell.timeline.journal import iso, maintain, scope

MAX_EVENTS = 200
MAX_DIFF = 8192
MAX_TOTAL = 65536


def _diff(db: sqlite3.Connection, old: str | None, new: str | None, limit: int) -> tuple[str, bool]:
    truncated = False

    def lines(digest: str | None) -> list[str]:
        nonlocal truncated
        if digest is None:
            return []
        data: bytes = db.execute(
            "SELECT data FROM tracking_blobs WHERE digest=?", (digest,)
        ).fetchone()[0]
        parts = clean_output(data.decode("utf-8")).splitlines()
        if len(parts) > 512 or any(len(s) > 512 for s in parts[:512]):
            truncated = True
        return [s[:512] for s in parts[:512]]

    delta = difflib.unified_diff(
        lines(old), lines(new), fromfile="before", tofile="after", lineterm=""
    )
    output = "\n".join(delta)
    return redact(output[:limit]), truncated or len(output) > limit


def append(store: Store, report: Timeline, local: Local, now: datetime, show_diff: bool) -> None:
    coverage = report.coverage
    start, end = report.window.start.timestamp(), report.window.end.timestamp()
    target = Path(local.path)
    folder = target if local.kind == "directory" else target.parent
    with store.connect(write=True) as db:
        maintain(db, now.timestamp())
        base = next(
            (
                p
                for p in (folder, *folder.parents)
                if db.execute(
                    "SELECT 1 FROM tracking_sessions WHERE root=? AND ready<=? AND heartbeat>=?",
                    (str(p), end, start),
                ).fetchone()
            ),
            None,
        )
    if base is None:
        coverage.notes.append(
            "No tracker coverage for this period. Earlier file edits are unknown."
        )
        return
    key = scope(fs.local(base))
    relative = target.relative_to(base).as_posix()
    prefix = relative + "/"
    with store.connect() as db:
        sessions = db.execute(
            "SELECT id,state,ready,heartbeat,content,skipped,gaps FROM tracking_sessions "
            "WHERE scope=? AND ready<=? AND heartbeat>=? ORDER BY ready",
            (key, end, start),
        ).fetchall()
        for sid, state, ready, beat, content, skipped, gaps in sessions:
            snapshots = bool(
                db.execute(
                    "SELECT 1 FROM tracking_events WHERE session=? "
                    "AND after_hash IS NOT NULL LIMIT 1",
                    (sid,),
                ).fetchone()
            )
            coverage.snapshots_available |= snapshots
            coverage.tracking.append(
                {
                    "session": sid,
                    "root": str(base),
                    "state": state,
                    "from": iso(max(ready, start)),
                    "through": iso(min(beat, end)),
                    "content": bool(content),
                    "gaps": gaps,
                    "skips": skipped != "{}",
                }
            )
        if not sessions:
            coverage.notes.append("No matching tracker session for this folder identity.")
            return
        coverage.notes.append(
            "File times are observations. Edits between checks or outside sessions are unknown."
        )
        if coverage.git_available:
            coverage.notes.append("A commit and a file observation may describe the same change.")
        if not coverage.snapshots_available:
            coverage.notes.append("No retained text snapshots for this project in these sessions.")
        rows = db.execute(
            "SELECT e.id,e.observed,e.action,e.path,e.previous,e.before_hash,e.after_hash "
            "FROM tracking_events e JOIN tracking_sessions s ON e.session=s.id "
            "WHERE s.scope=? AND action!='baseline' AND observed BETWEEN ? AND ? "
            "AND (?='.' OR path=? OR previous=? OR (? AND "
            "(substr(path,1,?)=? OR substr(previous,1,?)=?))) "
            "ORDER BY observed DESC,e.id DESC LIMIT ?",
            (
                key,
                start,
                end,
                relative,
                relative,
                relative,
                local.kind == "directory",
                len(prefix),
                prefix,
                len(prefix),
                prefix,
                MAX_EVENTS + 1,
            ),
        ).fetchall()
        if len(rows) > MAX_EVENTS:
            coverage.truncated = True
            coverage.notes.append(f"Only the latest {MAX_EVENTS} file observations are shown.")
        budget = MAX_TOTAL
        for eid, stamp, action, path, previous, old, new in rows[:MAX_EVENTS]:
            code = {"deleted": "D", "created": "A", "modified": "M", "renamed": "R"}[action]
            available = bool((old or action == "created") and (new or action == "deleted"))
            event = TimelineEvent(
                event_id=eid,
                source="file",
                source_id=eid,
                source_time=None,
                observed_at=datetime.fromtimestamp(stamp, UTC),
                summary=f"File {action}",
                changes=[Change(path=path, previous_path=previous, change=code)],
                operation=action,
                changes_available=available,
            )
            if show_diff and available:
                if budget > 0:
                    event.diff, event.diff_truncated = _diff(db, old, new, min(budget, MAX_DIFF))
                    budget -= max(1024, len(event.diff))
                else:
                    event.diff_truncated = True
                coverage.truncated |= event.diff_truncated
            report.events.append(event)
