"""One foreground prompt. Session state never changes the process directory."""

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from refshell.adapters import filesystem as fs
from refshell.core.config import ConfigError
from refshell.core.models import Local, Reference, RefError
from refshell.core.references import References
from refshell.execution.plans import split_command
from refshell.interactive.help import CLEAR_HELP, help_text, print_help


def command_help() -> str:
    return help_text(80).plain


@dataclass(frozen=True)
class Remembered:
    alias: str
    identity: str
    kind: str


@dataclass
class State:
    cwd: Local
    provider: str | None = None
    model: str | None = None
    session_id: str = field(default_factory=lambda: str(uuid4()))
    last: Remembered | None = None
    recent: list[Remembered] = field(default_factory=list)
    pending: tuple[Remembered, ...] = ()
    plain: bool = False

    def clear(self) -> None:
        self.last = None
        self.pending = ()
        self.recent.clear()

    def remember(self, item: Remembered) -> None:
        self.last = item
        self.recent = [item, *[v for v in self.recent if v.identity != item.identity]][:8]


def change(state: State, refs: References, name: str) -> None:
    if name.startswith("@") and not name.startswith("@@"):
        ref = Reference.parse(name)
        item = refs.store.lookup(ref).resource
        if not isinstance(item, Local) or ref.field not in (None, "path"):
            raise RefError("not_directory", "Choose a directory reference.")
        fs.properties(item)
    else:
        item = fs.local(Path(state.cwd.path) / refs.expand(name))
    if item.kind != "directory":
        raise RefError("not_directory", "Choose an existing folder.")
    if item.path != state.cwd.path:
        state.clear()
    state.cwd = item


type Dispatch = Callable[[str, State, References], int]


def loop(
    state: State,
    refs: References,
    read: Callable[[], str],
    write: Callable[[str], None],
    dispatch: Dispatch,
    clear_history: Callable[[], None] = lambda: None,
    show_help: Callable[[], None] | None = None,
    show_folder: Callable[[str], None] | None = None,
) -> None:
    from refshell.interactive.phrases import session_phrase

    write("Welcome to RefShell!")
    write("Type help to see all commands and what each one does.")
    write("Use clear to clear the screen or exit to return to your terminal.")
    write(
        "Local interpretation first. Optional cloud review requires consent."
        if state.provider
        else "Local interpretation. No API key required."
    )
    while True:
        try:
            line = session_phrase(read().strip())
            if not line:
                continue
            if line.casefold() in ("exit", "quit"):
                write("RefShell closed. Returning to your terminal.")
                return
            if line.casefold().split() in (
                ["help"],
                ["--help"],
                ["-h"],
                ["ref", "--help"],
                ["ref", "-h"],
            ):
                if show_help:
                    show_help()
                else:
                    write(command_help())
            elif line.casefold() == "clear":
                from prompt_toolkit.shortcuts import clear

                clear()
            elif line.casefold().split() == ["help", "clear"]:
                write(CLEAR_HELP)
            elif line == ":clear-history":
                clear_history()
                write("History cleared.")
            elif line == "pwd":
                (show_folder or write)(state.cwd.path)
            elif line == ":clear-context":
                state.clear()
                write("Context cleared.")
            elif line.split(maxsplit=1)[0] == "cd":
                args = split_command(line)
                if len(args) != 2 or not args[1]:
                    raise RefError("invalid_directory", "Use cd PATH or cd @project.")
                change(state, refs, args[1])
                (show_folder or write)(state.cwd.path)
            else:
                fs.properties(state.cwd)
                status = dispatch(line, state, refs)
                if status:
                    state.clear()
                    write(f"Exit {status}")
        except EOFError:
            return
        except KeyboardInterrupt:
            state.clear()
            write("Cancelled.")
        except RefError as exc:
            state.clear()
            write(f"Error [{exc.code}] {exc}")
        except ConfigError as exc:
            state.clear()
            write(f"Configuration error. {exc}")
        except OSError:
            state.clear()
            write("I/O error. Check the folder and permissions.")


def session(
    refs: References,
    provider: str | None,
    model: str | None,
    history: str = "memory",
    *,
    plain: bool = False,
) -> None:
    from prompt_toolkit import PromptSession
    from prompt_toolkit.formatted_text import FormattedText

    from refshell import result_view
    from refshell.console import Output, _clean
    from refshell.interactive.completion import History, LocalCompletion
    from refshell.interactive.dispatch import dispatch

    def folder(path: str) -> None:
        if screen := Output(plain=plain).screen():
            result_view.details(screen, "Current Folder", {"path": path})
        else:
            print(_clean(path))

    entries = History(history, refs.store.path.parent.parent)
    style = "" if plain or os.getenv("NO_COLOR") else "bold fg:#ff69b4"
    marker = FormattedText([("", "\n"), (style, "ref>"), ("", " ")])
    prompt: PromptSession[str] = PromptSession(
        history=entries, completer=LocalCompletion(refs), complete_while_typing=False
    )
    loop(
        State(fs.local(Path.cwd()), provider, model, plain=plain),
        refs,
        lambda: prompt.prompt(marker),
        lambda text: print("\n".join(_clean(s) for s in text.splitlines())),
        dispatch,
        entries.clear,
        show_help=lambda: print_help(plain),
        show_folder=folder,
    )
