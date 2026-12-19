from unittest.mock import Mock

from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document

from refshell.adapters import launch
from refshell.core.config import load_settings
from refshell.core.references import References
from refshell.interactive.completion import History, LocalCompletion


def test_history(tmp_path):
    for mode in ("off", "memory", "local"):
        history = History(mode, tmp_path)
        for line in (
            "git status",
            "git status --token SECRET",
            "my private question",
            "GROQ_API_KEY=SECRET",
        ):
            history.append_string(line)
        assert history.get_strings() == ([] if mode == "off" else ["git status"])
        path = tmp_path / "shell-history.txt"
        assert path.exists() == (mode == "local")
        if path.exists():
            assert path.read_text() == "git status"
            history.clear()
            assert not path.read_text()


def test_completion(tmp_path, monkeypatch):
    refs = References(load_settings())
    refs.pin(str(tmp_path), "project", False)
    monkeypatch.setattr(launch, "run", Mock(side_effect=AssertionError))
    complete = LocalCompletion(refs)
    for text, expected in (
        ("fo", "follow"),
        ("follow @x --t", "--to"),
        ("show @pr", "@project"),
        ("code @project.p", "@project.path"),
        ("ref graph sh", "show"),
    ):
        assert expected in [
            item.text for item in complete.get_completions(Document(text), CompleteEvent())
        ]
