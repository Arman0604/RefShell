from pathlib import Path

import pytest

from refshell.adapters import filesystem as fs
from refshell.core.config import load_settings
from refshell.core.references import References
from refshell.interactive.session import State, loop


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "Example"
    root.mkdir()
    return State(fs.local(root)), References(load_settings())


def test_lifecycle(project, ref):
    state, refs = project
    before = Path.cwd()
    (Path(state.cwd.path) / "new folder").mkdir()
    seen = []
    inputs = iter(
        ["help", "pwd", 'cd "new folder"', KeyboardInterrupt(), "bad", "ok", "cd ..", "exit"]
    )

    def read():
        x = next(inputs)
        if isinstance(x, BaseException):
            raise x
        return x

    loop(state, refs, read, seen.append, lambda line, *_: 7 if line == "bad" else 0)
    assert "Cancelled." in seen and "Exit 7" in seen and seen[-2] == state.cwd.path
    assert seen[-1].startswith("RefShell closed.")
    assert any("new folder" in s for s in seen) and Path.cwd() == before
    loop(state, refs, lambda: (_ for _ in ()).throw(EOFError()), seen.append, lambda *_: 0)
    assert ref("shell", status=2) == "terminal_required"
    assert "pipes" in ref("shell", "--help")["help"]


def test_prompt_entrypoint(project, monkeypatch, capsys):
    from prompt_toolkit.application.current import create_app_session
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    from refshell.interactive.session import session

    state, refs = project
    monkeypatch.chdir(state.cwd.path)
    screen = DummyOutput()
    erased = []
    monkeypatch.setattr(screen, "erase_screen", lambda: erased.append(True))
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=screen):
        pipe.send_text(
            "help\nref --help\nref -h\n--help\n-h\npwd\npin . --as Here\nclear\n"
            "show @Here.path\nhelp clear\n:clear-history\nexit\n"
        )
        session(refs, None, None)
    output = capsys.readouterr().out
    assert output.startswith("Welcome to RefShell!\nType help to see all commands")
    assert erased == [True]
    assert "Clear the screen and keep your history" in output
    assert "Error [" not in output
    assert str(state.cwd.path) in output and "@Here" in output and "History cleared" in output
    assert output.count("RefShell Help") == 5
    assert "Returning to your terminal." in output


@pytest.mark.parametrize("plain,no_color", [(False, False), (True, False), (False, True)])
def test_prompt_spacing_and_color(project, monkeypatch, plain, no_color):
    from prompt_toolkit import PromptSession
    from prompt_toolkit.application.current import create_app_session
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    from refshell.interactive.session import session

    state, refs = project
    monkeypatch.chdir(state.cwd.path)
    monkeypatch.setenv("NO_COLOR", "1" if no_color else "")
    seen = []
    original = PromptSession.prompt

    def read(self, message):
        seen.append(list(message))
        return original(self, message)

    monkeypatch.setattr(PromptSession, "prompt", read)
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        pipe.send_text("pwd\nhelp\nexit\n")
        session(refs, None, None, plain=plain)
    style = "" if plain or no_color else "bold fg:#ff69b4"
    assert seen == [[("", "\n"), (style, "ref>"), ("", " ")]] * 3


@pytest.mark.parametrize("plain", [True, False])
def test_terminal_help(monkeypatch, capsys, plain):
    from rich.console import Console

    from refshell.interactive import help as guide

    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr(
        guide,
        "Console",
        lambda **kwargs: Console(width=120, legacy_windows=False, force_terminal=True, **kwargs),
    )
    guide.print_help(plain)
    output = capsys.readouterr().out
    assert "3) Collections" in output.splitlines()[0]
    assert ("\x1b[" in output) == (not plain)


def test_help_basic_idea():
    from refshell.interactive.help import help_text

    section = help_text(80).plain.split("Basic idea\n----------\n")[1].split("\n\n")[0]
    assert section.replace("\n  ", " ").splitlines() == [
        "- Save something once as a reference",
        "- Reuse it later with a short name",
        "- Follow relationships between resources",
        "- Enrich results with more information",
        "- Let AI agents simplify your terminal workflows, understand your "
        "requests, and help you execute commands intelligently.",
    ]


def test_help_covers_registered_commands():
    import click

    from refshell.interactive.dispatch import commands
    from refshell.interactive.help import GROUPS
    from refshell.interactive.router import BUILTINS
    from refshell.interactive.session import command_help

    guide = command_help()
    rows = {label: role for entries in GROUPS.values() for label, role in entries}
    assert all(label in guide and role for label, role in rows.items())
    expected = set(BUILTINS)
    for name, command in commands().commands.items():
        if isinstance(command, click.Group):
            expected.update(f"{name} {child}" for child in command.commands)
        else:
            expected.add(name)
    for name in expected:
        assert any(label == name or label.startswith(name + " ") for label in rows), name
    assert "Save" in rows["pin TARGET --as X"] and "terminal" in rows["exit"]


@pytest.mark.parametrize("width", [36, 80, 120, 144])
def test_help_layout(width):
    from refshell.interactive.help import help_text

    guide = help_text(width)
    lines = guide.plain.splitlines()
    assert max(map(len, lines)) <= width
    assert ("3) Collections" in lines[0]) == (width >= 120)
    assert "Reference notation" in guide.plain and "Quick start" in guide.plain
    assert "9) AI features" in guide.plain and "Tips" in guide.plain
    assert "@group[0]" in guide.plain and "pin . --as project" in guide.plain
    assert any("pin TARGET" in guide.plain[s.start : s.end] for s in guide.spans)


@pytest.mark.parametrize("line", ["exit", "quit", " EXIT "])
def test_exit_only_returns_from_session(project, line):
    state, refs = project
    inputs = iter([line, "remaining input"])
    loop(
        state,
        refs,
        lambda: next(inputs),
        lambda _: None,
        lambda *_: pytest.fail("Session exit must never be sent to a shell"),
    )
    assert next(inputs) == "remaining input"
