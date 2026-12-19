"""Scoped, local evidence from mediated commands and optional tracking sessions."""

import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from refshell.adapters import runtime as probe
from refshell.core.models import Local
from refshell.core.storage import Store
from refshell.timeline.events import Timeline, TimelineEvent
from refshell.timeline.journal import iso, scope

type Activity = Literal["start", "restart", "test"]
LIMIT = 200


def classify(argv: list[str]) -> Activity | None:
    if not argv:
        return None
    exe = Path(argv[0]).name.lower().removesuffix(".exe").removesuffix(".cmd")
    args = argv[1:]
    if exe in ("pytest", "py.test") or (
        exe.startswith("python") and args[:2] in (["-m", "pytest"], ["-m", "unittest"])
    ):
        return "test"
    if exe in ("npm", "pnpm", "yarn", "docker", "docker-compose", "go", "cargo"):
        if (
            args
            and args[0] in ("compose", "run", "run-script")
            and exe in ("npm", "pnpm", "yarn", "docker")
        ):
            if exe == "docker" and args[0] == "run":
                return "start"
            args = args[1:]
        if args and args[0] == "test":
            return "test"
        if args and args[0] == "restart":
            return "restart"
        if args and args[0] in ("start", "dev", "up", "serve"):
            return "start"
    if exe in ("node", "uvicorn", "gunicorn") and args and not args[0].startswith("-"):
        return "start"
    return None


def record(
    store: Store, cwd: str, started: float, activity: Activity, status: str, code: int | None
) -> None:
    with store.connect(write=True) as db:
        db.execute(
            "INSERT INTO runtime_commands VALUES(?,?,?,?,?,?,?)",
            (str(uuid4()), cwd, started, time.time(), activity, status, code),
        )
        db.execute(
            "DELETE FROM runtime_commands WHERE id IN "
            "(SELECT id FROM runtime_commands ORDER BY started DESC LIMIT -1 OFFSET 10000)"
        )


def commands(store: Store, report: Timeline) -> None:
    start, end = report.window.start.timestamp(), report.window.end.timestamp()
    base = Path(report.coverage.target)
    with store.connect() as db:
        db.create_function("inside_project", 1, lambda cwd: Path(cwd).is_relative_to(base))
        rows = db.execute(
            "SELECT id,started,ended,activity,status,exit_code FROM runtime_commands "
            "WHERE started BETWEEN ? AND ? AND inside_project(cwd) "
            "ORDER BY started DESC,id LIMIT ?",
            (start, end, LIMIT + 1),
        ).fetchall()
    if len(rows) > LIMIT:
        report.coverage.truncated = True
        report.coverage.notes.append(
            "Only the last 200 direct start, restart and test results are shown."
        )
    for rid, stamp, ended, kind, state, code in rows[:LIMIT]:
        report.events.append(
            TimelineEvent(
                event_id=rid,
                source="execution",
                source_id=rid,
                source_time=datetime.fromtimestamp(stamp, UTC),
                observed_at=datetime.fromtimestamp(ended, UTC),
                operation="direct",
                activity=kind,
                summary=f"{kind.title()} command {state}",
                status=state,
                exit_code=code,
                duration_ms=max(0, int((ended - stamp) * 1000)),
            )
        )


def persist(
    db: sqlite3.Connection,
    sid: str,
    now: float,
    prior: probe.Sample | None,
    current: probe.Sample,
    overflow: bool,
) -> None:
    rows: list[tuple[str, str, int | None]] = []
    old = prior.processes if prior else {}
    for key in sorted(old.keys() | current.processes.keys()):
        pid, birth = key
        ident = f"{pid}@{birth}"
        ports = current.processes.get(key)
        if key not in current.processes:
            if (
                not current.partial
                or (current.enumerated is not None and pid not in current.enumerated)
                or any(other_pid == pid for other_pid, _ in current.processes)
            ):
                rows.append(("process_absent", ident, None))
            continue
        if key not in old:
            rows.append(("process_seen", ident, None))
        if ports is None:
            continue
        previous = old.get(key)
        for port in sorted(ports - (previous or set())):
            rows.append(("listener_seen", ident, port))
        if previous is not None:
            for port in sorted(previous - ports):
                rows.append(("listener_absent", ident, port))
    remaining = (
        10000
        - db.execute("SELECT count(*) FROM runtime_samples WHERE session=?", (sid,)).fetchone()[0]
    )
    if current.partial or overflow or len(rows) > remaining:
        db.execute("UPDATE tracking_sessions SET runtime_gaps=runtime_gaps+1 WHERE id=?", (sid,))
    db.executemany(
        "INSERT INTO runtime_samples VALUES(?,?,?,?,?,?)",
        ((str(uuid4()), sid, now, *r) for r in rows[:remaining]),
    )


def observations(store: Store, report: Timeline, root: Local) -> None:
    start, end = report.window.start.timestamp(), report.window.end.timestamp()
    key = scope(root)
    with store.connect() as db:
        sessions = db.execute(
            "SELECT state,ready,heartbeat,runtime_gaps FROM tracking_sessions "
            "WHERE scope=? AND runtime=1 AND ready<=? AND heartbeat>=? ORDER BY ready",
            (key, end, start),
        ).fetchall()
        for state, ready, beat, gaps in sessions:
            report.coverage.runtime.append(
                {
                    "state": state,
                    "from": iso(max(ready, start)),
                    "through": iso(min(beat, end)),
                    "gaps": gaps,
                }
            )
        if not sessions:
            report.coverage.notes.append("No process or port samples for this project and period.")
            return
        rows = db.execute(
            "SELECT r.id,observed,action,process,port FROM runtime_samples r "
            "JOIN tracking_sessions s ON r.session=s.id WHERE s.scope=? "
            "AND observed BETWEEN ? AND ? ORDER BY observed DESC,r.id LIMIT ?",
            (key, start, end, LIMIT + 1),
        ).fetchall()
    report.coverage.runtime_available = True
    report.coverage.notes.append(
        "Process and TCP samples show visibility at checks only. "
        "An absent process may have moved or become inaccessible."
    )
    if len(rows) > LIMIT:
        report.coverage.truncated = True
        report.coverage.notes.append("Only the latest 200 process and port observations are shown.")
    for rid, stamp, action, identity, port in rows[:LIMIT]:
        pid = identity.split("@")[0]
        label = f"TCP port {port} for PID {pid}" if port else f"PID {pid}"
        state = "observed" if action.endswith("_seen") else "no longer observed"
        report.events.append(
            TimelineEvent(
                event_id=rid,
                source="port" if port else "process",
                source_id=rid,
                source_time=None,
                observed_at=datetime.fromtimestamp(stamp, UTC),
                summary=f"{label} {state}",
                operation=action,
            )
        )
