from datetime import UTC, datetime

import pytest

from refshell.adapters import filesystem as fs
from refshell.core.config import load_settings
from refshell.core.models import DockerObject, RefError
from refshell.core.references import References
from refshell.interactive.dispatch import dispatch
from refshell.interactive.intent import period
from refshell.interactive.language import match
from refshell.interactive.session import State, change
from refshell.interactive.tools import Context


def test_choice(tmp_path, monkeypatch, ref):
    monkeypatch.chdir(tmp_path)
    refs = References(load_settings())
    for i, alias in enumerate(["Backend-dev", "Backend-prod"]):
        refs.store.save(
            DockerObject(
                kind="container", context="fixture", scope="a" * 64, name=alias, id=str(i) * 64
            ),
            alias,
        )
    result = ref("ask", "backend image", "--dry-run")
    assert result["kind"] == "clarification" and len(result["choices"]) == 2
    assert (
        ref("ask", "Backend-dev image", "--dry-run")["steps"][0]["command"]
        == "ref follow '@Backend-dev' --to image"
    )
    assert ref("ask", "open them", "--dry-run")["kind"] == "clarification"


def test_collection(tmp_path):
    refs = References(load_settings())
    (tmp_path / "file.py").touch()
    state = State(fs.local(tmp_path))
    dispatch("ls . --save files", state, refs)
    ctx = Context(state, refs)
    assert match("their git status", ctx).steps[0].target == "@files"
    assert match("tag them Important", ctx).steps[0].value == "Important"
    refs.pin(str(tmp_path), "files", True)
    with pytest.raises(RefError, match="changed"):
        match("open them", ctx)
    change(state, refs, "..")
    assert state.last is None and not state.recent


def test_fragments(ref, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    ref("pin", ".", "--as", "project")
    for text, op in [
        ("save cwd Home", "pin"),
        ("project note Keep THIS", "note"),
        ("important resources", "find"),
        ("last 2h changes", "timeline"),
        ("project tag Urgent", "tag"),
        ("project open vscode", "open"),
    ]:
        data = ref("ask", text, "--dry-run")
        assert data["steps"][0]["operation"] == op
        if op == "note":
            assert "Keep THIS" in str(data)
    assert ref("ask", "database memory", "--dry-run", status=2) == "unsupported_intent"
    assert ref("ask", "delete all files", "--dry-run", status=2) == "unsupported_intent"


def test_dates():
    now = datetime(2026, 1, 14, 10, tzinfo=UTC)
    start, end = period("yesterday", now)[1::2]
    assert datetime.fromisoformat(start).astimezone().hour == 0
    assert datetime.fromisoformat(end).astimezone().hour == 23
