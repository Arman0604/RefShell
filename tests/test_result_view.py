import sys
from pathlib import Path

import pytest
from rich.console import Console
from rich.text import Text

from refshell import cli, console
from refshell.adapters import filesystem as fs
from refshell.adapters import launch
from refshell.core.config import load_settings
from refshell.core.references import References
from refshell.interactive.dispatch import dispatch
from refshell.interactive.session import State


@pytest.fixture
def terminal(monkeypatch, tmp_path, capsys):
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setenv("TERM", "xterm-256color")

    def run(*args, width=130):
        monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
        monkeypatch.setattr(
            console, "Console", lambda **kw: Console(width=width, legacy_windows=False, **kw)
        )
        monkeypatch.setattr(sys, "argv", ["ref", *args])
        code = cli.main()
        captured = capsys.readouterr()
        assert code == 0, captured.err
        text = Text.from_ansi(captured.out).plain
        assert max(map(len, text.splitlines()), default=0) <= width
        return text

    return run


@pytest.mark.parametrize("width", [46, 130])
def test_pin_related(terminal, ref, monkeypatch, width):
    path = Path("[blue]totals.py")
    path.write_bytes(b"abcd")
    ref("pin", path, "--as", "totals")
    ref("pin", "@totals", "--as", "new")
    opened = []
    monkeypatch.setattr(launch, "open_editor", lambda item, editor: opened.append(item.path))
    output = terminal("open", "@new", width=width)
    assert "Open Request" in output and "inspect @new" in output and opened == [str(path.resolve())]
    output = terminal("inspect", "@totals", width=width)
    assert "Resource Inspection" in output and "4 B" in output
    assert "open @totals" in output and "enrich @totals --with git.status" in output
    assert "inspect @totals" not in output
    assert "Reference Details" in terminal("show", "@new.path", width=width)
    assert "Resource Note" in terminal("note", "@new", "[red]literal", width=width)
    assert "Metadata" in terminal("meta", "set", "@new", "team", "[red]abc", width=width)
    assert "[red]abc" in terminal("meta", "get", "@new", "team", width=width)
    assert "removed" in terminal("meta", "unset", "@new", "team", width=width)
    assert "Alias Removed" in terminal("forget", "@new", width=width)
    assert ref("show", "@totals")["note"] == "[red]literal"


def test_resources_and_groups(terminal, ref):
    Path("demo.txt").touch()
    ref("pin", "demo.txt", "--as", "guide")
    ref("tag", "@guide", "review")
    assert "Tag Matches" in terminal("find", "--tag", "review")
    assert "No items." in terminal("find", "--tag", "unused")
    assert "inspect @docs" in terminal("select", "--type", "file", "--save", "docs")
    assert "Group Members" in terminal("group", "create", "team", "--from", "@docs")
    assert "inspect @team[0]" in terminal("inspect", "@team")
    assert "Folder Contents" in terminal("ls", ".")
    assert "Saved References" in terminal("list")
    assert "No retained tracker history" in terminal("track-status", ".")
    assert "No history removed" in terminal("privacy", "purge", ".")


def test_ai_and_relationships(terminal, ref):
    Path("compose.yaml").write_text(
        "services:\n  web:\n    image: demo\n    depends_on: [db]\n  db:\n    image: db\n"
    )
    ref("graph", "discover", "--project", ".", "--no-runtime")
    assert "web -> db" in terminal("dependencies", "service:web")
    assert "db <- web" in terminal("dependents", "service:db")
    assert "Impact Analysis" in terminal("ai", "impact", "docker compose stop db")
    assert "Nothing sent" in terminal("ai", "discover", "--preview", "--no-runtime")
    assert "Request Preview" in terminal("ask", "project changes 2h", "--dry-run")


def test_shell_capture_and_stream(terminal, ref, monkeypatch, capsys):
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    refs = References(load_settings())
    state = State(fs.local(Path.cwd()))
    ref("pin", "tool:" + sys.executable, "--as", "py")
    out = terminal("capture", "@check", "--", "@py.path", "--version")
    assert "Capture Result" in out and "inspect @check" in out
    assert dispatch("inspect @check", state, refs) == 0
    text = Text.from_ansi(capsys.readouterr().out).plain
    assert "show @check.stdout" in text and "stdout" in text
    assert terminal("show", "@check.stdout").strip().startswith("Python")
    assert "File Locations" in terminal("resolve", "@check", "--type", "file", "--save", "found")


def test_saved_plan_and_merged_steps(terminal, ref):
    Path("src").mkdir()
    Path("tests").mkdir()
    plan = ref("merge", "ls src", "ls tests", "--ai", "--dry-run")
    details = terminal("plan", "show", plan["plan_id"], "--details")
    assert (
        "Saved Merge Plan" in details and "Step 2" in details and "No automatic rollback" in details
    )
    ref("merge", "ls src", "ls tests", "--save", "job")
    assert "inspect @job[0]" in terminal("inspect", "@job")
    task = terminal("inspect", "@job[0]")
    assert "Command output was not saved." in task and "show @job[0].stdout" not in task


def test_stored_observations_and_plain(terminal, ref, isolated_home):
    Path("data.txt").touch()
    saved = ref("pin", "data.txt", "--as", "data")
    from refshell.core.storage import Store

    Store(isolated_home).enrich(
        {
            saved["resource_id"]: {
                "git.status": {
                    "value": {"state": "clean"},
                    "source": "git",
                    "observed_at": "2026-12-15T00:00:00Z",
                    "status": "ok",
                }
            }
        }
    )
    text = terminal("inspect", "@data")
    assert "Stored Enrichments" in text and "git.status" in text and "2026-12-15" in text
    assert "Clean" in text and "Clean" in terminal("list")
    (isolated_home / "config.toml").write_text("plain = true")
    assert "Resource Inspection" not in terminal("inspect", "@data", width=500)


def test_shell_folder_commands(terminal, monkeypatch, capsys):
    from refshell.interactive.session import loop

    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    state = State(fs.local(Path.cwd()))
    refs = References(load_settings())
    commands = iter(["mkdir source", "ls", "cd source", "pwd", "exit"])
    folders = []
    loop(state, refs, lambda: next(commands), lambda _: None, dispatch, show_folder=folders.append)
    output = Text.from_ansi(capsys.readouterr().out).plain
    assert "Folder Created" in output and "Folder Contents" in output
    assert folders == [str(Path.cwd() / "source")] * 2
