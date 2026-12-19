"""Shared terminal layouts for resource commands and their follow-up actions."""

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from refshell.core.references import View
from refshell.infrastructure import BLUE, badge, clean, display_value, next_steps, observation_value


def border() -> box.Box:
    return box.ROUNDED if clean("\u256d") == "\u256d" else box.ASCII


def heading(screen: Console, title: str) -> None:
    screen.print(
        Rule(
            Text(clean(title), style=BLUE),
            align="left",
            style="#519cd6",
            characters="-" if border() is box.ASCII else "\u2500",
        )
    )


def alias(view: View) -> str:
    names = view.get("aliases")
    if not isinstance(names, (tuple, list)) or not names:
        return ""
    return str(next((name for name in names if not name[1:].isdigit()), names[0]))


def details(screen: Console, title: str, data: View) -> None:
    grid = Table.grid(expand=True, padding=(0, 2))
    grid.add_column(style=BLUE, max_width=14 if screen.width < 64 else 22)
    grid.add_column(ratio=1, overflow="fold")
    for key, value in data.items():
        if value is None or value == () or value == {}:
            continue
        label = {
            "resource_id": "Resource ID",
            "kind": "Type",
            "cwd": "Working directory",
            "duration_ms": "Duration",
            "url": "URL",
            "pid": "PID",
            "id": "ID",
            "snapshot_bytes": "Text stored (bytes)",
            "key": "Metadata key",
        }.get(key, key.replace("_", " ").capitalize())
        if key == "argv":
            cell = Text(clean(value))
        elif key in ("status", "state") and len(str(value)) < 20:
            cell = badge("Available" if value == "available" else value)
        elif key == "duration_ms":
            cell = Text(f"{value} ms")
        elif key == "size":
            cell = Text(f"{value} B")
        elif key == "tags" and isinstance(value, (list, tuple)):
            cell = Text()
            for tag in value:
                cell.append(f" {clean(tag)} ", style="bold #b4efff on #103747")
                cell.append(" ")
        elif isinstance(value, dict):
            cell = Text("\n".join(f"{clean(k)}: {display_value(v)}" for k, v in value.items()))
        elif key in ("changes", "rows") and isinstance(value, list):
            cell = Text("\n".join(display_value(v) for v in value) or "None")
        else:
            cell = Text(display_value(value))
        grid.add_row(Text(clean(label)), cell)
    screen.print(
        Panel(
            grid,
            title=Text(clean(title), style=BLUE),
            title_align="left",
            box=border(),
            border_style="#338fc9",
        )
    )


def table(screen: Console, headers: list[str], rows: list[list[Text]]) -> None:
    if not rows:
        screen.print(Panel("No items.", box=border(), border_style=BLUE))
        return
    if screen.width < max(70, sum(max(12, len(h) + 4) for h in headers) + 14):
        for row in rows:
            grid = Table.grid(expand=True, padding=(0, 2))
            grid.add_column(style=BLUE, max_width=15)
            grid.add_column(ratio=1, overflow="fold")
            for label, cell in zip(headers, row, strict=True):
                grid.add_row(Text(clean(label)), cell)
            screen.print(Panel(grid, box=border(), border_style="#338fc9"))
        return
    report = Table(
        box=border(),
        expand=True,
        show_lines=True,
        border_style="#76a3c6",
        header_style="bold #bde5ff on #142d45",
    )
    for label in headers:
        fixed = label in ("Index", "Step", "Status", "Distance", "Type", "Certainty", "Source")
        report.add_column(
            Text(clean(label)),
            max_width=17 if fixed else None,
            ratio=None if fixed else 3 if label in ("Target", "Path", "Command", "Details") else 2,
            overflow="fold",
        )
    for row in rows:
        report.add_row(*row)
    screen.print(report)


def suggest(screen: Console, view: View, reference: str = "", command: str = "") -> None:
    ref = (reference or alias(view)).split(".", 1)[0]
    if not ref or not ref.startswith("@"):
        return
    actions = []
    if command != "inspect":
        actions.append(f"inspect {ref}")
    capabilities = view.get("capabilities")
    if isinstance(capabilities, (list, tuple)):
        for action in ("open", "ls", "logs"):
            if action in capabilities and action != command:
                actions.append(f"{action} {ref}")
    fields = view.get("enrichment_fields")
    if isinstance(fields, (list, tuple)) and fields:
        actions.append(f"enrich {ref} --with {fields[0]}")
    relations = view.get("relations")
    if isinstance(relations, (list, tuple)) and relations:
        actions.append(f"follow {ref} --to {relations[0]}")
    if view.get("operation") == "capture":
        actions.append(f"resolve {ref} --type file")
    if (
        view.get("kind") == "command_result"
        and view.get("operation") != "merge"
        and view.get("output_saved", True)
    ):
        actions.extend([f"show {ref}.stdout", f"show {ref}.stderr"])
    if command == "open":
        actions.append(f"show {ref}")
    tags = view.get("tags")
    if command == "inspect" and isinstance(tags, (tuple, list)) and tags:
        actions.append(f"find --tag {tags[0]}")
    if command == "inspect" and not actions:
        actions.append(f"show {ref}")
    if actions:
        next_steps(screen, actions[:3], border())


