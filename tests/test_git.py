import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from refshell.adapters.git import parse_status
from refshell.core.models import RefError

GIT = shutil.which("git")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    if not GIT:
        pytest.skip("Git not installed")
    root = tmp_path / "project with spaces"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setenv("PATH", str(Path(GIT).parent))
    for key in list(os.environ):
        if key.upper().startswith("GIT_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")

    def git(*args):
        return subprocess.check_output(
            [GIT, *args], text=True, encoding="utf-8", timeout=20
        ).strip()

    git("init", "-q", "-b", "main")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.org")
    (root / "start file.txt").write_text("original")
    git("add", "--", "start file.txt")
    git("commit", "-qm", "initial")
    return git


def test_tracker_and_commit_keep_sources_separate(repo, ref):
    from refshell.adapters import filesystem as fs
    from refshell.core.config import load_settings
    from refshell.core.storage import Store
    from refshell.timeline.inventory import Options
    from refshell.timeline.journal import Session

    session = Session(Store(load_settings().data_dir), fs.local(Path.cwd()), Options(True))
    session.start()
    Path("start file.txt").write_text("updated")
    session.sync()
    repo("commit", "-qam", "Record edit")
    session.sync()
    session.close()
    data = ref("timeline", ".", "--diff")
    assert sorted(e["source"] for e in data["events"]) == ["file", "git", "git"]
    assert "same change" in str(data["coverage"]["notes"])
    assert data["current_changes"] == []


def test_merge_git_effects(repo, ref, monkeypatch):
    from refshell.console import Output

    repo("branch", "demo")
    plan = ref("merge", "git status", "git switch demo", "--sequential", "--dry-run")
    assert plan["conflicts"] and plan["approval_required"]
    assert plan["tasks"][1]["branch_hash"] == repo("rev-parse", "HEAD")
    assert ref("merge", "git switch demo", "ls .", status=5) == "merge_conflict"
    assert repo("branch", "--show-current") == "main"
    monkeypatch.setattr(Output, "confirm_merge", lambda self, p: True)
    result = ref("merge", "git switch demo", "git status", "--sequential")
    assert result["exit_code"] == 0 and repo("branch", "--show-current") == "demo"


def test_fixed_git_identity(repo, ref, tmp_path, monkeypatch):
    old = repo("rev-parse", "HEAD")
    pinned = ref("pin", "git:HEAD", "--as", "first")
    assert pinned["hash"] == old and pinned["subject"] == "initial"
    ref("pin", "repo:.", "--as", "repo")
    repo("mv", "start file.txt", "renamed 文档.txt")
    state = ref("inspect", "@repo")
    assert state["branch"] == "main"
    assert state["changes"] == [
        {"index": "R", "worktree": " ", "path": "renamed 文档.txt", "source": "start file.txt"}
    ]
    repo("commit", "-qm", "second")
    assert ref("pin", "git:HEAD~1")["resource_id"] == pinned["resource_id"]
    assert ref("pin", "git:HEAD")["hash"] != old
    assert ref("pin", "git:--help", status=2) == "invalid_revision"
    assert ref("pin", "git:HEAD^{tree}", status=3) == "git_missing"
    monkeypatch.chdir(tmp_path)
    assert ref("show", "@first.hash") == {"value": old}
    assert len(ref("select", "--type", "git_commit")["items"]) == 2


def test_git_filters_never_run(repo, ref):
    repo("config", "filter.sentinel.clean", "echo invoked > marker")
    Path(".gitattributes").write_text("*.txt filter=sentinel\n")
    Path("start file.txt").write_text("modified")
    assert ref("pin", "repo:.", status=5) == "git_filter"
    assert not Path("marker").exists()


def test_git_parser():
    assert (
        parse_status("C  new name\0old name\0?? untracked\0 M changed\0")[0]["source"] == "old name"
    )
    for raw in ["R  new\0", "M bad\0", "?? incomplete"]:
        with pytest.raises(RefError):
            parse_status(raw)
    assert parse_status("") == []


