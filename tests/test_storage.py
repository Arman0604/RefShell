import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from importlib.resources import files
from threading import Barrier

import pytest

from refshell.core.models import Collection, Link, Reference, RefError
from refshell.core.storage import MIGRATIONS, Store, migrate


def test_new_database_and_private_directory(isolated_home):
    store = Store(isolated_home)
    with store.connect() as db:
        assert db.execute("PRAGMA foreign_keys").fetchone() == (1,)
        assert db.execute("PRAGMA user_version").fetchone() == (10,)
        assert db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert db.execute("PRAGMA busy_timeout").fetchone() == (5000,)
    if os.name != "nt":
        assert store.path.parent.stat().st_mode & 0o077 == 0


def test_phase_one_upgrade_keeps_ids_and_numbers(isolated_home):
    store = Store(isolated_home)
    store.path.parent.mkdir(parents=True, mode=0o700)
    resource = Link(url="https://example.org")
    rid = str(resource.resource_id)
    old = sqlite3.connect(store.path)
    base = files("refshell").joinpath("migrations")
    migrate(old, [base.joinpath(name).read_text("utf-8") for name in MIGRATIONS[:2]])
    old.execute(
        "INSERT INTO resources VALUES (?,?,?,?,?)",
        (
            rid,
            "url",
            resource.model_dump_json(exclude={"resource_id"}),
            resource.model_dump_json(),
            "2026-01-01T00:00:00Z",
        ),
    )
    old.execute("INSERT INTO aliases VALUES ('1','1',?,?)", (rid, "2026-01-01T00:00:00Z"))
    old.execute("UPDATE counters SET next_value=2")
    old.commit()
    old.close()
    record = store.lookup(Reference.parse("@1"))
    assert record.resource == resource
    assert record.tags == ()
    assert store.save(Link(url="https://example.net"), None).aliases == ("@2",)
    with store.connect() as conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        tables = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert {"annotations", "tags", "enrichments"} <= tables


def test_merge_migration_keeps_capture_results():
    db = sqlite3.connect(":memory:")
    base = files("refshell").joinpath("migrations")
    scripts = [base.joinpath(name).read_text("utf-8") for name in MIGRATIONS]
    migrate(db, scripts[:4])
    db.execute("INSERT INTO resources VALUES ('sample','command_result','sample','{}','now')")
    db.execute("INSERT INTO executions VALUES ('sample','capture','.', 'a','b',10,9,0,'out','err')")
    db.commit()
    migrate(db, scripts)
    assert db.execute("SELECT exit_code,result_code,stdout,stderr FROM executions").fetchone() == (
        9,
        9,
        "out",
        "err",
    )
    assert not db.execute("PRAGMA foreign_key_check").fetchall()
    db.close()


def test_interrupted_upgrade_preserves_previous_schema():
    db = sqlite3.connect(":memory:")
    first = "CREATE TABLE old(id INTEGER);"
    migrate(db, [first])
    db.execute("INSERT INTO old VALUES (42)")
    db.commit()
    with pytest.raises(sqlite3.DatabaseError):
        migrate(db, [first, "CREATE TABLE next(id INTEGER);\nINSERT INTO missing VALUES (5);"])
    assert db.execute("PRAGMA user_version").fetchone() == (1,)
    assert db.execute("SELECT * FROM old").fetchall() == [(42,)]
    migrate(db, [first, "CREATE TABLE next(id INTEGER);"])
    assert db.execute("PRAGMA user_version").fetchone() == (2,)
    with pytest.raises(RefError, match="version"):
        migrate(db, [first])
    db.close()


def test_concurrent_cold_start(isolated_home):
    start = Barrier(8, timeout=15)

    def write(i):
        store = Store(isolated_home)
        start.wait()
        return store.save(Link(url=f"https://example.org/{i}"), f"demo{i}")

    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(pool.map(write, range(8)))
    assert {r.aliases[0] for r in rows} == {f"@{n}" for n in range(1, 9)}
    assert len(Store(isolated_home).records(20, 0)) == 8


def test_incomplete_sql_and_newer_versions(isolated_home):
    store = Store(isolated_home)
    with store.connect(write=True) as db:
        db.execute("PRAGMA user_version=999")
    with pytest.raises(RefError, match="version"):
        store.records(1, 0)
    db = sqlite3.connect(":memory:")
    with pytest.raises(sqlite3.DatabaseError, match="Incomplete"):
        migrate(db, ["CREATE TABLE partial("])
    assert db.execute("PRAGMA user_version").fetchone() == (0,)
    db.close()


def test_race_for_same_alias(isolated_home):
    start = Barrier(2, timeout=15)
    store = Store(isolated_home)

    def write(i):
        start.wait()
        try:
            store.save(Link(url=f"https://example.org/{i}"), ("Alias", "ALIAS")[i])
            return "ok"
        except RefError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(write, range(2))) == ["duplicate_alias", "ok"]
    assert store.save(Link(url="https://example.org/other"), None).aliases == ("@2",)


def test_transaction_aborted_during_membership(isolated_home):
    store = Store(isolated_home)
    with pytest.raises(ValueError, match="membership"):
        store.save(Collection(count=2), "files", members=[])
    assert not store.records(10, 0)
    first = store.save(Link(url="https://example.org"), "Docs")
    assert first == store.lookup(Reference.parse("@DOCS"))
    assert first.aliases == ("@1", "@Docs")


def test_storage_errors_are_safe(isolated_home):
    isolated_home.write_bytes(b"sentinel")
    with pytest.raises(RefError, match="data directory") as error:
        Store(isolated_home).records(10, 0)
    assert error.value.status == 7
