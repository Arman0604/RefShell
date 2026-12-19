"""Terminal output for Git and Docker enrichment results."""

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from refshell.core.references import View
from refshell.infrastructure import BLUE, badge, clean, display_value, next_steps, observation_value


def _value(item: View, field: str) -> Text:
    observations = item.get("enrichments")
    if item.get("error") or not isinstance(observations, dict) or field not in observations:
        return Text("Not updated", style="dim")
    return observation_value(field, observations[field]["value"])


def _cells(item: View, index: int, fields: list[str]) -> list[Text]:
    target = item.get("path") or item.get("name") or item.get("id") or item["resource_id"]
    if "line" in item:
        target = f"{target}:{item['line']}:{item['column']}"
    status = clean(item["status"])
    state = badge("Available" if status == "available" else status)
    if item.get("error"):
        state.append("\n" + clean(item["error"]), style="bright_red")
    return [
        Text(str(index)),
        Text(display_value(item["aliases"])),
        Text(clean(item["kind"])),
        Text(clean(target)),
        state,
        *(_value(item, field) for field in fields),
    ]


def render_enrich(screen: Console, view: View, reference: str) -> None:
    fields, items, updated = view["fields"], view["items"], view["updated"]
    assert isinstance(fields, list) and isinstance(items, list) and isinstance(updated, int)
    border = box.ROUNDED if clean("\u256d") == "\u256d" else box.ASCII
    count = len(items)
    status = "Updated"
    if not count:
        status = "No items"
    elif not updated:
        status = "Failed"
    elif updated != count:
        status = "Partial"
    summary = Table.grid(expand=True, padding=(0, 2))
    summary.add_column(style=BLUE)
    summary.add_column(ratio=1, overflow="fold")
    summary.add_row("Reference", Text(clean(reference)))
    summary.add_row("Enrichments", Text(display_value(fields)))
    summary.add_row("Status", badge(status))
    total = f"{count} item" + ("" if count == 1 else "s")
    if updated != count:
        total += f" ({updated} updated)"
    summary.add_row("Data", total)
    screen.print(summary)
    screen.print()
    headers = ["Index", "Aliases", "Type", "Target", "Status", *fields]
    if not items:
        screen.print(
            Panel(
                "This collection is empty. No resources were updated.",
                box=border,
                border_style=BLUE,
            )
        )
    elif screen.width >= 76 + sum(max(18, len(field) + 4) for field in fields):
        table = Table(
            box=border,
            expand=True,
            show_lines=True,
            border_style="#91b1c8",
            header_style="bold white on #142d45",
        )
        for header in headers:
            if header in ("Index", "Type", "Status"):
                table.add_column(header, max_width=16, overflow="fold")
            else:
                table.add_column(header, ratio=2 if header == "Target" else 1, overflow="fold")
        for index, item in enumerate(items):
            table.add_row(*_cells(item, index, fields))
        screen.print(table)
    else:
        for index, item in enumerate(items):
            lines = Text()
            for label, cell in zip(headers, _cells(item, index, fields), strict=True):
                if lines:
                    lines.append("\n")
                lines.append(label + "  ", style=BLUE)
                lines.append_text(cell)
            screen.print(Panel(lines, box=border, border_style="#419eea"))
    actions = [f"inspect {reference}"]
    if items and "collection" not in view and not items[0].get("error"):
        item = items[0]
        if "open" in item["capabilities"]:
            actions.append(f"open {reference}")
        if item["relations"]:
            actions.append(f"follow {reference} --to {item['relations'][0]}")
    screen.print()
    next_steps(screen, actions, border)
