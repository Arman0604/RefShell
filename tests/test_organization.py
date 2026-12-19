import io
import json
import sys

import pytest

from refshell import cli
from refshell.core.models import RefError
from refshell.core.organization import Organization
from refshell.core.storage import Store


def test_labels_follow_identity(ref, tmp_path):
    path = tmp_path / "demo.txt"
    path.write_bytes(b"original")
    before = path.stat()
    ref("pin", path, "--as", "Guide")
    ref("pin", "@guide", "--as", "Copy")
    ref("tag", "@Guide", "Important")
    ref("tag", "@1", "important")
    ref("note", "@copy", "Review this file")
    ref("meta", "set", "@guide", "Owner", "team A")
    for alias in ("@Guide", "@1", "@copy"):
        data = ref("show", alias)
        assert data["tags"] == ["Important"]
        assert data["note"] == "Review this file"
        assert data["metadata"] == {"owner": "team A"}
    assert ref("meta", "get", "@1", "OWNER")["value"] == "team A"
    ref("pin", "https://example.org", "--as", "guide", "--replace")
    assert ref("show", "@guide")["tags"] == []
    assert ref("inspect", "@1")["metadata"] == {"owner": "team A"}
    ref("untag", "@copy", "#IMPORTANT")
    ref("untag", "@1", "important")
    assert ref("inspect", "@1")["tags"] == []
    assert path.stat().st_mtime_ns == before.st_mtime_ns
    assert path.stat().st_ino == before.st_ino
    assert path.read_bytes() == b"original"


def test_indexed_annotations_and_dynamic_tags(ref, tmp_path):
    folder = tmp_path / "src"
    folder.mkdir()
    (folder / "A file.txt").touch()
    files = ref("ls", folder, "--save", "@files")
    item = files["items"][0]
    ref("tag", "@files[0]", "review")
    ref("note", "@files[0]", "Check authentication tests")
    ref("meta", "set", "@files[0]", "owner", "backend-team")
    assert ref("show", item["aliases"][0])["note"] == "Check authentication tests"
    assert ref("inspect", "@files")["items"][0]["metadata"]["owner"] == "backend-team"
    ref("pin", "https://example.org", "--as", "site")
    ref("tag", "@site", "Review")
    found = ref("find", "--tag", "REVIEW")["items"]
    assert [m["kind"] for m in found] == ["file", "url"]
    assert ref("inspect", "#review")["items"] == found
    ref("group", "create", "@reviewers", "--from", "#review")
    ref("untag", "@site", "review")
    assert ref("inspect", "#review")["count"] == 1
    assert ref("inspect", "@reviewers")["items"][1]["tags"] == []
    assert ref("show", "@reviewers[1].host")["value"] == "example.org"
    assert ref("find", "--tag", "absent")["items"] == []


def test_metadata_roundtrip_and_removal(ref, tmp_path):
    ref("pin", tmp_path)
    ref("note", "@1", "hello")
    ref("note", "@1", "another note")
    value = "Bob's files'); DROP TABLE aliases;-- 你好"
    ref("meta", "set", "@1", "review_owner", "Bob")
    ref("meta", "set", "@1", "review_owner", value)
    assert ref("meta", "get", "@1", "review_owner")["value"] == value
    assert ref("show", "@1")["note"] == "another note"
    ref("meta", "unset", "@1", "review_owner")
    assert ref("meta", "get", "@1", "review_owner", status=3) == "missing_metadata"
    assert ref("meta", "unset", "@1", "review_owner", status=3) == "missing_metadata"
    ref("note", "@1", "")
    assert ref("show", "@1")["note"] is None
    assert ref("show", "@1")["metadata"] == {}


@pytest.mark.parametrize(
    "key",
    [
        "resource_id",
        "ID",
        "Identity-Key",
        "modified_at",
        "Path",
        "tagS",
        "gitStatus",
        "kind",
        "note",
        "provider",
        "STATUS",
        "name",
        "host",
        "PROPERTIES",
    ],
)
def test_read_only_fields(ref, key, tmp_path):
    original = ref("pin", tmp_path)
    assert ref("meta", "set", "@1", key, "replace", status=2) == "reserved_key"
    assert ref("show", "@1") == original


