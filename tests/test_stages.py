import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from refshell.adapters import filesystem as fs
from refshell.adapters import launch
from refshell.console import Output
from refshell.core.config import load_settings
from refshell.core.models import Reference, RefError
from refshell.core.references import References
from refshell.execution import ledger
from refshell.interactive.dispatch import dispatch
from refshell.interactive.session import State


@pytest.fixture
def shell(tmp_path, monkeypatch):
    monkeypatch.setattr(Output, "interactive", lambda *_: True)
    monkeypatch.setattr(Output, "confirm_files", lambda *_: True)
    state = State(fs.local(tmp_path))
    refs = References(load_settings())
    return refs, state, lambda line: dispatch(line, state, refs)


def test_stages(shell, tmp_path, monkeypatch):
    refs, state, call = shell
    (tmp_path / "package.json").write_text(
        '{"scripts":{"test":"node --check sample.js"},"refshell":{"test":{"requires":[]}}}'
    )
    script = tmp_path / "sample.js"
    script.write_text("bad syntax")
    monkeypatch.setattr(fs, "program", lambda name: fs.local(Path(sys.executable), executable=True))
    run = Mock(return_value=launch.Result(1, "sample.js:2:1: error invalid", "", False))
    editor = Mock()
    monkeypatch.setattr(launch, "run", run)
    monkeypatch.setattr(launch, "open_editor", editor)
    prompts = []
    monkeypatch.setattr(
        Output, "confirm_files", lambda self, q, paths: prompts.append(paths) is None
    )
    assert call("test errors open tag needs-fixing") == 1
    assert len(prompts) == 4 and all(f"{script}:2:1" in prompt for prompt in prompts[2:])
    assert run.call_count == editor.call_count == 1 and editor.call_args.kwargs["line"] == 2
    assert refs.store.lookup(Reference.parse("@failedFiles[0]")).tags == ("needs-fixing",)
    assert state.last.alias == "@failedFiles"
    assert call("open them") == 0 and editor.call_count == 2
    (tmp_path / "package.json").write_text('{"scripts":{"test":"arbitrary"}}')
    with pytest.raises(RefError, match="verified"):
        call("run my tests")
    assert run.call_count == 1


def test_denial(ref, tmp_path, monkeypatch, isolated_home):
    monkeypatch.chdir(tmp_path)
    assert ref("ask", "save cwd project", status=5) == "approval_refused"
    assert ref("ask", "save cwd project", "--dry-run")["dry_run"]
    assert not list(isolated_home.rglob("*.sqlite*"))


def test_claim(shell, monkeypatch, tmp_path):
    refs, _, call = shell
    assert call("save cwd Project") == 0
    with refs.store.connect() as db:
        args = db.execute(
            "SELECT plan_id,body,created,expires FROM plans WHERE status='succeeded'"
        ).fetchone()
    assert "save cwd" not in args[1]
    with pytest.raises(RefError, match="claimed"):
        ledger.claim(refs.store, *args)

    def change(*_):
        sub = tmp_path / "sub"
        sub.mkdir()
        refs.pin(str(sub), "Project", True)
        return True

    monkeypatch.setattr(Output, "confirm_files", change)
    with pytest.raises(RefError, match="changed"):
        call("Project tag Private")
    assert not refs.store.tagged("Private")
    monkeypatch.setattr(Output, "confirm_files", lambda *_: False)
    with pytest.raises(RefError, match="Cancelled"):
        call("Project tag Private")
    times = iter([100.0, 221.0])
    monkeypatch.setattr(ledger.time, "time", lambda: next(times, 221.0))
    monkeypatch.setattr(Output, "confirm_files", lambda *_: True)
    with pytest.raises(RefError, match="expired"):
        call("Project tag Private")
    assert not refs.store.tagged("Private")


def test_parallel(shell, tmp_path):
    _, _, call = shell
    (tmp_path / "Downloads").mkdir()
    assert call("list downloads mkdir Demo parallel") == 0
    assert (tmp_path / "Demo").is_dir()


def test_timeline(shell, capsys):
    _, _, call = shell
    assert call("files created today") == 0
    assert call("backend 2h db changes why") == 0
    text = capsys.readouterr().out
    assert "UTC" in text and "Cause is unknown" in text and "No dated events" in text


def test_forwarded_commands(shell, tmp_path, monkeypatch):
    refs, state, call = shell
    assert call("save cwd Project") == 0
    assert call("project note Keep Git status?") == 0
    assert call("project environment Test") == 0
    assert call("project tag Urgent") == 0
    row = refs.store.lookup(Reference.parse("@Project"))
    assert row.note == "Keep Git status?" and row.metadata["environment"] == "Test"
    assert row.tags == ("Urgent",)
    assert call("ls . --save folders") == 0
    with pytest.raises(RefError, match="does not support"):
        call('ref ask "their Git status" --dry-run')
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "demo.js").touch()
    assert call("ls src --save files") == 0
    assert call('ref ask "their Git status" --dry-run') == 0
    assert state.last.alias == "@files"
    outside = tmp_path.parent
    refs.pin(str(outside), "other", False)
    with pytest.raises(RefError, match="outside"):
        call("other tag urgent")
    assert not refs.store.lookup(Reference.parse("@other")).tags
    with pytest.raises(RefError, match="Unknown alias"):
        call(":ask @missing details")


def test_interrupted_approval(shell, monkeypatch):
    refs, state, call = shell

    def cancel(*_):
        raise KeyboardInterrupt

    monkeypatch.setattr(Output, "confirm_files", cancel)
    with pytest.raises(KeyboardInterrupt):
        call("save cwd Project")
    assert state.last is None and not refs.store.alias_target("Project")