def resource(screen: Console, view: View, command: str, reference: str) -> None:
    title = {
        "open": "Open Request",
        "note": "Resource Note",
        "set": "Metadata",
        "unset": "Metadata",
        "get": "Metadata",
        "show": "Reference Details",
        "inspect": "Resource Inspection",
        "resolve": "Resolution",
        "capture": "Capture Result",
        "forget": "Alias Removed",
        "find": "Tag Search",
    }.get(command, "Resource Details")
    ref = reference or alias(view)
    data: View = {"reference": ref} if ref else {}
    data.update(
        {
            k: v
            for k, v in view.items()
            if k not in ("stdout", "stderr", "rows", "enrichments", "resolution")
        }
    )
    details(screen, title, data)
    observations = view.get("enrichments")
    if isinstance(observations, dict) and observations:
        rows = [
            [
                Text(clean(k)),
                observation_value(k, v["value"], full=True),
                Text(clean(v.get("status", ""))),
                Text(clean(v.get("source", ""))),
                Text(clean(v.get("observed_at", ""))),
            ]
            for k, v in observations.items()
        ]
        heading(screen, "Stored Enrichments")
        table(screen, ["Field", "Value", "Status", "Source", "Observed at"], rows)
    for channel in ("stdout", "stderr"):
        if view.get(channel):
            body = "\n".join(clean(line.expandtabs(4)) for line in str(view[channel]).splitlines())
            screen.print(
                Panel(
                    Text(body),
                    title=channel,
                    title_align="left",
                    box=border(),
                    border_style="bright_red" if channel == "stderr" else BLUE,
                )
            )
    if view.get("operation") == "merge_task" and not view.get("output_saved"):
        screen.print(Text("Command output was not saved.", style="dim"))
    if not view.get("rows"):
        suggest(screen, view, ref, command)


def graph_paths(screen: Console, data: View) -> None:
    source, rows = data["source"], data["items"]
    assert isinstance(source, dict) and isinstance(rows, list)
    direction = str(data["direction"])
    arrow = " <- " if direction == "dependents" else " -> "
    details(screen, direction.capitalize(), {"source": source["label"], "paths": len(rows)})
    if rows:
        table(
            screen,
            ["Path", "Distance", "Certainty"],
            [
                [
                    Text(clean(arrow.join(row["path_labels"]))),
                    Text("Direct" if row["direct"] else f"{row['distance']} hops"),
                    badge(row["certainty"]),
                ]
                for row in rows
            ],
        )
    else:
        screen.print("No supported paths in this snapshot. Other dependencies may exist.")
    if data["stale_edges"]:
        screen.print(
            Text(
                f"Excluded {data['stale_edges']} stale links. Run graph discover to refresh.",
                style="yellow",
            )
        )
    if data["coverage_warnings"]:
        details(screen, "Coverage", {"warnings": data["coverage_warnings"]})


def analysis(screen: Console, data: View) -> None:
    if "signals" in data:
        details(
            screen,
            "AI Discovery Preview",
            {
                "status": "Offline review. Nothing sent.",
                "provider": data["provider"],
                "model": data["model"],
                "categories": data["categories"],
                "assessment": data.get("assessment"),
            },
        )
        labels = data["local_summary"]
        if isinstance(labels, list) and labels:
            heading(screen, "Local labels for review only")
            for label in labels:
                screen.print(Text("  - " + clean(label)))
        screen.print("Use ref --json ai discover --preview with the same options to inspect IDs.")
    elif "target" in data:
        details(
            screen,
            "Impact Analysis",
            {
                "operation": data["operation"],
                "target": data["target"],
                "status": "No execution",
                "assessment": data["assessment"],
            },
        )
    else:
        details(
            screen,
            "AI Discovery",
            {
                key: data[key]
                for key in ("provider", "model", "accepted", "saved", "rejected", "assessment")
            },
        )
    if ("signals" in data or not ("nodes" in data or "source" in data)) and data[
        "coverage_warnings"
    ]:
        details(screen, "Coverage", {"warnings": data["coverage_warnings"]})


def request(screen: Console, preview: View, dry: bool) -> None:
    rows = preview["steps"]
    assert isinstance(rows, list)
    details(
        screen,
        "Request Preview" if dry else "Interpreted Request",
        {"cwd": preview["cwd"], "steps": len(rows)},
    )
    table(
        screen,
        ["Step", "Command", "Effect", "Approval"],
        [
            [
                Text(str(i)),
                Text(clean(row["command"])),
                badge(row["effect"]),
                Text("Required" if row["approval_required"] else "Not required"),
            ]
            for i, row in enumerate(rows, 1)
        ],
    )
    if dry:
        screen.print(Text("Preview only. No operations executed.", style=BLUE))


def explanation(screen: Console, title: str, lines: list[str]) -> None:
    screen.print(
        Panel(
            Text("\n".join(clean(line) for line in lines)),
            title=Text(title, style=BLUE),
            title_align="left",
            box=border(),
            border_style="#338fc9",
        )
    )