@pytest.mark.parametrize(
    "key",
    [
        "password",
        "privateKey",
        "Api-Key",
        "access_TOKEN",
        "aws_secret_access_key",
        "auth",
        "clientSecret",
        "Connection_String",
        "apiKey",
        "credentials",
        "db_password",
    ],
)
def test_sensitive_keys_rejected(ref, key, isolated_home):
    assert ref("meta", "set", "@1", key, "sentinel", status=5) == "sensitive_key"
    assert not isolated_home.exists()


@pytest.mark.parametrize(
    "label", ["", "a b", "../other", "@@", "##double", "a.b", "' or 1=1", "a" * 65]
)
def test_bad_labels(ref, label):
    assert ref("tag", "@1", label, status=2) == "invalid_tag"
    assert ref("meta", "set", "@1", label, "value", status=2) == "invalid_key"


def test_value_limits(ref, tmp_path):
    ref("pin", tmp_path)
    ref("meta", "set", "@1", "team", "a" * 1024)
    for bad in ("", "   ", "x" * 1025, "界" * 342, "x\x1b[31m"):
        assert ref("meta", "set", "@1", "team", bad, status=2) == "invalid_value"
    assert ref("meta", "get", "@1", "team")["value"] == "a" * 1024
    assert ref("note", "@1", "x" * 4097, status=2) == "invalid_value"
    assert ref("tag", "@1.path", "test", status=2) == "expected_resource"


def test_filter_snapshot_and_groups(ref, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "one.PY").touch()
    (root / "two.py").touch()
    (root / "other.txt").touch()
    (root / "folder.py").mkdir()
    ref("ls", root, "--save", "@all")
    ref("pin", "@all[1]", "--as", "Main")
    ref("pin", "https://docs.example.org", "--as", "docs")
    ref("pin", "tool:" + sys.executable, "--as", "py")
    assert ref("select", "--name", "ma?n")["items"][0]["name"] == "one.PY"
    assert ref("select", "--name", "docs.*")["items"][0]["kind"] == "url"
    assert [m["kind"] for m in ref("select", "--capability", "run")["items"]] == ["executable"]
    assert len(ref("select", "--capability", "open")["items"]) == 5
    assert ref("select", "--type", "url", "--capability", "ls")["items"] == []
    chosen = ref("select", "--type", "file", "--name", "*.py", "--save", "@sources")
    assert [r["name"] for r in chosen["items"]] == ["one.PY", "two.py"]
    assert (
        ref("select", "--from", "@all", "--type", "file", "--name", "*.py")["items"]
        == chosen["items"]
    )
    ref("group", "create", "@g", "--from", "@sources", "--from", "@all")
    first = ref("inspect", "@g")
    assert [m["name"] for m in first["items"]] == ["one.PY", "two.py", "folder.py", "other.txt"]
    assert first["member_ids"] == [m["resource_id"] for m in first["items"]]
    assert ref("show", "@g[0]")["aliases"] == ref("show", "@main")["aliases"]
    (root / "aaa.py").touch()
    ref("ls", root, "--save", "@all", "--replace")
    ref("select", "--type", "url", "--save", "sources", "--replace")
    assert ref("inspect", "@g")["member_ids"] == first["member_ids"]
    assert ref("group", "create", "@g", "--from", "@all", status=2) == "duplicate_alias"
    assert ref("select", "--save", "g", status=2) == "duplicate_alias"


def test_collection_constraints(ref, tmp_path):
    ref("pin", tmp_path, "--as", "demo")
    ref("select", "--type", "directory", "--save", "dirs")
    ref("tag", "@dirs", "special")
    assert ref("show", "@demo")["tags"] == []
    assert ref("group", "create", "new", "--from", "#special", status=2) == "nested_collection"
    assert ref("group", "create", "new", "--from", "@demo", status=2) == "expected_collection"
    assert ref("select", "--capability", "explode", status=2) == "invalid_capability"
    assert ref("select", "--name", "", status=2) == "invalid_pattern"
    assert ref("select", "--type", "unknown", status=2) == "invalid_type"
    assert ref("select", "--replace", status=2) == "missing_alias"
    assert ref("select", "--from", "#special")["items"] == []
    ref("forget", "@1")
    ref("forget", "@demo")
    ref("group", "create", "new", "--from", "@dirs")
    assert ref("show", "@new[0]")["aliases"] == []
    assert ref("show", "@1", status=3) == "missing_reference"


