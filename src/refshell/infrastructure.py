"""Terminal-only views of adapter data. Rendering never queries a provider."""

import json
import sys
from collections import Counter

from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from refshell.core.references import View

TITLES = {
    "container": "Docker containers",
    "image": "Docker images",
    "compose_service": "Docker Compose services",
    "pod": "Kubernetes pods",
    "pod_image": "Kubernetes pod images",
    "ec2": "AWS EC2 instances",
    "rds": "AWS RDS databases",
    "s3": "AWS S3 buckets",
    "aws_vpc": "AWS VPCs",
    "aws_subnet": "AWS subnets",
}
BLUE = "bold #49abff"


def clean(value: object) -> str:
    text = "".join(c if c.isprintable() else "?" for c in str(value))
    encoding = sys.stdout.encoding or "utf-8"
    return text.encode(encoding, errors="backslashreplace").decode(encoding)


def badge(value: object, *, prefix: str = "") -> Text:
    label = clean(value)
    color = "#25415e"
    if label.lower() in {"updated", "running", "available", "true", "succeeded"}:
        color = "#126044"
    elif label.lower() in {"stale", "failed", "dead", "blocked", "unavailable", "false"}:
        color = "#943648"
    elif label.lower() in {"partial", "pending", "stopped", "exited", "restarting", "paused"}:
        color = "#805211"
    return Text(f" {prefix}{label} ", style=f"bold white on {color}")


def display_value(value: object) -> str:
    if isinstance(value, (tuple, list)):
        return ", ".join(display_value(v) for v in value) or "None"
    if isinstance(value, dict):
        if {"host", "host_port", "container_port", "protocol"} <= value.keys():
            return clean(
                f"{value['host']}:{value['host_port']} -> "
                f"{value['container_port']}/{value['protocol']}"
            )
        return clean(json.dumps(value, ensure_ascii=False, default=str))
    return clean(value)


def observation_value(field: str, value: object, *, full: bool = False) -> Text:
    if field == "git.lastCommit":
        if value is None:
            return Text("-- (no commit found)", style="dim italic")
        if not isinstance(value, dict):
            return Text(display_value(value))
        commit = clean(value["hash"])
        return Text((commit if full else commit[:12]) + "\n" + clean(value["timestamp"]))
    if field == "git.status" and isinstance(value, dict):
        state = value["state"]
        label = clean(state).replace("_", " ").capitalize()
        changes = [key for key in ("staged", "unstaged") if value.get(key)]
        if changes:
            label += " (" + ", ".join(changes) + ")"
        result = Text()
        if state != "outside_repository" and clean("\u2713") == "\u2713":
            result.append("\u2713 ", style="bright_green")
        result.append(label)
        if full and "index" in value and "worktree" in value:
            result.append(
                "\nIndex: "
                + clean(value["index"].strip() or "-")
                + "  Worktree: "
                + clean(value["worktree"].strip() or "-"),
                style="dim",
            )
        return result
    if field == "docker.image" and isinstance(value, dict):
        return Text(clean(value["name"]) + "\n" + clean(value["id"]))
    if field == "docker.ports" and isinstance(value, list):
        return Text("\n".join(display_value(port) for port in value) or "No published ports")
    if field == "docker.status":
        return badge(value)
    return Text(display_value(value))


def _fields(data: View) -> Table:
    fields = Table.grid(padding=(0, 2), expand=True)
    fields.add_column(style=BLUE, max_width=18)
    fields.add_column(ratio=1, overflow="fold")
    for key, value in data.items():
        if value is None or value == () or value == {}:
            continue
        label = {
            "id": "ID",
            "uid": "UID",
            "vpc": "VPC",
            "image_id": "Image ID",
            "resource_id": "Resource ID",
            "argv": "Command",
        }.get(key, key.replace("_", " ").capitalize())
        if key in {"ready", "status"}:
            cell = badge(value)
        elif key == "enrichments" and isinstance(value, dict):
            cell = Text()
            for field, entry in value.items():
                if cell:
                    cell.append("\n")
                cell.append(clean(field) + "  ", style=BLUE)
                cell.append_text(observation_value(field, entry["value"], full=True))
                cell.append(
                    "\n"
                    + clean(entry["source"])
                    + " / "
                    + clean(entry["status"])
                    + " / "
                    + clean(entry["observed_at"]),
                    style="dim",
                )
        elif key == "argv":
            cell = Text(clean(value))
        else:
            cell = Text(display_value(value))
        fields.add_row(Text(clean(label)), cell)
    return fields


