"""Atomic tracker leases, observed states, snapshot retention and scoped removal."""

import hashlib
import json
import sqlite3
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

from refshell.adapters import filesystem as fs
from refshell.adapters import runtime as probe
from refshell.core.models import Local, RefError
from refshell.core.storage import Store, identity_key
from refshell.timeline.inventory import File, Inventory, Options

LEASE_SECONDS = 90
MAX_ROWS = 30000
MAX_SESSIONS = 100


def iso(value: float) -> str:
    return datetime.fromtimestamp(value, UTC).isoformat(timespec="seconds")


def scope(root: Local) -> str:
    return hashlib.sha256(identity_key(root).encode()).hexdigest()


def _gc(db: sqlite3.Connection) -> None:
    db.execute(
        "DELETE FROM tracking_blobs WHERE NOT EXISTS "
        "(SELECT 1 FROM tracking_events WHERE before_hash=digest) AND NOT EXISTS "
        "(SELECT 1 FROM tracking_events WHERE after_hash=digest)"
    )


def maintain(db: sqlite3.Connection, now: float) -> None:
    db.execute(
        "UPDATE tracking_sessions SET state='interrupted', gaps=gaps+1 "
        "WHERE state IN ('starting','active') AND heartbeat<?",
        (now - LEASE_SECONDS,),
    )
    if db.execute("DELETE FROM tracking_sessions WHERE expires<=?", (now,)).rowcount:
        _gc(db)


def changes(
    old: dict[str, File], new: dict[str, File], incomplete: bool
) -> Iterator[tuple[str, str, str | None, File | None, File | None]]:
    removed = {old[p].identity: p for p in old.keys() - new.keys()}
    for name, item in sorted(new.items()):
        prior = old.get(name)
        if prior is None:
            source = removed.get(item.identity) if item.identity[1] else None
            # Require another matching signal where creation time is unavailable.
            if source and (
                item.identity[2] is not None
                or (item.digest and item.digest == old[source].digest)
                or (
                    item.digest is None
                    and item.size == old[source].size
                    and item.mtime == old[source].mtime
                )
            ):
                removed.pop(item.identity)
                yield "renamed", name, source, old[source], item
            else:
                yield "created", name, None, None, item
        elif prior != item and not (prior.digest and prior.digest == item.digest):
            yield "modified", name, None, prior, item
    if not incomplete:
        for name in sorted(removed.values()):
            yield "deleted", name, None, old[name], None


class Session:
    def __init__(
        self, store: Store, root: Local, options: Options, clock: Callable[[], float] = time.time
    ):
        self.store = store
        self.root = root
        self.options = options
        self.clock = clock
        self.id = str(uuid4())
        self.inventory = Inventory(root, store.path.parent.parent, options)
        self.files: dict[str, File] = {}
        self.expires = 0.0
        self.ready = False
        self.last_full_scan = 0.0
        self.sample: probe.Sample | None = None

    def start(self) -> None:
        fs.properties(self.root)
        now = self.clock()
        self.expires = now + self.options.days * 86400
        key = scope(self.root)
        with self.store.connect(write=True) as db:
            maintain(db, now)
            if db.execute(
                "SELECT 1 FROM tracking_sessions WHERE scope=? AND state IN ('active','starting')",
                (key,),
            ).fetchone():
                raise RefError("already_tracking", "A tracker already holds this project.", 5)
            if (
                db.execute(
                    "SELECT count(*) FROM tracking_sessions WHERE scope=?", (key,)
                ).fetchone()[0]
                >= MAX_SESSIONS
            ):
                raise RefError(
                    "tracking_limit", "Session limit reached. Review ref privacy inspect.", 6
                )
            db.execute(
                "INSERT INTO tracking_sessions"
                "(id,scope,root,started,heartbeat,expires,state,content,runtime) "
                "VALUES(?,?,?,?,?,?,'starting',?,?)",
                (
                    self.id,
                    key,
                    self.root.path,
                    now,
                    now,
                    self.expires,
                    self.options.content,
                    self.options.runtime,
                ),
            )
        try:
            self.sync()
        except BaseException:
            self.close(interrupted=True)
            raise

    def sync(self, *, overflow: bool = False) -> None:
        refresh = overflow or self.clock() - self.last_full_scan >= 60
        files, blobs = self.inventory.scan(self.files, refresh)
        sample = probe.sample(self.inventory.root) if self.options.runtime else None
        fs.properties(self.root)
        now = self.clock()
        partial = self.inventory.incomplete
        skipped = self.inventory.skipped
        rows = list(changes(self.files, files, partial))
        with self.store.connect(write=True) as db:
            maintain(db, now)
            if not db.execute(
                "SELECT 1 FROM tracking_sessions WHERE id=? AND state IN ('starting','active')",
                (self.id,),
            ).fetchone():
                raise RefError(
                    "tracking_expired", "Tracking lease expired. Start a new baseline.", 6
                )
            count = db.execute(
                "SELECT count(*) FROM tracking_events e JOIN tracking_sessions s "
                "ON s.id=e.session WHERE s.scope=?",
                (scope(self.root),),
            ).fetchone()[0]
            if count + len(rows) > MAX_ROWS:
                raise RefError(
                    "tracking_limit",
                    "Tracking record limit reached. Review ref privacy inspect.",
                    6,
                )
            used = db.execute(
                "SELECT coalesce(sum(length(data)),0) FROM tracking_blobs"
            ).fetchone()[0]
            for action, path, previous, before, after in rows:
                old = before.digest if before else None
                if (
                    old
                    and not db.execute(
                        "SELECT 1 FROM tracking_blobs WHERE digest=?", (old,)
                    ).fetchone()
                ):
                    old = None
                new = after.digest if after else None
                reason = after.reason if after else None
                if (
                    new
                    and not db.execute(
                        "SELECT 1 FROM tracking_blobs WHERE digest=?", (new,)
                    ).fetchone()
                ):
                    data = blobs[new]
                    if used + len(data) > self.options.max_mib * 1024 * 1024:
                        new, reason = None, "quota"
                        files[path] = replace(files[path], digest=None, reason=reason)
                        skipped["quota"] += 1
                    else:
                        db.execute("INSERT INTO tracking_blobs VALUES (?,?)", (new, data))
                        used += len(data)
                db.execute(
                    "INSERT INTO tracking_events VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        str(uuid4()),
                        self.id,
                        now,
                        action if self.ready else "baseline",
                        path,
                        previous,
                        old,
                        new,
                        after.size if after else 0,
                        reason,
                    ),
                )
            if sample is not None:
                from refshell.timeline.runtime import persist

                persist(db, self.id, now, self.sample, sample, overflow)
            db.execute(
                "UPDATE tracking_sessions SET state='active',ready=coalesce(ready,?), "
                "heartbeat=?, files=?,skipped=?,gaps=gaps+? WHERE id=?",
                (now, now, len(files), json.dumps(skipped), int(partial or overflow), self.id),
            )
        self.ready = True
        self.sample = sample
        if refresh:
            self.last_full_scan = now
        if partial:
            # Retain missing rows across transient read failures, within the file cap.
            for _, _, previous, _, _ in rows:
                if previous:
                    self.files.pop(previous, None)
            for name, item in self.files.items():
                if len(files) >= self.options.max_files:
                    break
                files.setdefault(name, item)
        self.files = files

    def close(self, *, interrupted: bool = False) -> None:
        with self.store.connect(write=True) as db:
            db.execute(
                "UPDATE tracking_sessions SET state=?,gaps=gaps+? WHERE id=? "
                "AND state IN ('starting','active')",
                ("interrupted" if interrupted else "stopped", int(interrupted), self.id),
            )