def test_partial_result_inspects_every_member(ref, tmp_path, monkeypatch, capsys):
    folder = tmp_path / "src"
    folder.mkdir()
    for name in ("a", "b", "c"):
        (folder / name).touch()
    ref("ls", folder, "--save", "files")
    (folder / "a").unlink()
    (folder / "c").unlink()
    monkeypatch.setattr(sys, "argv", ["ref", "--json", "inspect", "@files"])
    assert cli.main() == 6
    response = json.loads(capsys.readouterr().out)
    assert not response["ok"] and response["error"]["code"] == "partial_result"
    assert [m["status"] for m in response["data"]["items"]] == ["stale", "available", "stale"]
    assert ref("group", "create", "new", "--from", "@files", status=6) == "partial_result"
    assert ref("show", "@new", status=3) == "missing_reference"
    assert ref("tag", "@files", "blocked", "--members", status=6) == "partial_result"
    assert ref("show", "@files[1]")["tags"] == []


def test_bulk_tag_confirmation(ref, tmp_path, monkeypatch, capsys):
    ref("pin", tmp_path)
    ref("pin", "https://example.org")
    ref("select", "--save", "@all")
    assert ref("tag", "@all", "important", "--members", status=5) == "approval_refused"
    assert ref("find", "--tag", "important")["items"] == []
    for action, reply, expected in [("tag", "\n", 5), ("tag", "yes\n", 0), ("untag", "y\n", 0)]:
        monkeypatch.setattr(sys, "argv", ["ref", action, "@all", "important", "--members"])
        fake_input = io.StringIO(reply)
        monkeypatch.setattr(fake_input, "isatty", lambda: True)
        monkeypatch.setattr(sys, "stdin", fake_input)
        monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
        assert cli.main() == expected
        preview = capsys.readouterr().err
        assert "2 resources" in preview and "[y/N]" in preview
        assert "example.org" in preview
        assert len(ref("find", "--tag", "important")["items"]) == (
            2 if action == "tag" and not expected else 0
        )


def test_mixed_group_is_not_launched(ref, tmp_path, monkeypatch):
    ref("pin", tmp_path)
    ref("pin", "tool:" + sys.executable)
    ref("select", "--save", "mixed")
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: pytest.fail("unexpected launch"))
    assert ref("open", "@mixed", status=2) == "incompatible_members"
    ref("select", "--from", "@mixed", "--capability", "open", "--save", "openable")
    assert ref("show", "@openable.count")["value"] == 1
    assert ref("open", "@openable", status=2) == "unsupported_open"


def test_bulk_limit_rolls_back_earlier_members(ref, isolated_home, tmp_path):
    ref("pin", tmp_path)
    ref("pin", "https://example.org")
    ref("select", "--save", "all")
    store = Store(isolated_home)
    members = store.records(2, 0)
    for n in range(64):
        store.change_tags(members[1:], f"t{n}", False)
    with pytest.raises(RefError, match="64 tags"):
        Organization(store).tag(
            "@all", "extra", members=True, remove=False, confirm=lambda *a: True
        )
    assert ref("show", "@1")["tags"] == []
    assert len(ref("show", "@2")["tags"]) == 64
    for n in range(32):
        store.annotate(members[0], f"k{n}", "ok")
    assert ref("meta", "set", "@1", "extra", "no", status=2) == "metadata_limit"
    assert len(ref("show", "@1")["metadata"]) == 32


