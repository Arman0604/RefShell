"""Combine bounded live Git evidence with the local execution journal."""

import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from refshell.adapters import docker, git
from refshell.adapters import filesystem as fs
from refshell.core.models import (
    Collection,
    CommandResult,
    DockerObject,
    FileLocation,
    HistoricalEvent,
    Local,
    Reference,
    RefError,
    Repository,
    Worktree,
)
from refshell.core.references import describe
from refshell.core.storage import Store
from refshell.timeline import history, observations, runtime
from refshell.timeline.events import Coverage, Timeline, TimelineEvent, now_utc, timestamp, window

MAX_EXECUTIONS = 200


def _target(store: Store, token: str) -> tuple[Local, Worktree | None]:
    if not token.startswith("@"):
        return fs.local(Path(token)), None
    ref = Reference.parse(token)
    if ref.field:
        raise RefError("timeline_target", "Use a file, directory or repository reference.")
    item = store.lookup(ref).resource
    if isinstance(item, Repository):
        return fs.local(Path(item.repo.path)), item.repo
    if isinstance(item, FileLocation):
        item = item.file
    if not isinstance(item, Local):
        raise RefError("timeline_target", "Use a file, directory or repository reference.")
    fs.properties(item)
    return item, None


def _executions(store: Store, report: Timeline) -> None:
    coverage = report.coverage
    coverage.executions = True
    coverage.notes.append(
        "Only saved RefShell runs in this folder and its subfolders are included."
    )
    root = coverage.target
    prefix = os.path.join(root, "")
    # The execution journal always writes UTC ISO timestamps.
    start, end = report.window.start, report.window.end
    with store.connect() as db:
        db.create_collation(
            "local_path",
            lambda a, b: (
                (os.path.normcase(a) > os.path.normcase(b))
                - (os.path.normcase(a) < os.path.normcase(b))
            ),
        )
        rows = db.execute(
            "SELECT execution_id,created_at,locator FROM timeline_executions "
            "WHERE started_at>=? AND started_at<=? AND "
            "(cwd=? COLLATE local_path OR substr(cwd,1,?)=? COLLATE local_path) "
            "ORDER BY started_at DESC,execution_id LIMIT ?",
            (
                start.isoformat(),
                end.isoformat(),
                root,
                len(prefix),
                prefix,
                MAX_EXECUTIONS + 1,
            ),
        )
        for rid, created, raw in rows:
            result = CommandResult.model_validate_json(raw)
            stamp = timestamp(result.started_at)
            if not start <= stamp <= end:
                continue
            status = (
                "timeout" if result.timed_out else "failed" if result.exit_code else "succeeded"
            )
            if result.merge:
                status = result.merge.status
            label = {
                "merge": "Merge",
                "merge_task": "Merge task",
                "capture": "Capture",
                "docker_ps": "Docker list",
            }[result.operation]
            activity = result.activity
            if result.merge and result.operation == "merge_task":
                if result.merge.label == "docker.restart":
                    activity = "restart"
                elif result.merge.label in ("npm.test", "pytest", "python.pytest"):
                    activity = "test"
            if activity:
                label += f" ({activity})"
            report.events.append(
                TimelineEvent(
                    activity=activity,
                    event_id=str(uuid5(NAMESPACE_URL, f"execution:{rid}")),
                    source="execution",
                    source_id=rid,
                    source_time=stamp,
                    observed_at=timestamp(created),
                    operation=result.operation,
                    summary=f"{label} {status}",
                    status=status,
                    exit_code=result.exit_code,
                    duration_ms=result.duration_ms,
                )
            )
        if len(report.events) > MAX_EXECUTIONS:
            coverage.truncated = True
            coverage.notes.append(
                f"Only the latest {MAX_EXECUTIONS} execution records are included."
            )
            del report.events[MAX_EXECUTIONS:]