def test_follow_changes(repo, ref):
    first = ref("pin", "git:HEAD", "--as", "first")
    assert "changed-files" in ref("inspect", "@first")["relations"]
    Path("removed.txt").write_text("before")
    repo("add", "removed.txt")
    repo("commit", "-qm", "add extra")
    repo("mv", "start file.txt", "next file.txt")
    repo("rm", "-q", "removed.txt")
    repo("commit", "-qm", "rename and delete")
    ref("pin", "git:HEAD", "--as", "before")
    Path("removed.txt").write_text("different")
    repo("add", "removed.txt")
    repo("commit", "-qm", "recreate")
    initial = ref("follow", "@first", "--to", "changed-files")
    assert initial["mapping"][0]["input_id"] == first["resource_id"]
    assert initial["items"][0]["change"] == "A"
    result = ref("follow", "@before", "--to", "changed-files", "--save", "@changes")
    rows = {r["change"]: r for r in result["items"]}
    assert rows["R"]["previous_path"] == "start file.txt"
    assert rows["R"]["path"] == "next file.txt"
    assert rows["D"]["path"] == "removed.txt" and rows["D"]["status"] == "historical"

    assert (
        ref("run", "--", sys.executable, rows["D"]["aliases"][0] + ".path", status=2)
        == "historical_path"
    )
    assert ref("open", rows["D"]["aliases"][0], status=2) == "unsupported_open"
    assert ref("inspect", "@changes")["member_ids"] == result["mapping"][0]["output_ids"]


def test_follow_resolved_location(repo, ref, tmp_path, monkeypatch):
    root = Path.cwd()
    ref(
        "capture",
        "@test",
        "--",
        sys.executable,
        "-c",
        "print('start file.txt:1: error: test'); raise SystemExit(1)",
        status=1,
    )
    ref("resolve", "@test", "--save", "@failures")
    monkeypatch.chdir(tmp_path)
    ref("follow", "@failures[0]", "--to", "repository", "--save", "@worktree")
    assert ref("show", "@worktree.path")["value"] == str(root)
    info = ref("enrich", "@failures[0]", "--with", "git.status")["items"][0]
    assert info["line"] == 1 and info["enrichments"]["git.status"]["value"]["state"] == "clean"


def test_follow_merge_first_parent(repo, ref):
    repo("checkout", "-qb", "branch")
    Path("branch.txt").write_text("branch")
    repo("add", "branch.txt")
    repo("commit", "-qm", "side")
    repo("checkout", "-q", "main")
    Path("main.txt").write_text("main")
    repo("add", "main.txt")
    repo("commit", "-qm", "main")
    repo("merge", "-q", "--no-ff", "branch", "-m", "merge")
    ref("pin", "git:HEAD", "--as", "merge")
    changes = ref("follow", "@merge", "--to", "changed-files")["items"]
    assert [r["path"] for r in changes] == ["branch.txt"]


def test_enrich_git_and_follow_collection(repo, ref, monkeypatch, tmp_path):
    from refshell.adapters import git

    root = Path.cwd()
    files = root / "files"
    files.mkdir()
    (root / ".gitignore").write_text("ignored.*\n")
    for name in ("clean", "modified", "new", "ignored.log"):
        (files / name).write_text("first")
    repo("add", "files/clean", "files/modified")
    repo("commit", "-qm", "fixtures")
    head = repo("rev-parse", "HEAD")
    (files / "modified").write_text("staged")
    repo("add", "files/modified")
    (files / "modified").write_text("unstaged!")
    before = ref("ls", files, "--save", "@files")
    ref("tag", "@files[0]", "review")
    ref("meta", "set", "@files[0]", "owner", "team")
    monkeypatch.chdir(tmp_path)
    result = ref("follow", "@files", "--to", "repository", "--save", "@repos")
    assert ref("show", "@repos[0].path")["value"] == str(root)
    assert result["count"] == 1 and len(result["mapping"]) == 4
    assert all(m["output_ids"] == [result["items"][0]["resource_id"]] for m in result["mapping"])
    calls = []
    original = git.status

    def counted(*args, **kwargs):
        calls.append(args[0])
        return original(*args, **kwargs)

    monkeypatch.setattr(git, "status", counted)
    data = ref("enrich", "@files", "--with", "git.status,git.lastCommit")
    assert len(calls) == 1
    rows = {row["name"]: row["enrichments"] for row in data["items"]}
    assert rows["clean"]["git.lastCommit"]["value"]["hash"] == head
    assert rows["clean"]["git.status"]["value"]["state"] == "clean"
    modified = rows["modified"]["git.status"]["value"]
    assert modified["staged"] and modified["unstaged"]
    assert rows["ignored.log"]["git.status"]["value"]["state"] == "ignored"
    assert rows["new"]["git.status"]["value"]["state"] == "untracked"
    assert rows["new"]["git.lastCommit"]["value"] is None
    ref("enrich", "@files[0]", "--with", "git.status")
    after = ref("inspect", "@files")
    assert after["member_ids"] == [r["resource_id"] for r in before["items"]]
    first = after["items"][0]
    assert first["metadata"]["owner"] == "team" and first["tags"] == ["review"]
    assert (
        first["enrichments"]["git.status"]["observed_at"]
        > rows["clean"]["git.status"]["observed_at"]
    )
    assert first["enrichments"]["git.lastCommit"] == rows["clean"]["git.lastCommit"]
    outside = tmp_path / "outside.txt"
    outside.touch()
    ref("pin", outside, "--as", "outside")
    info = ref("enrich", "@outside", "--with", "git.status")["items"][0]
    assert info["enrichments"]["git.status"]["value"]["state"] == "outside_repository"
    assert ref("enrich", "@files", "--with", "git.bad", status=2) == "unsupported_field"
    assert ref("follow", "@outside", "--to", "image", status=2) == "unsupported_relation"
    (files / "new").unlink()
    assert ref("follow", "@files", "--to", "repository", status=6) == "partial_result"
    assert ref("enrich", "@files", "--with", "git.status", status=6) == "partial_result"