def inspect(
    store: Store,
    root: Local,
    *,
    purge: bool = False,
    confirm: str | None = None,
    clock: Callable[[], float] = time.time,
) -> dict[str, object]:
    fs.properties(root)
    key = scope(root)
    with store.connect(write=True) as db:
        maintain(db, clock())
        sessions = db.execute(
            "SELECT id,state,ready,heartbeat,expires,content,files,skipped,gaps,"
            "runtime,runtime_gaps "
            "FROM tracking_sessions WHERE scope=? ORDER BY started DESC",
            (key,),
        ).fetchall()
        rows = db.execute(
            "SELECT count(*),coalesce(sum(action!='baseline'),0) "
            "FROM tracking_events JOIN tracking_sessions s ON session=s.id "
            "WHERE s.scope=?",
            (key,),
        ).fetchone()
        size = db.execute(
            "SELECT coalesce(sum(length(data)),0) FROM tracking_blobs "
            "WHERE digest IN (SELECT e.after_hash FROM tracking_events e "
            "JOIN tracking_sessions s ON e.session=s.id WHERE s.scope=?)",
            (key,),
        ).fetchone()[0]
        runtime_count = db.execute(
            "SELECT count(*) FROM runtime_samples r JOIN tracking_sessions s "
            "ON r.session=s.id WHERE s.scope=?",
            (key,),
        ).fetchone()[0]
        result: dict[str, object] = {
            "runtime_observations": runtime_count,
            "project": root.path,
            "state": "never",
            "sessions": len(sessions),
            "events": rows[1],
            "snapshot_bytes": size,
        }
        if sessions:
            _, state, ready, beat, expires, content, files, skipped, gaps, runtime, runtime_gaps = (
                sessions[0]
            )
            result.update(
                runtime=bool(runtime),
                runtime_gaps=runtime_gaps,
                state=state,
                mode="content" if content else "metadata only",
                baseline=iso(ready) if ready else None,
                last_check=iso(beat),
                expires=iso(expires),
                files=files,
                skipped=json.loads(skipped),
                gaps=gaps,
            )
        if purge:
            if any(s[1] in ("active", "starting") for s in sessions):
                raise RefError("already_tracking", "Stop this tracker before clearing history.", 5)
            token = hashlib.sha256(json.dumps([key, sessions, rows]).encode()).hexdigest()[:20]
            if confirm is None:
                result.update(
                    preview=True,
                    confirmation=token,
                    action="Remove this project's tracker history only. Repeat with --confirm "
                    + token,
                )
            elif not sessions or token != confirm:
                raise RefError("purge_mismatch", "Preview this project's current history again.", 5)
            else:
                db.execute("DELETE FROM tracking_sessions WHERE scope=?", (key,))
                _gc(db)
                return {
                    "project": root.path,
                    "removed_sessions": len(sessions),
                    "removed_events": rows[1],
                }
        return result
