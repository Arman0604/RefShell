"""Render verified follow results without performing additional lookups."""

from rich import box
from rich.console import Console
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from refshell.core.references import View
from refshell.infrastructure import BLUE, badge, clean, display_value


def _target(item: View) -> Text:
    name = item.get("path") or item.get("name") or item.get("id") or item["resource_id"]
    if item.get("change"):
        previous = item.get("previous_path")
        name = f"{item['change']} {str(previous) + ' -> ' if previous else ''}{name}"
    if "pid" in item:
        name = f"{name} (PID {item['pid']})"
    target = Text(clean(name))
    if item.get("id") and item["id"] != name:
        target.append("\n" + clean(item["id"]), style="dim")
    if item.get("tags"):
        target.append("\nTags: " + display_value(item["tags"]), style="bright_green")
    if item.get("error"):
        target.append("\n" + clean(item["error"]), style="bright_red")
    return target


def render_follow(screen: Console, view: View, source: str, save: str | None) -> None:
    items, mapping = view["items"], view["mapping"]
    assert isinstance(items, list) and isinstance(mapping, list)
    collection = view.get("collection")
    saved = "@" + save.removeprefix("@") if save and (collection or items) else None
    narrow = screen.width < 72
    unicode = clean("\u256d\u2500") == "\u256d\u2500"
    screen.print(
        Rule(
            Text(" Follow Result ", style="bold white on #225a99"),
            align="left",
            style=BLUE,
            characters="\u2500" if unicode else "-",
        )
    )
    summary = Table.grid(padding=(0, 3), expand=True)
    summary.add_column(style=BLUE)
    summary.add_column(ratio=1, overflow="fold")
    summary.add_row("Source:", Text(clean(source)))
    summary.add_row("Relationship:", Text(clean(view["relation"])))
    summary.add_row("Matches:", str(len(items)))
    if saved:
        summary.add_row("Saved As:", Text(saved + (" (collection)" if collection else "")))
    if not view["complete"]:
        summary.add_row("Coverage:", Text("Partial", style="bold yellow"))
    screen.print()
    screen.print(summary)
    screen.print()

    table = Table(
        box=box.ROUNDED if unicode else box.ASCII,
        border_style="#419eea",
        header_style="bold white on #162c42",
        expand=True,
        show_lines=True,
    )
    table.add_column("Result", max_width=15 if narrow else 24, overflow="fold")
    if not narrow:
        table.add_column("Type")
    table.add_column("Target", ratio=1, overflow="fold")
    if not narrow:
        table.add_column("Status", max_width=16)
    refs = []
    for index, item in enumerate(items):
        ref = (f"{saved}[{index}]" if collection else saved) if saved else item["aliases"][0]
        refs.append(ref)
        target = _target(item)
        status = clean(item["status"])
        state = badge("Available" if status == "available" else status)
        kind = clean(item["kind"])
        if narrow:
            result = Text(ref)
            result.append("\n" + kind, style=BLUE)
            target.append("\n")
            target.append_text(state)
            table.add_row(result, target)
        else:
            table.add_row(Text(ref), Text(kind), target, state)
    if items:
        screen.print(table)
    else:
        screen.print("No verified matches.")
    if len(mapping) > 1 or not view["complete"]:
        screen.print(Text("Mapping", style=BLUE))
        by_id = {item["resource_id"]: ref for item, ref in zip(items, refs, strict=True)}
        for edge in mapping:
            origin = display_value(edge["input_aliases"] or edge["input_id"])
            matches = ", ".join(by_id[rid] for rid in edge["output_ids"])
            line = Text(f"{origin} -> {matches or '(none)'}")
            issue = edge.get("error") or ", ".join(edge.get("warnings", []))
            if issue:
                line.append("  " + clean(issue), style="bold yellow")
            screen.print(line)
    if not saved and not refs:
        return
    alias = saved or refs[0]
    actions = [f"inspect {alias}"]
    if collection and refs:
        actions.append(f"inspect {refs[0]}")
    elif len(items) == 1 and not items[0].get("error"):
        item = items[0]
        for field in ("path", "id", "pid"):
            if field in item:
                actions.append(f"show {alias}.{field}")
                break
        if item["kind"] == "git_repo":
            actions.append(f"dependencies {alias} (if in the project graph)")
    screen.print()
    separator = "  |  " if len("  |  ".join(actions)) + 6 <= screen.width else "\n      "
    screen.print(Text.assemble(("Next: ", BLUE), separator.join(actions)))
