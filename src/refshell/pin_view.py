"""Confirmation for a successful pin, using only the returned resource view."""

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from refshell.core.references import View
from refshell.infrastructure import BLUE, badge, clean, display_value, next_steps


def _observations(data: object, bullet: str) -> str:
    if not isinstance(data, dict) or not data:
        return "Not collected"
    lines = []
    for field, observation in data.items():
        value = observation["value"]
        if field == "git.status" and isinstance(value, dict):
            value = value.get("state", value)
        elif field == "git.lastCommit" and isinstance(value, dict):
            value = f"{value['hash']}  {value['timestamp']}"
        shown = "none" if value is None else display_value(value)
        lines.append(f"{bullet} {clean(field)}: {shown}")
    return "\n".join(lines)


def render_pin(screen: Console, view: View, name: str | None) -> None:
    aliases = view["aliases"]
    assert isinstance(aliases, (tuple, list))
    alias = "@" + name.removeprefix("@") if name else aliases[0]
    kind = str(view["kind"])
    titles = {
        "url": "URL",
        "git_repo": "Git repository",
        "git_commit": "Git commit",
        "git_file": "Git file",
        "container": "Docker container",
        "image": "Docker image",
        "pod": "Kubernetes pod",
        "ec2": "EC2 instance",
        "rds": "RDS database",
        "s3": "S3 bucket",
        "aws_vpc": "AWS VPC",
        "aws_subnet": "AWS subnet",
    }
    label = titles.get(kind, kind.replace("_", " "))
    title = label[:1].upper() + label[1:]
    icons = clean("\u2713\u256d\u2022") == "\u2713\u256d\u2022"
    border = box.ROUNDED if icons else box.ASCII
    check = "\u2713 " if icons else ""
    headline = Text(check + "Resource Saved", style="bold #37e586")
    headline.append(f"\nThe {label} has been saved as a reusable reference.", style="default")
    screen.print(Panel(headline, box=border, border_style="#36cbb4"))
    screen.print()
    table = Table(
        show_header=False,
        show_lines=True,
        expand=True,
        box=border,
        border_style="#268bc0",
        padding=(0, 1),
    )
    table.add_column(style=BLUE, max_width=13 if screen.width < 60 else 20)
    table.add_column(ratio=1, overflow="fold")
    symbols = {
        "Reference": "@",
        "Other aliases": "+",
        "Resource ID": "\u2261",
        "Type": "\u25c7",
        "Tags": "#",
        "Capabilities": "\u229e",
        "Relations": "\u2194",
        "Enrichments": "\u21af",
        "Path": "\u25a4",
        "Size": "\u25a5",
        "Modified At": "\u25f7",
        "Status": "\u25c9",
    }

    def row(field: str, value: Text) -> None:
        heading = Text()
        if icons and screen.width >= 60:
            heading.append(clean(symbols.get(field, "\u2022")) + "  ", style="white")
        heading.append(field, style=BLUE)
        table.add_row(heading, value)

    capabilities = view["capabilities"]
    fields = view["enrichment_fields"]
    assert isinstance(capabilities, (list, tuple)) and isinstance(fields, (list, tuple))
    row("Reference", Text(alias, style="bold"))
    others = [a for a in aliases if a.lower() != alias.lower()]
    if others:
        row("Other aliases", Text(display_value(others)))
    row("Resource ID", Text(clean(view["resource_id"])))
    row("Type", Text(clean(title)))
    row("Tags", Text(display_value(view["tags"])))
    row("Capabilities", Text(display_value(capabilities)))
    row("Relations", Text(display_value(view["relations"])))
    if fields or view.get("enrichments"):
        row("Enrichments", Text(_observations(view.get("enrichments"), "\u2022" if icons else "-")))
    labels = {"id": "ID", "uid": "UID", "url": "URL", "vpc": "VPC", "image_id": "Image ID"}
    for key, value in view.items():
        if (
            key
            in {
                "aliases",
                "kind",
                "resource_id",
                "tags",
                "capabilities",
                "relations",
                "enrichment_fields",
                "enrichments",
                "status",
            }
            or value is None
            or value in ((), {})
        ):
            continue
        field = labels.get(key, key.replace("_", " ").title())
        if key == "size":
            value = f"{value} B"
        row(clean(field), Text(display_value(value)))
    status = clean(view["status"])
    row("Status", badge("Available", prefix=check) if status == "available" else badge(status))
    screen.print(table)
    screen.print()
    actions = []
    if "open" in capabilities:
        actions.append(f"open {alias}")
    actions.append(f"inspect {alias}")
    if fields:
        actions.append(f"enrich {alias} --with {fields[0]}")
    elif "ls" in capabilities:
        actions.append(f"ls {alias}")
    elif "logs" in capabilities:
        actions.append(f"logs {alias}")
    next_steps(screen, actions, border)
