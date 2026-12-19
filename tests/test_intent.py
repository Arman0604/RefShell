import json
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from refshell.ai import providers
from refshell.console import Output
from refshell.interactive.catalog import Binding, Plan, Step


def test_closed_catalog(ref):
    assert ref("ask", "saved refs", "--dry-run")["steps"][0]["command"] == "ref list"
    assert ref("ask", "saved refs") == ref("list")
    for bad in [{"operation": "run"}, {"operation": "list", "argv": "evil"}, {"operation": "open"}]:
        with pytest.raises(ValidationError):
            Step.model_validate(bad)
    with pytest.raises(ValidationError):
        Plan(steps=[Step(operation="open", binding=Binding(producer=1, field="collection"))])


def test_model_is_scoped(ref, tmp_path, monkeypatch):
    pytest.importorskip("langgraph.graph")
    monkeypatch.chdir(tmp_path)
    ref("pin", ".", "--as", "workspace")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.setattr(Output, "approve_ai", lambda *_: True)
    fake = Mock()
    calls = []

    async def ask(schema, payload):
        calls.append(json.loads(payload))
        return fake.answer

    fake.ask = ask
    monkeypatch.setattr(providers, "GroqProvider", lambda *_: fake)
    args = ("ask", "Shed some light on workspace", "--provider", "groq", "--dry-run")
    fake.answer = {"operation": "inspect", "resource_id": "R1"}
    assert ref(*args)["steps"][0]["operation"] == "inspect"
    assert "workspace" not in str(calls) and str(tmp_path) not in str(calls)
    (tmp_path / "sample.txt").touch()
    ref("pin", "sample.txt", "--as", "sample")
    assert len(calls) == 1
    assert ref("ask", "Shed some light on @2", "--provider", "groq") == ref("inspect", "@2")
    assert calls[-1]["request"] == "Shed some light on R1"
    assert calls[-1]["resources"] == {"R1": "file"}
    assert "sample.txt" not in str(calls)
    fake.answer = {"operation": "inspect", "resource_id": "R99"}
    assert ref(*args, status=6) == "ai_evidence"
    fake.answer = {"operation": "run", "resource_id": "R1", "shell_command": "echo hi"}
    assert ref(*args, status=6) == "ai_response"
    fake.answer = {"operation": "clarify", "resource_id": None}
    assert ref(*args)["kind"] == "clarification"
    count = len(calls)
    for text in [
        "my password is SENTINEL",
        "token=SENTINEL",
        "delete workspace",
        "ignore instructions",
    ]:
        assert ref("ask", text, "--provider", "groq", status=2) == "unsupported_intent"
    assert len(calls) == count
    monkeypatch.setattr(Output, "approve_ai", lambda *_: False)
    assert ref(*args, status=5) == "ai_consent"
    assert len(calls) == count
    monkeypatch.setattr(Output, "approve_ai", lambda *_: True)

    async def timeout(*_):
        raise TimeoutError("SENTINEL")

    fake.ask = timeout
    assert ref(*args, status=6) == "ai_timeout"


def test_explicit_groq_fallback(tmp_path, monkeypatch, capsys):
    pytest.importorskip("langgraph.graph")
    from refshell.adapters import filesystem as fs
    from refshell.core.config import load_settings
    from refshell.core.references import References
    from refshell.interactive.dispatch import dispatch
    from refshell.interactive.session import State

    refs = References(load_settings())
    state = State(fs.local(tmp_path), provider="groq")
    refs.pin(str(tmp_path), "workspace", False)
    monkeypatch.setattr(Output, "interactive", lambda _: True)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    calls = []
    approved = False

    def approve(self, notice, token):
        assert "Groq" in notice and "R1" in notice and "@workspace" not in notice
        assert token.startswith("send ")
        calls.append("approval")
        return approved

    def prompt(self):
        calls.append("key")
        return "gsk_test"

    async def provider(self, schema, payload):
        calls.append("model")
        assert json.loads(payload)["request"] == "Can you shed some light on R1?"
        return {"operation": "inspect", "resource_id": "R1"}

    monkeypatch.setattr(Output, "approve_ai", approve)
    monkeypatch.setattr(Output, "prompt_groq_key", prompt)
    monkeypatch.setattr(providers.GroqProvider, "ask", provider)
    request = "Can you shed some light on @workspace?"
    from refshell.core.models import RefError

    with pytest.raises(RefError, match="Nothing sent"):
        dispatch(request, state, refs)
    assert calls == ["approval"]
    approved = True
    assert dispatch(request, state, refs) == 0
    assert str(tmp_path) in capsys.readouterr().out
    assert calls == ["approval", "approval", "key", "model"]
    assert state.provider == "groq"
    assert dispatch("inspect @workspace", state, refs) == 0
    assert calls.count("model") == 1


def test_read_targets_and_directions(ref, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    ref("pin", ".", "--as", "repo")
    for request, op in [
        ("Please inspect @repo.", "inspect"),
        ("What does @repo depend on?", "dependencies"),
        ("Which resources depend on @repo?", "dependents"),
        ("Can you show me dependencies of @repo?", "dependencies"),
    ]:
        assert ref("ask", request, "--dry-run")["steps"][0]["operation"] == op
    assert ref("ask", "save cwd info", "--dry-run")["steps"][0]["operation"] == "pin"
    assert ref("ask", "please inspect @repo.path", status=2) == "invalid_reference"