def render(
    screen: Console,
    kind: str,
    items: list[View],
    *,
    offset: int = 0,
    inspect: bool = False,
    dry_run: bool = False,
) -> None:
    border = box.ROUNDED if clean("\u256d") == "\u256d" else box.ASCII
    restart = kind == "container" and any("argv" in row for row in items)
    title = "Docker restart" if restart else TITLES[kind]
    if inspect:
        title = {
            "container": "Docker container",
            "image": "Docker image",
            "compose_service": "Docker Compose service",
            "pod": "Kubernetes pod",
            "pod_image": "Kubernetes pod image",
            "ec2": "AWS EC2 instance",
            "s3": "AWS S3 bucket",
            "rds": "AWS RDS database",
            "aws_vpc": "AWS VPC",
            "aws_subnet": "AWS subnet",
        }[kind]
    summary = Text(title, style=BLUE)
    if not inspect:
        summary.append(f"    {len(items)} total", style="bold white")
    if dry_run:
        summary.append("    Dry run - nothing restarted", style="bold yellow")
    counts = Counter(clean(i["status"]) for i in items if "status" in i)
    info = Text()
    for state, count in counts.items():
        info.append_text(badge(state))
        info.append(f" {count}   ")
    if not items:
        info.append("No matching resources.")
    if inspect:
        row = items[0]
        summary.append(
            "    " + display_value(row.get("name") or row.get("id") or ""), style="white"
        )
        if "status" in row:
            summary.append("  ")
            summary.append_text(badge(row["status"]))
        screen.print(Panel(summary, box=border, border_style=BLUE))
        secondary = {
            "resource_id",
            "aliases",
            "tags",
            "note",
            "metadata",
            "capabilities",
            "relations",
            "enrichment_fields",
            "enrichments",
        }
        for name, metadata in (("Details", False), ("RefShell reference", True)):
            data = {
                k: v
                for k, v in row.items()
                if k not in {"kind", "status"}
                and (k in secondary) == metadata
                and v is not None
                and v != ()
                and v != {}
            }
            if data:
                screen.print(
                    Panel(
                        _fields(data), title=name, title_align="left", box=border, border_style=BLUE
                    )
                )
        return
    screen.print(Panel(Group(summary, info) if info else summary, box=border, border_style=BLUE))
    if not items:
        return
    slim = screen.width < 76
    table = Table(
        box=border,
        expand=True,
        show_lines=True,
        border_style="#5085a8",
        header_style="bold #bde5ff on #1c354e",
    )
    table.add_column("#", style=BLUE)
    table.add_column("Resource", ratio=3, overflow="fold")
    if not slim:
        table.add_column("Details", ratio=5, overflow="fold")
        table.add_column("Status", max_width=16)
        if kind == "pod":
            table.add_column("Ready")
    for index, row in enumerate(items, offset):
        resource = Text(display_value(row.get("name") or row.get("id") or kind), style="bold")
        if row.get("id") and row.get("name") and row["id"] != row["name"] and not restart:
            identifier = clean(row["id"])
            if kind in {"container", "image"} and len(identifier.removeprefix("sha256:")) == 64:
                identifier = identifier.removeprefix("sha256:")[:12] + "..."
            resource.append("\n" + identifier, style="dim")
        for key in ("aliases", "tags"):
            if row.get(key):
                resource.append("\n" + display_value(row[key]), style="bright_green")
        details = Text()
        for key in (
            "context",
            "namespace",
            "project",
            "region",
            "image",
            "image_tags",
            "images",
            "init_images",
            "published_ports",
            "engine",
            "vpc",
            "subnet",
            "created",
            "argv",
            "error",
        ):
            if row.get(key):
                value = clean(row[key]) if key == "argv" else display_value(row[key])
                label = {"published_ports": "Ports", "argv": "Command", "vpc": "VPC"}.get(
                    key, key.replace("_", " ").capitalize()
                )
                details.append("\n" if details else "")
                details.append(label + "  ", style=BLUE)
                details.append(value, style="bright_red" if key == "error" else "default")
        enriched = row.get("enrichments")
        if isinstance(enriched, dict):
            for field, observation in enriched.items():
                details.append("\n" if details else "")
                details.append(clean(field) + "  ", style=BLUE)
                details.append_text(observation_value(field, observation["value"]))
        status = badge(row.get("status", "unknown"))
        ready = badge(row.get("ready", "unknown"))
        if slim:
            resource.append("\n")
            resource.append_text(status)
            if kind == "pod":
                resource.append(" Ready ")
                resource.append_text(ready)
            table.add_row(str(index), Group(resource, details) if details else resource)
        elif kind == "pod":
            table.add_row(str(index), resource, details, status, ready)
        else:
            table.add_row(str(index), resource, details, status)
    screen.print(table)


def next_steps(screen: Console, actions: list[str], border: box.Box) -> None:
    footer = Text("Next: ", style=BLUE)
    stacked = sum(map(len, actions)) + 5 * len(actions) + 7 > screen.width
    for i, action in enumerate(actions):
        if i:
            footer.append("\n      " if stacked else " | ", style="dim")
        footer.append(f" {action} ", style="bold #9ad9ff on #123650")
    screen.print(Panel(footer, box=border, border_style="#268bc0"))
