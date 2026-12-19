"""Layout for the interactive help screen."""

from textwrap import wrap

from rich.console import Console
from rich.text import Text

BLUE = "bold #55caff"
CLEAR_HELP = "Clear the screen and keep your history and references."

GROUPS = {
    "Session commands": [
        ("help", "Show this guide"),
        ("help COMMAND", "Show options for one command"),
        ("clear", "Clear the screen"),
        ("exit", "Return to your terminal"),
        ("quit", "Same as exit"),
        ("pwd", "Show the current folder"),
        ("cd PATH|@ref", "Change folders"),
        ("mkdir NAME", "Create a folder"),
        (":clear-context", "Forget recent selections"),
        (":clear-history", "Clear command history"),
        (":native CMD", "Run a program directly"),
        ("shell", "Start RefShell from your terminal"),
        ("doctor", "Check settings and installed tools"),
    ],
    "Reference commands": [
        ("pin TARGET --as X", "Save a resource as @X"),
        ("list", "List saved references"),
        ("show REF", "Show a reference or property"),
        ("forget REF", "Remove an alias only"),
        ("open REF", "Open a file, folder or URL"),
        ("ls PATH", "List folder contents"),
        ("run -- CMD", "Run a program using references"),
        ("logs REF", "Read Docker container logs"),
        ("restart REF", "Review a Docker restart"),
    ],
    "Collections, tags and metadata": [
        ("select --type TYPE", "Find resources by type"),
        ("group create X --from REF", "Group collections or tags"),
        ("tag REF TAG", "Add a tag"),
        ("tag REF --tag A,B", "Add several tags at once"),
        ("untag REF TAG", "Remove a tag"),
        ("find --tag TAG", "Find resources by tag"),
        ("note REF TEXT", "Save a note"),
        ("meta set REF K V", "Save a custom field"),
        ("meta get REF K", "Read a custom field"),
        ("meta unset REF K", "Remove a custom field"),
    ],
    "Capture and resolve output": [
        ("capture NAME -- CMD", "Run a command and save output"),
        ("resolve REF", "Find file locations in output"),
    ],
    "Resource navigation": [
        ("follow REF --to X", "Follow a relationship"),
        ("enrich REF --with X", "Refresh resource metadata"),
        ("inspect REF", "Inspect a resource or collection"),
    ],
    "Relationships and project graph": [
        ("graph discover", "Find project relationships"),
        ("graph show", "Show the saved graph"),
        ("dependencies REF", "Show what a resource needs"),
        ("dependents REF", "Show what relies on a resource"),
    ],
    "Merge and execution planning": [
        ("merge CMD1 CMD2", "Plan or run commands together"),
        ("plan show ID", "Check a saved plan and its status"),
        ("apply ID", "Review and approve a saved plan"),
    ],
    "Timeline and history": [
        ("timeline TARGET", "Show recorded changes"),
        ("track TARGET", "Watch for file changes"),
        ("track-status TARGET", "Check tracking coverage"),
        ("privacy inspect TARGET", "Review local tracking data"),
        ("privacy purge TARGET", "Review and delete tracked history"),
    ],
    "AI features": [
        ("ai discover", "Look for project relationships"),
        ("ai impact CMD", "Estimate Docker stop or restart impact"),
        ("ask TEXT", "Interpret a plain English request"),
        (":ask TEXT", "Force plain English interpretation"),
    ],
}


def _column(width: int, start: int, end: int) -> list[Text]:
    lines: list[Text] = []

    def line(value: str, style: str = "") -> None:
        lines.extend(Text(part, style=style) for part in wrap(value, width) or [""])

    def heading(title: str, major: bool = False) -> None:
        if lines:
            line("")
        line(title, "bold")
        line(("=" if major else "-") * min(width, len(title)))

    def rows(entries: list[tuple[str, str]]) -> None:
        pad = max(len(label) for label, _ in entries) + 2
        for label, role in entries:
            if width - pad < 22:
                line(label, BLUE)
                for part in wrap(role, max(1, width - 2)):
                    line("  " + part)
            else:
                parts = wrap(role, width - pad)
                lines.append(Text.assemble((label.ljust(pad), BLUE), parts[0]))
                lines.extend(Text(" " * pad + part) for part in parts[1:])

    if start == 1:
        heading("RefShell Help", True)
        line("Save and reuse files, folders, URLs, containers, processes and command output.")
        line("Run ref shell to start. At ref>, enter commands without the ref prefix.", BLUE)
        heading("Terminal usage")
        line("ref [OPTIONS] COMMAND [ARGS]...   |   ref COMMAND --help", BLUE)
        rows(
            [
                ("--json", "Return one JSON response"),
                ("--debug", "Show safe error details"),
                ("--version", "Show the installed version"),
                ("-h, --help", "Show this guide"),
            ]
        )
        heading("Basic idea")
        for idea in (
            "Save something once as a reference",
            "Reuse it later with a short name",
            "Follow relationships between resources",
            "Enrich results with more information",
            "Let AI agents simplify your terminal workflows, understand your "
            "requests, and help you execute commands intelligently.",
        ):
            indent = "  " if width > 2 else ""
            for part in wrap("- " + idea, width, subsequent_indent=indent):
                lines.append(Text(part))
        heading("Reference notation")
        rows(
            [
                ("@name", "Saved reference"),
                ("@1", "Stable numeric alias"),
                ("@group[0]", "First item in a collection"),
                ("#tag", "Current resources with this tag"),
            ]
        )
        heading("Quick start")
        for step, example in [
            ("1. Save this folder", "pin . --as project"),
            ("2. List saved references", "list"),
            ("3. Inspect the folder", "inspect @project"),
            ("4. Ask in plain English", 'ask "project changes 2h"'),
        ]:
            line(step)
            line("   " + example, BLUE)
        heading("Main command groups", True)

    for number, (name, entries) in enumerate(GROUPS.items(), 1):
        if not start <= number <= end:
            continue
        heading(f"{number}) {name}")
        rows(entries)
        if number == 2:
            line("Examples", "bold")
            line("  open @project", BLUE)
            line("  select --type container", BLUE)
        if number == 4:
            line("Examples", "bold")
            line("  capture @test -- npm test", BLUE)
            line("  resolve @test --type file --save @failedFiles", BLUE)
            line("  inspect @failedFiles", BLUE)
    if end == len(GROUPS):
        heading("Tips", True)
        line("- Try help pin or help graph show for details.")
        line("- Ask in English, e.g. show changes for the last hour.")
        line("- Press Tab to complete commands and aliases.")
        line("- Quote paths with spaces and each command in merge.")
        line("- Use your terminal for pipes and redirection.")
    return lines


def help_text(width: int) -> Text:
    """Read down the left column first. Stack sections in smaller windows."""
    if width < 120:
        return Text("\n").join(_column(width, 1, len(GROUPS)))
    size = (width - 4) // 2
    left = _column(size, 1, 2)
    right = _column(size, 3, len(GROUPS))
    result = []
    for i in range(max(len(left), len(right))):
        row = left[i] if i < len(left) else Text()
        if i < len(right) and right[i]:
            row.append(" " * (size + 4 - row.cell_len))
            row.append_text(right[i])
        result.append(row)
    return Text("\n").join(result)


def print_help(plain: bool) -> None:
    screen = Console(highlight=False, markup=False, emoji=False)
    guide = help_text(max(1, screen.width) if screen.is_terminal else 80)
    screen.print(guide.plain if plain else guide)
