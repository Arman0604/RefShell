"""Prompt-only dependencies. History contains only fixed, public command forms."""

import os
from collections.abc import Iterable
from contextlib import suppress
from pathlib import Path
from tempfile import NamedTemporaryFile

import click
from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.document import Document
from prompt_toolkit.history import InMemoryHistory

from refshell.core.models import RefError
from refshell.core.references import References
from refshell.interactive.dispatch import commands
from refshell.interactive.router import BUILTINS, NATIVE

SAFE = {
    "help",
    "pwd",
    "doctor",
    "list",
    "ls",
    "git status",
    "docker ps",
    "node --version",
    "python --version",
}
PROPS = {
    "file": ("path", "name", "size"),
    "directory": ("path", "name"),
    "file_location": ("path", "line", "column"),
    "executable": ("path", "name"),
    "url": ("url", "host"),
    "process": ("pid", "name"),
    "container": ("id", "name"),
    "image": ("id",),
    "pod": ("name", "namespace", "uid", "context", "phase", "ready"),
    "pod_image": ("name",),
    "ec2": ("id", "region", "status", "vpc", "subnet"),
    "rds": ("id", "region", "status", "engine", "vpc"),
    "s3": ("id", "region", "status", "created"),
    "aws_vpc": ("id", "region"),
    "aws_subnet": ("id", "region"),
    "git_commit": ("hash",),
    "command_result": ("exit_code",),
    "collection": ("count",),
    "endpoint": ("port", "host"),
}


class History(InMemoryHistory):
    def __init__(self, mode: str, home: Path):
        self.enabled = mode != "off"
        self.path = home / "shell-history.txt" if mode == "local" else None
        entries: list[str] = []
        if self.path and self.path.is_file() and not self.path.is_symlink():
            with suppress(OSError, UnicodeError), self.path.open(encoding="utf-8") as stream:
                entries = [line for line in stream.read(4096).splitlines() if line in SAFE][-100:]
        super().__init__(entries)

    def append_string(self, string: str) -> None:
        if self.enabled and string in SAFE:
            super().append_string(string)
            del self._loaded_strings[100:]
            del self._storage[:-100]
            try:
                self.persist()
            except OSError:
                self.path = None
                print("History storage unavailable. Using memory only.")

    def persist(self) -> None:
        if not self.path:
            return
        folder = self.path.parent
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if folder.is_symlink() or folder.is_junction():
            raise OSError
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=folder, delete=False) as f:
            f.write("\n".join(self._storage))
        try:
            os.replace(f.name, self.path)
        finally:
            Path(f.name).unlink(missing_ok=True)

    def clear(self) -> None:
        self._storage.clear()
        self._loaded_strings.clear()
        self.persist()


class LocalCompletion(Completer):
    def __init__(self, refs: References):
        self.refs = refs

    def get_completions(
        self, document: Document, complete_event: CompleteEvent
    ) -> Iterable[Completion]:
        prefix = document.get_word_before_cursor(WORD=True)
        words = document.text_before_cursor[: document.cursor_position - len(prefix)].split()
        group = commands()
        choices: set[str] = set()
        if prefix.startswith("@"):
            store = self.refs.store
            if store.path.is_file():
                with suppress(RefError):
                    for row in store.records(128, 0):
                        for alias in row.aliases:
                            choices.add(alias)
                            if prefix.startswith(alias + "."):
                                choices.update(
                                    alias + "." + p for p in PROPS.get(row.resource.kind, ())
                                )
        elif not words:
            choices.update([*group.commands, *BUILTINS, *NATIVE, "ref", ":native", ":ask"])
        elif words == [":native"]:
            choices.update(NATIVE)
        else:
            cmd: click.Command = group
            for word in words[1:] if words[0] in ("ref", "help") else words:
                if isinstance(cmd, click.Group) and word in cmd.commands:
                    cmd = cmd.commands[word]
                else:
                    break
            if isinstance(cmd, click.Group):
                choices.update(cmd.commands)
            for param in cmd.params:
                if isinstance(param, click.Option):
                    choices.update(param.opts)
        for choice in sorted(choices):
            if choice.casefold().startswith(prefix.casefold()) and choice != prefix:
                yield Completion(choice, start_position=-len(prefix))