def test_follow_terminal_repository(repo, ref, monkeypatch, capsys):
    from rich.text import Text

    from refshell import cli

    ref("pin", "start file.txt", "--as", "source")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setenv("COLUMNS", "150")
    args = ["ref", "follow", "@source", "--to", "repository", "--save", "repo"]
    monkeypatch.setattr(sys, "argv", args)
    assert cli.main() == 0
    result = Text.from_ansi(capsys.readouterr().out).plain
    assert all(
        label in result
        for label in (
            "Follow Result",
            "Source:",
            "@source",
            "Relationship:",
            "repository",
            "Matches:",
            "Saved As:",
            "@repo",
            "Result",
            "Type",
            "Target",
            "Status",
            "Available",
            "git_repo",
        )
    )
    assert "inspect @repo" in result and "show @repo.path" in result
    assert "open @repo" not in result
    assert ref("show", "@repo.path")["value"] == str(Path.cwd())
    monkeypatch.setattr(sys, "argv", args)
    assert cli.main() == 2
    error = capsys.readouterr()
    assert "duplicate_alias" in error.err and "Follow Result" not in error.out


def test_enrich_terminal_git(repo, ref, capsys, monkeypatch):
    from rich.text import Text

    from refshell import cli

    Path("[red]totals.py").touch()
    ref("pin", "[red]totals.py", "--as", "totals")
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setenv("COLUMNS", "160")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(
        sys, "argv", ["ref", "enrich", "@totals", "--with", "git.status,", "git.lastCommit"]
    )
    assert cli.main() == 0
    output = Text.from_ansi(capsys.readouterr().out).plain
    assert all(
        s in output
        for s in (
            "@totals",
            "Updated",
            "1 item",
            "Untracked",
            "no commit found",
            "inspect @totals",
            "open @totals",
            "follow @totals --to repository",
        )
    )
    assert any("Index" in line and "git.lastCommit" in line for line in output.splitlines())
    assert (
        ref("enrich", "@totals", "--with", "git.status", "git.lastCommit", status=2)
        == "invalid_arguments"
    )
    assert ref("enrich", "@totals", "--with", "git.status")["fields"] == ["git.status"]


def test_english_git_requests(repo, monkeypatch, capsys):
    from refshell.adapters import filesystem as fs
    from refshell.console import Output
    from refshell.core.config import load_settings
    from refshell.core.models import Reference
    from refshell.core.references import References
    from refshell.interactive.dispatch import dispatch
    from refshell.interactive.session import State

    state = State(fs.local(Path.cwd()))
    refs = References(load_settings())
    refs.pin("start file.txt", "source", False)
    Path("second.txt").touch()
    monkeypatch.setattr(Output, "interactive", lambda *_: True)
    monkeypatch.setattr(Output, "confirm_files", lambda *_: True)
    assert dispatch("run git status", state, refs) == 0
    assert "second.txt" in capsys.readouterr().out
    assert dispatch("capture git status as report", state, refs) == 0
    assert "second.txt" in refs.show("@report.stdout")["value"]
    assert dispatch("follow @source to repository and save as repo", state, refs) == 0
    assert refs.store.lookup(Reference.parse("@repo")).resource.kind == "git_repo"
    assert dispatch("enrich @source with git status and last commit", state, refs) == 0