def test_plain_queries_and_no_prompt_in_pipes(ref, tmp_path, monkeypatch, capsys):
    ref("pin", tmp_path, "--as", "demo")
    ref("meta", "set", "@demo", "team", "one")
    ref("tag", "@demo", "checked")
    ref("select", "--save", "all")

    def invoke(*args, status=0):
        monkeypatch.setattr(sys, "argv", ["ref", *args])
        assert cli.main() == status
        return capsys.readouterr()

    assert "meta.team" in invoke("show", "@demo").out
    assert "one" in invoke("meta", "get", "@demo", "team").out
    assert "checked" in invoke("inspect", "#checked").out
    assert "@demo" in invoke("inspect", "@all").out
    assert "@demo" in invoke("select", "--save", "again").out
    monkeypatch.setattr(sys, "stdin", io.StringIO("yes\n"))
    assert "approval_refused" in invoke("untag", "@all", "checked", "--members", status=5).err
    assert ref("show", "@demo")["tags"] == ["checked"]


@pytest.mark.parametrize(
    "args",
    [
        ["group"],
        ["group", "create"],
        ["meta"],
        ["meta", "set"],
        ["meta", "get"],
        ["meta", "unset"],
        ["tag"],
        ["untag"],
        ["select"],
        ["find"],
        ["note"],
    ],
)
def test_help_is_offline(ref, isolated_home, args):
    assert "ref " + " ".join(args) in ref(*args, "--help")["help"]
    assert not isolated_home.exists()


def test_identity_rechecked_after_prompt(ref, tmp_path, isolated_home):
    f = tmp_path / "doc"
    f.touch()
    ref("pin", f)
    ref("pin", "https://example.org")
    ref("select", "--save", "all")

    def approve(*args):
        f.rename(tmp_path / "old")
        f.touch()
        return True

    with pytest.raises(RefError, match="stale"):
        Organization(Store(isolated_home)).tag(
            "@all", "demo", members=True, remove=False, confirm=approve
        )
    assert ref("show", "@2")["tags"] == []


@pytest.mark.parametrize("width", [48, 144])
def test_terminal_tag_badges(ref, tmp_path, monkeypatch, capsys, width):
    from rich.console import Console
    from rich.text import Text

    from refshell import console

    file = tmp_path / "totals.py"
    file.touch()
    ref("pin", file, "--as", "totals")
    ref("pin", "@totals", "--as", "copy")
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(
        console, "Console", lambda **kw: Console(width=width, legacy_windows=False, **kw)
    )

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["ref", *args])
        assert cli.main() == 0
        output = Text.from_ansi(capsys.readouterr().out).plain
        assert max(map(len, output.splitlines())) <= width
        return output

    text = run("tag", "@totals", "--tag", "review,important")
    assert all(
        word in text
        for word in (
            "@totals",
            "@copy",
            "Total Tags",
            "Available",
            "find --tag review",
            "inspect @totals",
            "tag @totals --tag -important",
        )
    )
    assert any("Aliases" in line and "Status" in line for line in text.splitlines()) == (
        width == 144
    )
    assert "Total Tags 2" in " ".join(text.split())
    assert "Total Tags 2" in " ".join(run("tag", "@copy", "REVIEW").split())
    assert "Total Tags 1" in " ".join(run("tag", "@totals", "--tag", "-important").split())
    assert ref("show", "@copy")["tags"] == ["review"]
    text = run("untag", "@copy", "review")
    assert "Total Tags 0" in " ".join(text.split()) and "find --tag" not in text


def test_multi_tag_atomic_and_json(ref, tmp_path):
    ref("pin", tmp_path, "--as", "demo")
    assert ref("tag", "@demo", "--tag", "Review,important,review") == {
        "operation": "tag",
        "tag": "Review,important",
        "targets": 1,
    }
    for labels in ("a,,b", "new,bad.tag", "new,-Review"):
        assert ref("tag", "@demo", "--tag", labels, status=2) == "invalid_tag"
    assert (
        ref("tag", "@demo", "--tag", ",".join(f"x{i}" for i in range(63)), status=2) == "tag_limit"
    )
    assert ref("show", "@demo")["tags"] == ["important", "Review"]
    ref("tag", "@demo", "--tag", "-review,-important")
    assert ref("show", "@demo")["tags"] == []
