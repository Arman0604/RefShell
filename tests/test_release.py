"""Local release gates. Never open the developer's data directory."""

import os
import sqlite3
import sys
from contextlib import closing
from importlib.resources import files

import pytest

from refshell.core.models import Link, Reference, RefError
from refshell.core.storage import MIGRATIONS, Store, identity_key, migrate


@pytest.mark.parametrize("version", range(1, len(MIGRATIONS)))
def test_backup_then_upgrade(version, isolated_home, tmp_path):
    store = Store(isolated_home)
    store.path.parent.mkdir(mode=0o700, parents=True)
    old = files("refshell").joinpath("migrations")
    link = Link(url="https://example.org/")
    uid = str(link.resource_id)
    backup = tmp_path / "before.sqlite3"
    with closing(sqlite3.connect(store.path)) as db:
        migrate(db, [old.joinpath(name).read_text("utf-8") for name in MIGRATIONS[:version]])
        db.execute(
            "INSERT INTO resources VALUES (?,?,?,?,?)",
            (uid, link.kind, identity_key(link), link.model_dump_json(), "2026-01-01"),
        )
        db.execute("INSERT INTO aliases VALUES ('1','1',?,'2026-01-01')", (uid,))
        db.execute("UPDATE counters SET next_value=2")
        db.commit()
        with closing(sqlite3.connect(backup)) as target:
            db.backup(target)
    assert store.lookup(Reference.parse("@1")).resource == link
    assert store.save(Link(url="https://example.net/"), None).aliases == ("@2",)
    with store.connect() as db:
        assert db.execute("PRAGMA user_version").fetchone() == (len(MIGRATIONS),)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    with closing(sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA user_version").fetchone() == (version,)
        assert db.execute("SELECT resource_id FROM resources").fetchall() == [(uid,)]


def test_untrusted_values(isolated_home):
    store = Store(isolated_home)
    item = store.save(Link(url="https://example.org"), "site")
    value = "x'); DROP TABLE resources; --"
    store.annotate(item, "note", value)
    assert store.select(("url') OR 1=1 --",), lambda _: True) == []
    assert store.lookup(Reference.parse("@site")).note == value


def test_linked_data_home(isolated_home, tmp_path):
    other = tmp_path / "outside"
    other.mkdir()
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(other), str(isolated_home))
    else:
        isolated_home.symlink_to(other, target_is_directory=True)
    with pytest.raises(RefError, match="without links"):
        Store(isolated_home).records(1, 0)
    assert not list(other.iterdir())


def test_child_environment_and_masks(ref, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for key in ("GROQ_API_KEY", "OPENAI_API_KEY", "LANGSMITH_API_KEY", "LANGCHAIN_API_KEY"):
        monkeypatch.setenv(key, "SENTINEL")
    data = ref(
        "capture",
        "@output",
        "--",
        sys.executable,
        "-c",
        "import os;print('SENTINEL' in os.environ.values());"
        "print('Cookie: first=1; second=SENTINEL');print('Bearer SENTINEL')",
    )
    assert data["stdout"].startswith("False")
    assert "SENTINEL" not in data["stdout"]
    assert "SENTINEL" not in str(ref("inspect", "@output"))