def _index(store: Store, events: list[TimelineEvent], scope: str) -> None:
    if not events:
        return
    with store.connect(write=True) as db:
        for event in events:
            db.execute(
                "INSERT INTO timeline_events"
                "(event_id,source,scope,source_id,source_time,observed_at) "
                "VALUES (?,?,?,?,?,?) ON CONFLICT(event_id) DO NOTHING",
                (
                    event.event_id,
                    event.source,
                    scope if event.source == "git" else "local",
                    event.source_id,
                    event.source_time.isoformat() if event.source_time else None,
                    event.observed_at.isoformat(),
                ),
            )
            first = db.execute(
                "SELECT observed_at FROM timeline_events WHERE event_id=?", (event.event_id,)
            ).fetchone()
            event.observed_at = timestamp(first[0])


def _docker(store: Store, report: Timeline, token: str, now: datetime) -> None:
    ref = Reference.parse(token)
    item = store.lookup(ref).resource
    if ref.field or not isinstance(item, DockerObject) or item.kind != "container":
        raise RefError("expected_container", "Select a pinned container.")
    cov = report.coverage
    start = report.window.start
    end = min(report.window.end, now)
    if start >= end:
        raise RefError("invalid_window", "Docker events require a past time window.")
    rows, reconnected = docker.events(item, start, end)
    cov.docker = "limited replay after reconnect" if reconnected else "limited replay"
    cov.notes.append(
        f"Docker {item.id[:12]} in {item.context} was selected explicitly. "
        "Engine history may be incomplete and can overlap command records."
    )
    if len(rows) > 200:
        cov.truncated = True
        cov.notes.append("Only the latest 200 Docker events are included.")
    for nanos, action in rows[-200:]:
        eid = str(uuid5(NAMESPACE_URL, f"docker:{item.scope}:{item.id}:{nanos}:{action}"))
        report.events.append(
            TimelineEvent(
                event_id=eid,
                source="docker",
                source_id=item.id,
                observed_at=now,
                source_time=datetime.fromtimestamp(nanos / 1e9, UTC),
                summary=f"Container {item.id[:12]} reported {action}",
                operation=action,
            )
        )


def query(
    store: Store,
    target: str,
    *,
    last: str | None = None,
    since: str | None = None,
    until: str | None = None,
    include_all: bool = False,
    diff: bool = False,
    container: str | None = None,
    save: str | None = None,
    replace: bool = False,
    clock: Callable[[], datetime] = now_utc,
    analyzer: Callable[[Timeline], dict[str, object]] | None = None,
) -> Timeline:
    now = clock()
    period = window(last, since, until, lambda: now)
    store.check_name(save, replace)
    local, pinned = _target(store, target)
    path = Path(local.path)
    file = local.kind != "directory"
    if container and (file or not include_all):
        raise RefError("invalid_scope", "Use --all --container with a project directory.")
    coverage = Coverage(target=local.path)
    report = Timeline(window=period, coverage=coverage)
    if include_all:
        if file:
            coverage.notes.append("Saved runs cannot be attributed to a single file.")
        else:
            _executions(store, report)
    try:
        repo = git.worktree(path.parent if file else path)
    except RefError as exc:
        if pinned or exc.code not in ("outside_repository", "missing_tool"):
            raise
        coverage.notes.append(f"Git history and status unavailable. {exc}")
        scope = ""
    else:
        if pinned and pinned != repo:
            raise RefError("stale_reference", "Git worktree identity changed.", 3)
        history.collect(report, repo, path, file, now)
        scope = repo.fingerprint
    fs.properties(local)
    _index(store, report.events, scope)
    observations.append(store, report, local, now, diff)
    if include_all and not file:
        runtime.commands(store, report)
        runtime.observations(store, report, local)
        if container:
            _docker(store, report, container, now)
    report.events.sort(key=TimelineEvent.sort_key)
    if analyzer is not None:
        report.analysis = analyzer(report)
    if save is not None:
        members = [
            HistoricalEvent(
                event_id=e.event_id,
                source=e.source,
                source_id=e.source_id,
                occurred_at=e.sort_key()[0].isoformat(),
                summary=e.summary
                if e.source not in ("process", "port")
                else f"{e.source.title()} observation",
            )
            for e in report.events
        ]
        report.collection = describe(
            store.save(Collection(count=len(members)), save, replace, members)
        )
    return report
