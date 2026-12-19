import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest

from refshell.adapters import filesystem as fs
from refshell.core.models import RefError
from refshell.core.storage import Store
from refshell.timeline import journal, watcher
from refshell.timeline.inventory import Options
from refshell.timeline.journal import Session
from refshell.timeline.service import query


@pytest.fixture
def project(tmp_path, isolated_home):
    path = tmp_path / "test project"
    path.mkdir()
    return path, Store(isolated_home), fs.local(path)


def blobs(store):
    with store.connect() as db:
        return [row[0] for row in db.execute("SELECT data FROM tracking_blobs")]


def test_consent_and_metadata(project, ref, monkeypatch):
    path, store, root = project
    ref("pin", path, "--as", "project")
    assert ref("track", "@project", status=5) == "tracking_consent"
    assert ref("track", "@project", "--content", "--metadata-only", status=2) == "tracking_mode"
    assert ref("track-status", "@project")["state"] == "never"

    def simulate(session, ready):
        session.start()
        ready()
        (path / "example.md").write_text("No text retained")
        session.sync()
        session.close()

    monkeypatch.setattr(watcher, "watch", simulate)
    result = ref("track", "@project", "--metadata-only")
    assert result["events"] == 1 and result["snapshot_bytes"] == 0
    assert ref("privacy", "inspect", path)["state"] == "stopped" and blobs(store) == []
    data = ref("timeline", path, "--diff", "--save", "@events")
    assert data["events"][0]["diff"] is None
    assert data["events"][0]["source_time"] is None
    assert ref("inspect", "@events[0]")["source"] == "file"


def test_atomic_editor_replace_deleted_diff_and_scope(project, ref):
    path, store, root = project
    doc = path / "notes.md"
    doc.write_text("before\n")
    session = Session(store, root, Options(content=True))
    session.start()
    assert ref("timeline", path)["events"] == []
    temp = path / "draft.tmp"
    temp.write_text("after\n")
    temp.replace(doc)
    session.sync()
    os.utime(doc, (100000, 100000))
    session.sync()
    assert ref("timeline", doc)["count"] == 1
    folder = path / "src"
    folder.mkdir()
    new = folder / "renamed.md"
    doc.rename(new)
    session.sync()
    new.unlink()
    session.sync()
    session.close()
    report = ref("timeline", path, "--diff")
    events = report["events"]
    assert [e["operation"] for e in events] == ["modified", "renamed", "deleted"]
    assert "-before" in events[0]["diff"] and "+after" in events[0]["diff"]
    assert events[1]["changes"][0]["previous_path"] == "notes.md"
    assert "-after" in events[-1]["diff"]
    assert ref("timeline", folder)["count"] == 2
    assert all(e["diff"] is None for e in ref("timeline", path)["events"])
    assert report["coverage"]["tracking"][0]["state"] == "stopped"


def test_exclusions_and_no_secret_bytes(project, tmp_path):
    path, store, root = project
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "read.txt").write_text("SENTINEL")
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(outside), str(path / "link"))
    else:
        (path / "link").symlink_to(outside, target_is_directory=True)
    for name in (".git", ".venv", "node_modules", "build", "dist"):
        (path / name).mkdir()
        (path / name / "x.py").write_text("SENTINEL")
    for name in (".env.local", "credentials.json", "id_rsa", "key.pem", "skip.md", "app.pdf"):
        (path / name).write_text("SENTINEL")
    (path / "config.yaml").write_text("password: SENTINEL")
    (path / "invalid.txt").write_bytes(b"\xffSENTINEL")
    (path / "large.txt").write_bytes(b"SENTINEL" * 300)
    (path / "valid.txt").write_text("public")
    (path / "same.txt").write_text("public")
    session = Session(store, root, Options(content=True, max_kib=1, ignore=("skip.*",)))
    session.start()
    session.close()
    assert blobs(store) == [b"public"]
    stats = journal.inspect(store, root)
    assert stats["files"] == 6
    assert stats["skipped"]["sensitive"] == 1 and stats["skipped"]["link"] == 1
    assert stats["skipped"]["too_large"] == 1 and stats["skipped"]["non_text"] == 1
    assert "SENTINEL" not in json.dumps(stats)


def test_retention_lease_crash_and_overflow(project):
    path, store, root = project
    stamp = [1700000000.0]

    def clock():
        return stamp[0]

    file = path / "demo.txt"
    file.write_text("start")
    first = Session(store, root, Options(True, days=1), clock)
    first.start()
    second = Session(store, root, Options(True, days=1), clock)
    with pytest.raises(RefError, match="already"):
        second.start()
    with pytest.raises(RefError, match="Stop"):
        journal.inspect(store, root, purge=True, clock=clock)
    stamp[0] += journal.LEASE_SECONDS + 1
    assert journal.inspect(store, root, clock=clock)["state"] == "interrupted"
    file.write_text("unseen")
    second.start()
    with pytest.raises(RefError, match="expired"):
        first.sync()
    signals = watcher.Wakeups()
    for i in range(300):
        signals.dispatch(i)
    stamp[0] += 1
    file.write_text("observed")
    second.sync(overflow=signals.drain())
    second.close()
    data = query(store, str(path), diff=True, clock=lambda: datetime.fromtimestamp(clock(), UTC))
    assert len(data.events) == 1 and "-unseen" in data.events[0].diff
    assert [s["gaps"] for s in data.coverage.tracking] == [1, 1]
    assert journal.inspect(store, root, clock=clock)["sessions"] == 2
    stamp[0] += 86401
    assert journal.inspect(store, root, clock=clock)["state"] == "never"
    assert not blobs(store)


