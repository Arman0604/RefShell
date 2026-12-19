"""Display the committed tag set for each affected reference."""

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from refshell.core.references import View
from refshell.infrastructure import BLUE, badge, clean, display_value, next_steps


def _chips(tags: list[str]) -> Text:
    chips = Text()
    for tag in tags:
        if chips:
            chips.append(" ")
        chips.append(f" {clean(tag)} ", style="bold #b4efff on #103747")
    return chips or Text("None", style="dim")


def _target(item: View) -> str:
    if item["kind"] == "collection":
        return f"{item['count']} members"
    if item["kind"] == "endpoint" and "protocol" in item:
        return clean(f"{item['protocol']}://{item['host']}:{item['port']}")
    if "line" in item and "path" in item:
        return clean(f"{item['path']}:{item['line']}:{item['column']}")
    if "namespace" in item:
        return clean(f"{item['context']} / {item['namespace']}/{item['name']}")
    if "region" in item and "id" in item:
        return clean(f"{item['region']} / {item['id']}")
    for field in ("path", "url", "name", "hash", "id", "summary", "operation"):
        if item.get(field):
            return clean(item[field])
    return clean(item["resource_id"])


def render_tags(screen: Console, result: View) -> None:
    items = result["items"]
    assert isinstance(items, list)
    reference = clean(result["reference"])
    requested = clean(result["tag"]).split(",")
    order = {name.lower(): i for i, name in enumerate(requested)}
    tags = {tag.lower(): tag for item in items for tag in item["tags"]}
    ordered = sorted(tags.values(), key=lambda name: order.get(name.lower(), len(order)))
    border = box.ROUNDED if clean("\u256d") == "\u256d" else box.ASCII
    summary = Table.grid(expand=True, padding=(0, 3))
    summary.add_column(style=BLUE)
    summary.add_column(ratio=1, overflow="fold")
    summary.add_row("Reference", Text(reference))
    if result["members"]:
        summary.add_row("Members", str(len(items)))
    if result["operation"] == "untag":
        summary.add_row("Untag", Text(", ".join(requested)))
    summary.add_row("Tags", _chips(ordered))
    summary.add_row("Total Tags", str(len(ordered)))
    screen.print(summary)
    screen.print()
    if not items:
        screen.print(
            Panel("This collection is empty. No tags changed.", box=border, border_style=BLUE)
        )
    else:
        headers = ("Index", "Aliases", "Type", "Target", "Status", "Tags")
        table = Table(
            box=border,
            expand=True,
            show_lines=True,
            border_style="#91b1c8",
            header_style="bold white on #142d45",
        )
        for label, ratio in zip(headers, (None, 2, None, 4, None, 2), strict=True):
            table.add_column(label, ratio=ratio, overflow="fold", max_width=None if ratio else 16)
        for i, item in enumerate(items):
            state = clean(item["status"])
            cells = [
                Text(str(i)),
                Text(display_value(item["aliases"])),
                Text(clean(item["kind"])),
                Text(_target(item)),
                badge("Available" if state == "available" else state),
                _chips(sorted(item["tags"], key=lambda name: order.get(name.lower(), len(order)))),
            ]
            if screen.width >= 96:
                table.add_row(*cells)
            else:
                lines = Text()
                for label, cell in zip(headers, cells, strict=True):
                    if lines:
                        lines.append("\n")
                    lines.append(label + "  ", style=BLUE)
                    lines.append_text(cell)
                screen.print(Panel(lines, box=border, border_style=BLUE))
        if screen.width >= 96:
            screen.print(table)
    actions = [f"inspect {reference}"]
    if ordered:
        actions.insert(0, f"find --tag {ordered[0]}")
        if not result["members"] and result["operation"] == "tag":
            actions.append(f"tag {reference} --tag -{tags[requested[-1].lower()]}")
    screen.print()
    next_steps(screen, actions, border)
