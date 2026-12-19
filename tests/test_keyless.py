"""Exercise the packaged English model, without any provider credentials."""

import pytest

from refshell.adapters import filesystem as fs
from refshell.console import Output
from refshell.core.config import load_settings
from refshell.core.models import RefError
from refshell.core.references import References
from refshell.interactive.dispatch import dispatch
from refshell.interactive.semantic import EXAMPLES, rank
from refshell.interactive.session import State


def test_word_vectors_generalize():
    # Neither query word is in its intent prototypes.
    for word, expected in [("explanation", "inspect"), ("rely", "dependency")]:
        assert word not in EXAMPLES[expected]
        assert rank((word,))[0][1] == expected


def test_shell_without_key(monkeypatch, tmp_path, capsys):
    def unexpected(*args, **kw):
        pytest.fail("unexpected cloud request or API key prompt")

    monkeypatch.setattr(Output, "prompt_groq_key", unexpected)
    monkeypatch.setattr(Output, "approve_ai", unexpected)
    monkeypatch.setattr("refshell.ai.intent.interpret", unexpected)
    refs = References(load_settings())
    (tmp_path / "second.txt").touch()
    refs.pin(str(tmp_path), "project", False)
    refs.pin(str(tmp_path / "second.txt"), "sample", False)
    for provider in (None, "groq"):
        state = State(fs.local(tmp_path), provider=provider)
        for phrase in (
            "hey you have to inspect the @2",
            "just inspect @2 now",
            "Can you walk me through @sample?",
            "What do you know about '@sample'?",
            "Please give me an explanation of @2.",
            "Tell me more about sample",
            "What is @2?",
            "Show me a description of @sample",
            "Can you summarize it?",
        ):
            assert dispatch(phrase, state, refs) == 0
            assert "second.txt" in capsys.readouterr().out, phrase

    state = State(fs.local(tmp_path))
    for phrase in ("do not explain @sample", "upload @2", "what is the weather?"):
        with pytest.raises(RefError, match="identify"):
            dispatch(phrase, state, refs)


def test_offline_operations(tmp_path, monkeypatch, ref):
    monkeypatch.chdir(tmp_path)
    ref("pin", ".", "--as", "workspace")
    for phrase, operation in [
        ("Show me my saved references", "list"),
        ("What have I saved?", "list"),
        ("Can I see my inventory?", "list"),
        ("Show the project map", "graph"),
        ("What does @workspace rely on?", "dependencies"),
        ("Which resources rely on @workspace?", "dependents"),
        ("Please save my current directory as demo", "pin"),
        ("Could you open @workspace?", "open"),
    ]:
        plan = ref("ask", phrase, "--dry-run")
        assert plan["steps"][0]["operation"] == operation, phrase
        if operation in {"pin", "open"}:
            assert plan["steps"][0]["approval_required"]
    assert ref("ask", "What is @999?", status=3) == "missing_reference"
