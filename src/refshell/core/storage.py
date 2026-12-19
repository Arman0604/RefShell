"""Short SQLite transactions. Never hold a connection across external work."""

import json
import os
import sqlite3
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path

from pydantic import ValidationError

from refshell.core.models import (
    AWSResource,
    Collection,
    CommandResult,
    DockerObject,
    FileLocation,
    Pod,
    Process,
    Record,
    Reference,
    RefError,
    Resource,
    StoredResource,
    alias_name,
)

MIGRATIONS = (
    "001_resources.sql",
    "002_collections.sql",
    "003_metadata.sql",
    "004_executions.sql",
    "005_task_results.sql",
    "006_graph.sql",
    "007_plans.sql",
    "008_timeline.sql",
    "009_tracking.sql",
    "010_runtime.sql",
)


def migrate(db: sqlite3.Connection, scripts: Sequence[str]) -> None:
    """Execute trusted bundled SQL without executescript's implicit commit."""
    db.execute("BEGIN IMMEDIATE")
    try:
        current = db.execute("PRAGMA user_version").fetchone()[0]
        if not 0 <= current <= len(scripts):
            raise RefError("schema_version", "Database requires a different RefShell version.", 7)
        for number, script in enumerate(scripts[current:], current + 1):
            statement = ""
            for line in script.splitlines(keepends=True):
                statement += line
                if sqlite3.complete_statement(statement):
                    db.execute(statement)
                    statement = ""
            if statement.strip():
                raise sqlite3.DatabaseError("Incomplete migration")
            db.execute(f"PRAGMA user_version = {number}")
        db.commit()
    except BaseException:
        db.rollback()
        raise


def _prepare(db: sqlite3.Connection) -> None:
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA busy_timeout = 5000")
    # Two first-time invocations may race when switching journal modes.
    deadline = time.monotonic() + 5
    while True:
        try:
            db.execute("PRAGMA journal_mode = WAL").fetchone()
            break
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY or time.monotonic() >= deadline:
                raise
            time.sleep(0.025)
    if db.execute("PRAGMA user_version").fetchone()[0] != len(MIGRATIONS):
        base = files("refshell").joinpath("migrations")
        migrate(db, [base.joinpath(name).read_text("utf-8") for name in MIGRATIONS])


def _record(db: sqlite3.Connection, resource_id: str) -> Record:
    row = db.execute("SELECT locator FROM resources WHERE resource_id=?", (resource_id,)).fetchone()
    if row is None:
        raise RefError("missing_reference", "Reference was not found.", 3)
    resource = StoredResource.model_validate_json(row[0]).root
    names = db.execute(
        "SELECT display_name FROM aliases WHERE resource_id=? ORDER BY alias_key", (resource_id,)
    )
    tags = db.execute(
        "SELECT display_tag FROM tags WHERE resource_id=? ORDER BY normalized_tag", (resource_id,)
    )
    annotations = {
        key: json.loads(value)
        for key, value in db.execute(
            "SELECT key, value_json FROM annotations WHERE resource_id=? ORDER BY key",
            (resource_id,),
        )
    }
    return Record(
        resource,
        tuple("@" + name for (name,) in names),
        tuple(tag for (tag,) in tags),
        annotations.pop("note", None),
        annotations,
        {
            key: {
                "value": json.loads(value),
                "source": source,
                "observed_at": observed,
                "status": status,
            }
            for key, value, source, observed, status in db.execute(
                "SELECT field,value_json,source,observed_at,status FROM enrichments "
                "WHERE resource_id=? ORDER BY field",
                (resource_id,),
            )
        },
    )


def identity_key(resource: Resource) -> str:
    if isinstance(resource, FileLocation):
        return resource.model_dump_json(exclude={"resource_id": True, "file": {"resource_id"}})
    return (
        str(resource.resource_id)
        if isinstance(resource, Collection | CommandResult)
        else resource.model_dump_json(
            exclude={"resource_id", "name"}
            if isinstance(resource, Process | DockerObject)
            else {"resource_id"}
        )
    )


def _register(db: sqlite3.Connection, resource: Resource, now: str) -> str:
    key = identity_key(resource)
    db.execute(
        "INSERT INTO resources VALUES (?,?,?,?,?) ON CONFLICT(kind,identity_key) DO NOTHING",
        (str(resource.resource_id), resource.kind, key, resource.model_dump_json(), now),
    )
    resource_id: str = db.execute(
        "SELECT resource_id FROM resources WHERE kind=? AND identity_key=?", (resource.kind, key)
    ).fetchone()[0]
    if not db.execute(
        "SELECT 1 FROM aliases WHERE resource_id=? AND alias_key GLOB '[0-9]*'", (resource_id,)
    ).fetchone():
        number = str(db.execute("SELECT next_value FROM counters WHERE name='alias'").fetchone()[0])
        db.execute("UPDATE counters SET next_value=next_value+1 WHERE name='alias'")
        db.execute("INSERT INTO aliases VALUES (?,?,?,?)", (number, number, resource_id, now))
    return resource_id


