import pytest

from refshell.interactive.router import route


@pytest.mark.parametrize(
    ("kind", "text"),
    [
        ("native", "git status"),
        ("native", "docker ps"),
        ("native", "ls Downloads"),
        ("refshell", "pin . --as project"),
        ("refshell", "follow @backend --to image"),
        ("native", "docker logs @backend.id"),
        ("native", "code @project.path"),
        ("natural_language", "backend image"),
        ("natural_language", "open failed files"),
        ("natural_language", "git status summary"),
        ("natural_language", "What changed in 2h?"),
        ("invalid", "pin . --az project"),
        ("invalid", "gti status"),
        ("unsupported", "git status && docker ps"),
        ("native", ":native git status"),
        ("natural_language", ":ask docker containers"),
        ("empty", "  "),
        ("session_builtin", "exit"),
        ("ambiguous", "important"),
        ("invalid", "ref nonexistent"),
        ("invalid", 'git "bad'),
        ("refshell", "ref ls ."),
        ("natural_language", "tag backend important"),
        ("unsupported", "python --version > out"),
        ("invalid", "follow @backend --bad image"),
    ],
)
def test_routes(kind, text):
    decision = route(text)
    assert decision.kind == kind
    assert bool(decision.argv) == (kind in {"native", "refshell"})


def test_conversational_read_with_executable_collision(monkeypatch):
    monkeypatch.setattr("refshell.adapters.filesystem.search_path", lambda _: True)
    assert route("just inspect @2 now").kind == "natural_language"
    assert route(":native just inspect @2 now").kind == "native"
    assert route("ref inspect @2 now").kind == "invalid"
    assert route("just inspect @2 && ls").kind == "unsupported"
