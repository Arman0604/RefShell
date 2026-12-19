"""Run tokenized user commands through the installed CLI or native launcher."""

from functools import cache
from pathlib import Path

import click
from typer.main import get_command

from refshell import cli, result_view
from refshell.adapters import filesystem as fs
from refshell.adapters import launch
from refshell.console import Output
from refshell.core import operations
from refshell.core.models import Local, Reference, RefError
from refshell.core.references import PartialResult, References, View
from refshell.execution import plans, runner
from refshell.interactive.session import Remembered, State


@cache
def commands() -> click.Group:
    group = get_command(cli.app)
    assert isinstance(group, click.Group)
    return group


def validate_shape(argv: list[str]) -> None:
    if argv in (["--version"], ["--help"]):
        return
    if not argv or argv[0] not in commands().commands or argv[0] == "shell":
        raise RefError("unknown_command", "Use help for registered commands.")
    cmd = commands().commands[argv[0]]
    args = argv[1:]
    if isinstance(cmd, click.Group) and args and not args[0].startswith("-"):
        if args[0] not in cmd.commands:
            raise RefError("invalid_arguments", "Unknown subcommand. Use " + argv[0] + " --help.")
        cmd, args = cmd.commands[args[0]], args[1:]
    if any(arg in ("--help", "-h") for arg in args):
        return
    try:
        with cmd.make_context(argv[0], args.copy()):
            pass
    except click.ClickException:
        raise RefError("invalid_arguments", "Check syntax with " + argv[0] + " --help.") from None


def remember(state: State, view: View) -> None:
    result = view.get("collection") or view
    if isinstance(result, dict) and result.get("aliases") and result.get("resource_id"):
        aliases = result["aliases"]
        alias = next((a for a in aliases if not a[1:].isdigit()), aliases[0])
        state.remember(Remembered(alias, str(result["resource_id"]), str(result["kind"])))


class Display(Output):
    def __init__(self, state: State):
        super().__init__(plain=state.plain)
        self.state = state

    def merge_result(
        self, code: int, result: View, tasks: tuple[plans.CommandSpec, ...] = ()
    ) -> None:
        remember(self.state, result)
        super().merge_result(code, result, tasks)

    def pinned(self, view: View, name: str | None) -> None:
        remember(self.state, view)
        super().pinned(view, name)

    def resource(
        self,
        view: View,
        *,
        stream: bool = False,
        selection: str | None = None,
        follow: tuple[str, str | None] | None = None,
        enriched: str | None = None,
    ) -> None:
        remember(self.state, view)
        super().resource(view, stream=stream, selection=selection, follow=follow, enriched=enriched)

    def rows(
        self,
        items: list[View],
        collection: View | None = None,
        *,
        offset: int = 0,
        selection: str | None = None,
        dry_run: bool = False,
    ) -> None:
        if collection:
            remember(self.state, collection)
        super().rows(items, collection, offset=offset, selection=selection, dry_run=dry_run)


def direct(argv: list[str], state: State, refs: References) -> int:
    validate_shape(argv)
    if argv[0] in ("capture", "run") and "--" in argv and argv.index("--") + 1 < len(argv):
        check_program(argv[argv.index("--") + 1 :], refs)
    return cli.invoke(argv, Display(state), commands())


def check_program(argv: list[str], refs: References) -> None:
    name = argv[0]
    if name.startswith("@") and not name.startswith("@@"):
        item = refs.store.lookup(Reference.parse(name)).resource
        if not isinstance(item, Local) or item.kind != "executable":
            raise RefError("invalid_tool", "Choose a pinned executable.")
        name = item.path
    exe = Path(name).stem.lower()
    if (
        exe
        in {
            "bash",
            "sh",
            "zsh",
            "fish",
            "cmd",
            "powershell",
            "pwsh",
            "wsl",
            "vim",
            "vi",
            "nano",
            "ssh",
            "telnet",
            "less",
            "more",
            "top",
            "htop",
            "ref",
        }
        or (len(argv) == 1 and exe in {"python", "python3", "py", "node", "sqlite3", "irb"})
        or any(s in {"-i", "-it", "-ti", "--interactive", "--tty"} for s in argv[1:])
    ):
        raise RefError(
            "interactive_command",
            "Use the original terminal for shells and interactive programs.",
            5,
        )


def native(argv: list[str], state: State, refs: References) -> int:
    check_program(argv, refs)
    if argv[0] in ("ls", "mkdir"):
        spec = plans.command_spec(refs, argv, Path(state.cwd.path), 60, "cli")
        plans.validate(refs, spec, state.cwd)
        try:
            data = runner._builtin(spec)
        except OSError:
            raise RefError(
                "directory_error", "Check the folder, permissions and existing names.", 4
            ) from None
        if screen := Output(plain=state.plain).screen():
            if argv[0] == "mkdir":
                result_view.details(screen, "Folder Created", {"path": spec.argv[1]})
            else:
                result_view.explanation(
                    screen, "Folder Contents", data.decode().splitlines() or ["No items."]
                )
            return 0
        result = launch.Result(0, data.decode(), "", False)
    elif argv[0] == "code" and len(argv) == 2 and not argv[1].startswith("-"):
        target = fs.local(Path(refs.expand(argv[1])))
        launch.open_editor(target, "code")
        if screen := Output(plain=state.plain).screen():
            result_view.details(
                screen, "Open Request", {"path": target.path, "status": "Editor launch requested."}
            )
        else:
            print("Editor launch requested.")
        return 0
    else:
        try:
            result = operations.run(refs, argv, 60)
        except RefError as exc:
            if exc.code == "missing_tool":
                tool = {"git": "Git", "docker": "Docker", "code": "VS Code CLI"}.get(
                    argv[0], "Program"
                )
                raise RefError(
                    "missing_tool", f"{tool} unavailable. Check PATH or run doctor.", 4
                ) from None
            raise
    Output().child(result)
    return result.exit_code


def dispatch(line: str, state: State, refs: References) -> int:
    token = fs.session_directory.set(Path(state.cwd.path))
    try:
        from refshell.interactive.router import route

        decision = route(line)
        if decision.kind == "refshell":
            return direct(list(decision.argv), state, refs)
        if decision.kind == "native":
            return native(list(decision.argv), state, refs)
        if decision.kind == "session_builtin" and line.split()[0] == "help":
            names = line.split()[1:]
            command: click.Command = commands()
            for name in names:
                if not isinstance(command, click.Group) or name not in command.commands:
                    raise RefError("invalid_command", "Use help COMMAND or help GROUP COMMAND.")
                command = command.commands[name]
            return cli.invoke([*names, "--help"], Display(state), commands())
        if decision.kind == "unsupported":
            raise RefError("shell_syntax", decision.reason)
        if decision.kind == "natural_language" or (
            decision.kind == "ambiguous" and not decision.candidates
        ):
            from refshell.interactive.intent import ask

            request = line.split(maxsplit=1)[1] if line.split()[0] == ":ask" else line
            return ask(request, state, refs, Output(plain=state.plain), False)
        raise RefError("invalid_command", decision.reason or "Use ref ask for this request.")
    except PartialResult as exc:
        Output(plain=state.plain).partial(exc)
        return exc.status
    except click.Abort:
        raise KeyboardInterrupt from None
    except click.ClickException:
        raise RefError("invalid_arguments", "Check syntax with help COMMAND.") from None
    finally:
        fs.session_directory.reset(token)