def _execution(db: sqlite3.Connection, resource: CommandResult, stdout: str, stderr: str) -> None:
    result_code = resource.exit_code
    if result_code is None:
        result_code = 130 if resource.merge and resource.merge.status == "interrupted" else 6
    db.execute(
        "INSERT INTO executions (execution_id,operation,cwd,started_at,ended_at,duration_ms,"
        "result_code,exit_code,truncated,stdout,stderr) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            str(resource.resource_id),
            resource.operation,
            resource.cwd,
            resource.started_at,
            resource.ended_at,
            resource.duration_ms,
            result_code,
            resource.exit_code,
            resource.truncated,
            stdout,
            stderr,
        ),
    )


class Store:
    def __init__(self, home: Path):
        self.path = home / "store" / "refshell.sqlite3"

    @contextmanager
    def connect(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        directory = self.path.parent
        db = None
        try:
            home = directory.parent
            if home.is_symlink() or home.is_junction():
                raise RefError("unsafe_store", "Use a data folder without links.", 7)
            directory.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            directory.mkdir(mode=0o700, exist_ok=True)
            paths = [
                self.path.with_name(self.path.name + suffix)
                for suffix in ("", "-wal", "-shm", "-journal")
            ]
            if (
                directory.is_symlink()
                or directory.is_junction()
                or any(path.is_symlink() or path.is_junction() for path in paths)
            ):
                raise RefError("unsafe_store", "Use a private data directory without links.", 7)
            if sys.platform != "win32" and (
                directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o077
            ):
                raise RefError("unsafe_store", "The store directory must be private (0700).", 7)
            db = sqlite3.connect(self.path, isolation_level=None)
            _prepare(db)
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except (OSError, sqlite3.Error, ValidationError) as exc:
            if getattr(exc, "sqlite_errorcode", None) in (
                sqlite3.SQLITE_BUSY,
                sqlite3.SQLITE_LOCKED,
            ):
                raise RefError("storage_busy", "Database is busy. Try again.", 7) from None
            raise RefError(
                "storage_error", "Check the RefShell data directory and database.", 7
            ) from None
        finally:
            if db is not None:
                db.close()  # Rolls back any unfinished transaction.

    def save(
        self,
        resource: Resource,
        name: str | None,
        replace: bool = False,
        members: Sequence[Resource | Record] | None = None,
        *,
        output: tuple[str, str] | None = None,
        rows: Sequence[DockerObject] = (),
        children: Sequence[tuple[CommandResult, str, str]] = (),
        alias_guard: tuple[str | None] | None = None,
    ) -> Record:
        display = alias_name(name) if name is not None else None
        if replace and not display:
            raise RefError("missing_alias", "Specify a name to replace.")
        now = datetime.now(UTC).isoformat()
        with self.connect(write=True) as db:
            if display and alias_guard is not None:
                binding = db.execute(
                    "SELECT resource_id FROM aliases WHERE alias_key=?", (display.lower(),)
                ).fetchone()
                if (binding[0] if binding else None) != alias_guard[0]:
                    raise RefError("duplicate_alias", "Approved result alias changed.", 5)
            if (
                display
                and not replace
                and db.execute(
                    "SELECT 1 FROM aliases WHERE alias_key=?", (display.lower(),)
                ).fetchone()
            ):
                raise RefError(
                    "duplicate_alias", "Name already in use. Choose another or use --replace."
                )
            row_ids = [_register(db, row, now) for row in rows]
            for child, stdout, stderr in children:
                row_ids.append(_register(db, child, now))
                _execution(db, child, stdout, stderr)
            rid = _register(db, resource, now)
            if output is not None:
                if not isinstance(resource, CommandResult):
                    raise ValueError("Only command results may have output")
                _execution(db, resource, *output)
                db.executemany(
                    "INSERT INTO execution_rows VALUES (?,?,?)",
                    ((rid, index, row_id) for index, row_id in enumerate(row_ids)),
                )
            if members is not None:
                if not isinstance(resource, Collection) or resource.count != len(members):
                    raise ValueError("Invalid membership")
                db.execute("INSERT INTO collections VALUES (?)", (rid,))
                for ordinal, member in enumerate(members):
                    if isinstance(member, Record):
                        if isinstance(member.resource, Collection):
                            raise RefError("nested_collection", "Select individual resources only.")
                        # Snapshots copy existing UUIDs without allocating or reviving aliases.
                        member_id = str(member.resource.resource_id)
                    else:
                        member_id = _register(db, member, now)
                    db.execute(
                        "INSERT INTO collection_members VALUES (?,?,?)", (rid, ordinal, member_id)
                    )
            if display:
                db.execute(
                    "INSERT INTO aliases VALUES (?,?,?,?) ON CONFLICT(alias_key) DO UPDATE SET "
                    "display_name=excluded.display_name, resource_id=excluded.resource_id, "
                    "created_at=excluded.created_at",
                    (display.lower(), display, rid, now),
                )
            return _record(db, rid)

    def register_many(self, resources: Sequence[Resource]) -> list[Record]:
        now = datetime.now(UTC).isoformat()
        with self.connect(write=True) as db:
            return [_record(db, _register(db, item, now)) for item in resources]

    def enrich(self, updates: dict[str, dict[str, dict[str, object]]]) -> None:
        with self.connect(write=True) as db:
            db.executemany(
                "INSERT INTO enrichments VALUES (?,?,?,?,?,?) ON CONFLICT(resource_id,field) "
                "DO UPDATE SET value_json=excluded.value_json, observed_at=excluded.observed_at, "
                "source=excluded.source, status=excluded.status",
                (
                    (
                        rid,
                        key,
                        json.dumps(data["value"]),
                        data["observed_at"],
                        data["source"],
                        data["status"],
                    )
                    for rid, fields in updates.items()
                    for key, data in fields.items()
                ),
            )

    def discovered(self, items: Sequence[DockerObject | Pod | AWSResource]) -> list[Record]:
        """Join live objects to stored aliases without writing a preview to disk."""
        records = []
        with self.connect() as db:
            for item in items:
                row = db.execute(
                    "SELECT resource_id FROM resources WHERE kind=? AND identity_key=?",
                    (item.kind, identity_key(item)),
                ).fetchone()
                if row is None:
                    records.append(Record(item))
                else:
                    existing = _record(db, row[0])
                    records.append(
                        Record(
                            item.model_copy(update={"resource_id": existing.resource.resource_id}),
                            existing.aliases,
                            existing.tags,
                            existing.note,
                            existing.metadata,
                            existing.enrichments,
                        )
                    )
        return records

    def capture_output(self, item: CommandResult) -> tuple[str, str, list[Record]]:
        rid = str(item.resource_id)
        with self.connect() as db:
            row = db.execute(
                "SELECT stdout,stderr FROM executions WHERE execution_id=?", (rid,)
            ).fetchone()
            if row is None:
                raise RefError("storage_error", "Captured output is missing.", 7)
            rows = db.execute(
                "SELECT resource_id FROM execution_rows WHERE execution_id=? ORDER BY ordinal",
                (rid,),
            )
            return row[0], row[1], [_record(db, oid) for (oid,) in rows]

    def alias_target(self, name: str) -> str | None:
        with self.connect() as db:
            row = db.execute(
                "SELECT resource_id FROM aliases WHERE alias_key=?", (alias_name(name).lower(),)
            ).fetchone()
            return str(row[0]) if row else None

    def check_name(self, name: str | None, replace: bool) -> None:
        if name is None:
            if replace:
                raise RefError("missing_alias", "Specify a capture alias to replace.")
            return
        key = alias_name(name).lower()
        with self.connect() as db:
            if (
                not replace
                and db.execute("SELECT 1 FROM aliases WHERE alias_key=?", (key,)).fetchone()
            ):
                raise RefError(
                    "duplicate_alias", "Name already in use. Choose another or use --replace."
                )

    def lookup(self, ref: Reference) -> Record:
        with self.connect() as db:
            row = db.execute(
                "SELECT resource_id FROM aliases WHERE alias_key=?", (ref.alias,)
            ).fetchone()
            if not row:
                raise RefError("missing_reference", "Unknown alias. Use ref list.", 3)
            if ref.index is not None:
                row = db.execute(
                    "SELECT member_id FROM collection_members WHERE collection_id=? AND ordinal=? "
                    "UNION ALL SELECT r.resource_id FROM execution_rows r "
                    "JOIN executions e ON e.execution_id=r.execution_id "
                    "WHERE r.execution_id=? AND r.ordinal=? AND e.operation='merge'",
                    (row[0], ref.index, row[0], ref.index),
                ).fetchone()
                if not row:
                    raise RefError("missing_member", "No collection member at that index.", 3)
            return _record(db, row[0])

    def members(self, collection: Collection) -> list[Record]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT member_id FROM collection_members WHERE collection_id=? ORDER BY ordinal",
                (str(collection.resource_id),),
            )
            return [_record(db, row[0]) for row in rows]

    def records(self, limit: int, offset: int) -> list[Record]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT resource_id FROM resources AS r WHERE EXISTS "
                "(SELECT 1 FROM aliases WHERE resource_id=r.resource_id) "
                "ORDER BY r.rowid LIMIT ? OFFSET ?",
                (limit, offset),
            )
            return [_record(db, row[0]) for row in rows]

    def tagged(self, tag: str) -> list[Record]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT r.resource_id FROM tags t JOIN resources r USING(resource_id) "
                "WHERE t.normalized_tag=? ORDER BY r.rowid LIMIT 1001",
                (tag.lower(),),
            ).fetchall()
            if len(rows) > 1000:
                raise RefError("selection_limit", "Tag has more than 1000 matches.", 6)
            return [_record(db, rid) for (rid,) in rows]

    def select(self, kinds: tuple[str, ...], matches: Callable[[Record], bool]) -> list[Record]:
        """Filter stored locators only. Live validation runs after closing the read transaction."""
        if not kinds:
            return []
        # Only placeholder punctuation is interpolated. All values are bound separately.
        marks = ",".join("?" for _ in kinds)
        with self.connect() as db:
            rows = db.execute(
                f"SELECT r.resource_id FROM resources r WHERE kind IN ({marks}) "  # nosec B608
                "AND EXISTS (SELECT 1 FROM aliases a WHERE a.resource_id=r.resource_id) "
                "ORDER BY r.rowid",
                kinds,
            )
            result: list[Record] = []
            for (rid,) in rows:
                item = _record(db, rid)
                if matches(item):
                    if len(result) == 1000:
                        raise RefError(
                            "selection_limit", "Narrow the selection to 1000 matches.", 6
                        )
                    result.append(item)
            return result

    def change_tags(
        self, records: Sequence[Record], tag: str | Sequence[str], remove: bool
    ) -> list[tuple[str, ...]]:
        tags = [tag] if isinstance(tag, str) else tag
        updated = []
        with self.connect(write=True) as db:
            for record in records:
                rid = str(record.resource.resource_id)
                if remove:
                    db.executemany(
                        "DELETE FROM tags WHERE resource_id=? AND normalized_tag=?",
                        [(rid, label.lower()) for label in tags],
                    )
                else:
                    db.executemany(
                        "INSERT INTO tags VALUES (?,?,?) "
                        "ON CONFLICT(resource_id, normalized_tag) DO NOTHING",
                        [(rid, label.lower(), label) for label in tags],
                    )
                rows = db.execute(
                    "SELECT display_tag FROM tags WHERE resource_id=? ORDER BY normalized_tag",
                    (rid,),
                )
                current = tuple(row[0] for row in rows)
                if len(current) > 64:
                    raise RefError("tag_limit", "A resource can have at most 64 tags.")
                updated.append(current)
        return updated

    def annotate(self, record: Record, key: str, value: str | None) -> None:
        rid = str(record.resource.resource_id)
        with self.connect(write=True) as db:
            if value is None:
                cursor = db.execute(
                    "DELETE FROM annotations WHERE resource_id=? AND key=?", (rid, key)
                )
                if not cursor.rowcount:
                    raise RefError("missing_metadata", "No value stored for this key.", 3)
                return
            db.execute(
                "INSERT INTO annotations VALUES (?,?,?,?) ON CONFLICT(resource_id,key) DO UPDATE "
                "SET value_json=excluded.value_json, updated_at=excluded.updated_at",
                (rid, key, json.dumps(value), datetime.now(UTC).isoformat()),
            )
            count = db.execute(
                "SELECT count(*) FROM annotations WHERE resource_id=? AND key<>'note'", (rid,)
            )
            if count.fetchone()[0] > 32:
                raise RefError("metadata_limit", "A resource can have at most 32 custom fields.")

    def forget(self, ref: Reference) -> None:
        if ref.index is not None or ref.field:
            raise RefError("invalid_alias", "Forget accepts an alias only.")
        with self.connect(write=True) as db:
            if not db.execute("DELETE FROM aliases WHERE alias_key=?", (ref.alias,)).rowcount:
                raise RefError("missing_reference", "Unknown alias. Use ref list.", 3)
