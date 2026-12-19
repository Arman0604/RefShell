"""Render completed merges from their journal and transient command labels."""

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from refshell import plan_text
from refshell.core.privacy import redact
from refshell.core.references import View
from refshell.execution.plans import CommandSpec
from refshell.infrastructure import BLUE, badge, clean, display_value, next_steps


def _status(value: object) -> Text:
    if value == "succeeded":
        return Text(" Succeeded ", style="bold white on #24588b")
    if value in ("timeout", "interrupted"):
        return Text(f" {str(value).capitalize()} ", style="bold white on #943648")
    return badge(clean(value).capitalize())


def _preview(title: str, lines: list[str], height: int, border: box.Box, error: bool) -> Table:
    body = Text(overflow="ellipsis", no_wrap=True)
    for index, line in enumerate(lines[:7]):
        if index:
            body.append("\n")
        body.append(clean(line[:512].expandtabs(4)) + ("..." if len(line) > 512 else ""))
    if len(lines) > 7:
        body.append(f"\n... {len(lines) - 7} more lines", style="dim")
    if not lines:
        body.append("No output", style="dim")
    body.append("\n " * (height - max(1, min(8, len(lines)))))
    card = Table(
        box=border,
        expand=True,
        border_style="#99afc5",
        header_style="bold bright_red" if error else BLUE,
    )
    card.add_column(Text(title), no_wrap=True, overflow="ellipsis")
    card.add_row(body)
    return card


def render_merge(screen: Console, result: View, tasks: tuple[CommandSpec, ...]) -> None:
    items, aliases = result["items"], result["aliases"]
    assert isinstance(items, list) and isinstance(aliases, (tuple, list))
    saved = next((a for a in aliases if not a[1:].isdigit()), aliases[0])
    unicode = clean("\u256d\u2500") == "\u256d\u2500"
    border = box.ROUNDED if unicode else box.ASCII
    narrow = screen.width < 76

    def heading(title: str) -> None:
        screen.print()
        screen.print(
            Rule(
                Text(title, style=BLUE),
                align="left",
                style="#91bcdf",
                characters="\u2500" if unicode else "-",
            )
        )

    heading("Merge Result")
    summary = Text()
    for label, value in (
        ("Mode", Text(clean(result["mode"]).capitalize())),
        ("Commands", Text(str(len(items)))),
        ("Status", _status(result["status"])),
        ("Saved as", Text(saved)),
    ):
        if summary:
            summary.append("\n" if narrow else "  |  ", style="dim")
        summary.append(label + ": ", style=BLUE)
        summary.append_text(value)
    screen.print(Panel(summary, box=border, border_style="#99afc5"))
    screen.print(Text.assemble(("Aliases: ", BLUE), display_value(aliases)))
    if result.get("warning"):
        screen.print(Text(clean(result["warning"]), style="bold yellow"))

    heading("Command Results")
    table = Table(
        box=border,
        expand=True,
        show_lines=True,
        border_style="#99afc5",
        header_style="bold #9ad9ff on #102032",
    )
    table.add_column("Step")
    table.add_column("Command", ratio=1, overflow="fold")
    if not narrow:
        table.add_column("Duration")
        table.add_column("Exit")
    table.add_column("Status")
    if not narrow:
        table.add_column("Saved Ref")
    commands = []
    refs = []
    for i, item in enumerate(items):
        name = plan_text.command_step(tasks[i])[0] if i < len(tasks) else item["label"]
        command = clean(redact(name))
        commands.append(command)
        ref = item["aliases"][0]
        refs.append(ref)
        duration = "--" if item["status"] == "skipped" else f"{item['duration_ms']} ms"
        code = "--" if item["exit_code"] is None else str(item["exit_code"])
        status = _status(item["status"])
        if item["truncated"]:
            status.append("\nTruncated", style="yellow")
        if narrow:
            status.append("\nExit: " + code, style="default")
            table.add_row(str(i + 1), Text(f"{command}\n{duration}  {ref}"), status)
        else:
            table.add_row(str(i + 1), Text(command), duration, code, status, ref)
    screen.print(table)

    if not any(item["stdout"] or item["stderr"] for item in items):
        screen.print(Text("No command output.", style="dim"))
    for channel, label in (("stdout", "Output"), ("stderr", "Error")):
        indexes = [i for i, item in enumerate(items) if item[channel]]
        if not indexes:
            continue
        heading(f"{label} Preview ({channel})")
        if channel == "stdout":
            indexes = list(range(len(items)))
        columns = 2 if screen.width >= 88 and len(indexes) > 1 else 1
        grid = Table.grid(expand=True, padding=(0, 2))
        for _ in range(columns):
            grid.add_column(ratio=1)
        for start in range(0, len(indexes), columns):
            pair = indexes[start : start + columns]
            previews = [items[i][channel].splitlines() for i in pair]
            height = max(1, min(8, max(map(len, previews))))
            cards = [
                _preview(f"{refs[i]}  ({commands[i]})", lines, height, border, channel == "stderr")
                for i, lines in zip(pair, previews, strict=True)
            ]
            grid.add_row(*cards)
        screen.print(grid)
    screen.print()
    screen.print(Text.assemble(("Working directory: ", BLUE), clean(result["cwd"])))
    screen.print(Text.assemble(("Total duration: ", BLUE), f"{result['duration_ms']} ms"))
    screen.print(
        Text(
            "Output saved with each command."
            if result["output_saved"]
            else "Output was not saved. Use --save-output to keep it on future runs.",
            style="dim",
        )
    )
    actions = [f"inspect {saved}", *(f"inspect {ref}" for ref in refs[:2])]
    next_steps(screen, actions, border)