def test_preview_and_scoped_purge(project, tmp_path, ref):
    path, store, root = project
    other = tmp_path / "other"
    other.mkdir()
    for folder in (path, other):
        (folder / "a.txt").write_text("shared")
        session = Session(store, fs.local(folder), Options(True))
        session.start()
        session.close()
    preview = ref("privacy", "purge", path)
    assert preview["preview"] and preview["snapshot_bytes"] == 6
    key = preview["confirmation"]
    assert ref("privacy", "purge", other, "--confirm", key, status=5) == "purge_mismatch"
    assert ref("privacy", "purge", path, "--confirm", key)["removed_sessions"] == 1
    assert ref("track-status", other)["sessions"] == 1 and blobs(store) == [b"shared"]
    assert (path / "a.txt").read_text() == "shared"
    token = ref("privacy", "purge", other)["confirmation"]
    ref("privacy", "purge", other, "--confirm", token)
    assert blobs(store) == []


def test_quota_file_count_and_diff_limits(project, ref):
    path, store, root = project
    for i in range(6):
        (path / f"item{i}.txt").write_bytes((str(i) * 100 + "\n").encode() * 2500)
    session = Session(store, root, Options(True, max_mib=1, max_files=5))
    session.start()
    state = ref("track-status", path)
    assert state["skipped"]["file_limit"] == 1 and state["skipped"]["quota"] == 1
    assert state["snapshot_bytes"] <= 1024**2 and state["gaps"] == 1
    candidate = next(p for p, f in session.files.items() if f.digest)
    (path / candidate).write_text("small")
    session.sync()
    session.close()
    data = ref("timeline", path / candidate, "--diff")
    assert data["events"][0]["diff_truncated"]
    assert len(data["events"][0]["diff"]) <= 8192


def test_real_watchdog_and_shutdown(project):
    pytest.importorskip("watchdog")
    path, store, root = project
    ready = threading.Event()
    stop = threading.Event()
    session = Session(store, root, Options(True))
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(watcher.watch, session, ready.set, stop)
        try:
            assert ready.wait(6)

            def wait_for(action):
                deadline = time.monotonic() + 9
                while time.monotonic() < deadline:
                    if future.done():
                        future.result()
                    with store.connect() as db:
                        if db.execute(
                            "SELECT 1 FROM tracking_events WHERE action=?", (action,)
                        ).fetchone():
                            return
                    stop.wait(0.06)
                pytest.fail("Missing observation " + action)

            doc = path / "document.txt"
            doc.write_text("start")
            wait_for("created")
            doc.write_text("updated content")
            wait_for("modified")
            doc = doc.rename(path / "renamed.txt")
            wait_for("renamed")
            doc.unlink()
            wait_for("deleted")
        finally:
            (path / "final.txt").write_text("flush")
            stop.set()
            future.result(timeout=10)
    state = journal.inspect(store, root)
    assert state["state"] == "stopped" and state["events"] == 5


def test_real_watchdog_ctrl_c_and_no_hidden_session(project, ref, monkeypatch):
    pytest.importorskip("watchdog")
    path, store, root = project

    def interrupt(self, timeout=0):
        if timeout:
            (path / "final.txt").write_text("last edit")
            raise KeyboardInterrupt
        return False

    monkeypatch.setattr(watcher.Wakeups, "drain", interrupt)
    result = ref("track", path, "--content", "--days", "1")
    assert result["state"] == "stopped" and result["events"] == 1
    assert blobs(store) == [b"last edit"]
    assert journal.inspect(store, root)["sessions"] == 1


def test_private_home_and_same_timestamp_refresh(tmp_path):
    store = Store(tmp_path / "local-data")
    root = fs.local(tmp_path)
    doc = tmp_path / "readme.md"
    doc.write_text("first")
    stamp = doc.stat().st_mtime_ns
    store.path.parent.parent.mkdir()
    (store.path.parent.parent / "data.md").write_text("not tracked")
    session = Session(store, root, Options(True))
    session.start()
    assert blobs(store) == [b"first"]
    doc.write_text("other")
    os.utime(doc, ns=(stamp, stamp))
    session.sync(overflow=True)
    session.close()
    assert sorted(blobs(store)) == [b"first", b"other"]
