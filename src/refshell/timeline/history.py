"""Collect independently scoped Git evidence without inferring edit times."""

from datetime import datetime
from pathlib import Path
from time import monotonic
from uuid import NAMESPACE_URL, uuid5

from refshell.adapters import git
from refshell.core.models import Commit, RefError, Worktree
from refshell.timeline.events import Change, Timeline, TimelineEvent

MAX_COMMITS = 100
MAX_CHANGES = 1000


def _matches(path: str, target: str, file: bool) -> bool:
    if file:
        return path == target
    return target == "." or path.startswith(target + "/")


def _status(report: Timeline, repo: Worktree, target: str, file: bool) -> str | None:
    coverage = report.coverage
    try:
        rows = git.status(repo, recursive=True)
    except RefError as exc:
        coverage.truncated |= exc.code == "git_limit"
        coverage.notes.append(f"Current changes unavailable. {exc}")
        return None if file else target
    coverage.status_available = True
    historical: str | None = target
    for row in rows:
        if not any(_matches(row[k], target, file) for k in ("path", "source") if k in row):
            continue
        if len(report.current_changes) == MAX_CHANGES:
            coverage.truncated = True
            coverage.notes.append(f"Only the first {MAX_CHANGES} current changes are shown.")
            break
        report.current_changes.append(row)
        if file and row["path"] == target:
            if row["index"] in ("A", "?", "C"):
                historical = None
            elif "R" in (row["index"], row["worktree"]):
                historical = row["source"]
    return historical


def collect(report: Timeline, repo: Worktree, path: Path, file: bool, now: datetime) -> None:
    coverage = report.coverage
    head = git.history_head(repo)
    coverage.head = head or None
    coverage.shallow = git.shallow(repo)
    if coverage.shallow:
        coverage.notes.append(
            "Shallow clone. Earlier commits and some parent comparisons are missing."
        )
    relative = path.relative_to(Path(repo.path)).as_posix()
    target = _status(report, repo, relative, file)
    if not head:
        coverage.notes.append("No commit at HEAD.")
    elif target is None and not coverage.status_available:
        coverage.notes.append("Cannot link this file to a commit without its current status.")
    elif target is None:
        coverage.notes.append("This file is new in the working tree. No committed history linked.")
    else:
        _walk(report, repo, head, target, file, now)
    if git.worktree(Path(repo.path)) != repo or git.history_head(repo) != head:
        raise RefError(
            "stale_reference", "Git worktree or HEAD changed. Run the timeline again.", 3
        )
    coverage.git_available = True


def _walk(
    report: Timeline, repo: Worktree, head: str, target: str, file: bool, now: datetime
) -> None:
    coverage = report.coverage
    start, end = report.window.start, report.window.end
    if file:
        coverage.notes.append(
            "File history follows detected renames. Copies and ambiguous merges may leave gaps."
        )
    try:
        log, fallback = git.history(repo, head, start, None if file else end, MAX_COMMITS + 1)
    except RefError as exc:
        if exc.code != "git_limit":
            raise
        coverage.truncated = True
        coverage.notes.append("Git history exceeded the read limit. Try a shorter period.")
        return
    if fallback:
        coverage.notes.append(
            "Git date filtering unavailable. RefShell filtered a bounded log locally."
        )
    if len(log) > MAX_COMMITS:
        coverage.truncated = True
        coverage.notes.append(f"Only the first {MAX_COMMITS} commits from HEAD were examined.")
    deadline = monotonic() + 30
    remaining = MAX_CHANGES
    # Trace each branch separately in child-before-parent order. An addition ends
    # that lineage so an earlier file with the same name cannot silently join it.
    names: dict[str, set[str]] = {head: {target}}
    log = log[:MAX_COMMITS]
    while log and not start <= log[-1].timestamp <= end:
        log.pop()
    for entry in log:
        if monotonic() >= deadline or not remaining:
            coverage.truncated = True
            coverage.notes.append("Stopped at the time or change limit. Try a shorter period.")
            break
        paths = names.pop(entry.oid, set()) if file else {target}
        in_window = start <= entry.timestamp <= end
        if not paths or (not file and not in_window):
            continue
        available = True
        try:
            changes = git.commit_changes(
                Commit(repo=repo, hash=entry.oid),
                None if coverage.shallow and not entry.parents else entry.parents,
            )
        except RefError as exc:
            if exc.code not in ("git_diff", "git_missing", "git_limit", "selection_limit"):
                raise
            coverage.truncated |= exc.code in ("git_limit", "selection_limit")
            coverage.notes.append(f"Changes unavailable for {entry.oid[:8]}. {exc}")
            changes = []
            available = False
        selected = []
        for item in changes:
            if any(
                _matches(p, t, file) for p in (item.path, item.previous_path) if p for t in paths
            ):
                selected.append(
                    Change(path=item.path, change=item.change, previous_path=item.previous_path)
                )
        if file and available:
            for i, parent in enumerate(entry.parents):
                prior = set(paths)
                if i == 0:
                    for change in selected:
                        if change.change in ("A", "R", "C"):
                            prior.discard(change.path)
                        if change.change == "R" and change.previous_path:
                            prior.add(change.previous_path)
                names.setdefault(parent, set()).update(prior)
        if not in_window or (not selected and target != "."):
            continue
        if len(selected) > remaining:
            coverage.truncated = True
            coverage.notes.append(
                "Commit changes exceeded the timeline limit. Try a shorter period."
            )
            break
        remaining -= len(selected)
        report.events.append(
            TimelineEvent(
                event_id=str(uuid5(NAMESPACE_URL, f"git:{repo.fingerprint}:{entry.oid}")),
                source="git",
                source_id=entry.oid,
                source_time=entry.timestamp,
                observed_at=now,
                parents=entry.parents,
                summary=entry.subject or "(no subject)",
                changes=selected,
                changes_available=available,
            )
        )
