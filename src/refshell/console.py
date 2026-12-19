"""Terminal rendering and the versioned JSON envelope."""

import json
import os
import sys
import time
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast

from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from refshell import infrastructure, plan_text, result_view
from refshell.adapters.launch import Result
from refshell.core.models import Link, Local, Record, RefError
from refshell.core.operations import Capture
from refshell.core.privacy import redact
from refshell.core.references import PartialResult, View
from refshell.diagnostics import Report
from refshell.execution.plans import CommandSpec, ExecutionPlan

if TYPE_CHECKING:
    from refshell.execution.semantic import ProposalPlan
    from refshell.graph.evidence import Edge, Node
    from refshell.timeline.events import Timeline


def _enrichments(item: View) -> dict[str, View]:
    values = item.get("enrichments")
    return values if isinstance(values, dict) else {}


_clean = infrastructure.clean


def _stream(value: object, indent: str = "") -> str:
    text = str(value).replace("\r\n", "\n").removesuffix("\n")
    return ("\n" + indent).join(_clean(line.expandtabs(4)) for line in text.split("\n"))


_GRAPH_TYPES = {
    "git_repo": "Git Repository",
    "git_commit": "Git commit",
    "git_file": "Git file",
    "compose_service": "Compose service",
    "ec2": "EC2 instance",
    "s3": "S3 bucket",
    "rds": "RDS database",
    "aws_vpc": "AWS VPC",
    "aws_subnet": "AWS subnet",
    "pod": "Kubernetes pod",
    "pod_image": "Pod image",
    "url": "URL",
}


def _graph_panels(
    nodes: list["Node"],
    edges: list["Edge"],
    project_id: str,
    warnings: list[str],
    plain: bool,
    saved: bool,
    current: bool,
) -> None:
    """Render only the supplied snapshot. Numeric IDs are real saved aliases."""
    terminal = sys.stdout.isatty() and not plain
    console = Console(
        markup=False, highlight=False, emoji=False, force_terminal=None if terminal else False
    )
    narrow = console.width < 68
    icons = terminal and _clean("╭✓→") == "╭✓→"
    arrow = "→" if icons else "->"
    teal = "#39c9b0"
    cyan = "bold #62e3ff"
    green = "bold bright_green"
    border = box.ROUNDED if icons else box.ASCII

    def heading(icon: str, text: str) -> None:
        console.print()
        console.print(Text((icon + "  " if icons else "") + text, style=cyan))

    def table(*headers: str) -> Table:
        return Table(
            *headers,
            box=border if terminal else None,
            show_lines=terminal,
            border_style="#719cae",
            header_style="bold #c0d8e8 on #20303b",
            expand=True,
            padding=(0, 1),
            pad_edge=terminal,
        )

    title = Text("◇─◇  " if icons else "", style=teal)
    title.append("Resource Discovery" if not saved else "Saved Resource Graph", "bold")
    if terminal:
        console.print(Rule(title, align="left", style=teal, characters="─" if icons else "-"))
    else:
        console.print(title)
    console.print()
    project = next((_clean(n["label"]) for n in nodes if n["resource_id"] == project_id), "Unknown")
    if current:
        project += " (current directory)"
    remote = any(e["relation"] == "includes" for e in edges)
    mode = "Static + remote reads" if remote else "Static (no runtime)"
    if "runtime_skipped" not in warnings:
        mode = "Runtime + remote reads" if remote else "Runtime"
    fields = [
        ("▣", "Project", project),
        ("ϟ", "Mode", mode),
        ("◆", "Resources", str(len(nodes))),
        ("⛓", "Relationships", str(len(edges))),
    ]
    summary = Table.grid(expand=True, padding=(0, 1))
    summary.add_column()
    summary.add_column(ratio=3)
    if not narrow:
        summary.add_column(style=teal)
        summary.add_column()
        summary.add_column(ratio=1)
    cells = []
    for icon, label, value in fields:
        key = Text(icon + "  " if icons else "", style=teal)
        key.append(label, "bold")
        cells.extend([key, Text(": " + value)])
    if narrow:
        for i in range(0, len(cells), 2):
            summary.add_row(*cells[i : i + 2])
    else:
        divider = "│" if icons else "|"
        summary.add_row(*cells[:2], divider, *cells[4:6])
        summary.add_row(*cells[2:4], divider, *cells[6:])
    if terminal:
        console.print(Panel(summary, border_style=teal, box=border))
    else:
        console.print(summary)
    coverage = [_clean(w).replace("_", " ") for w in warnings if w != "runtime_skipped"]
    if coverage:
        console.print(Text("Coverage: " + ", ".join(coverage), style="yellow"))

    heading("▤", "Resources")
    resources = table("ID", "Resource") if narrow else table("ID", "Name", "Type", "Details")
    labels: dict[str, Text] = {}
    incoming = Counter(e["dst_id"] for e in edges)
    notes: dict[str, str] = {}
    for edge in edges:
        dst = edge["dst_id"]
        if incoming[dst] == 1 and edge["status"] == "observed" and edge["relation"] == "contains":
            proof = ", ".join(_clean(p["locator"]) for p in edge["evidence"])
            notes[dst] = f"observed, {proof}" if proof else "observed"
    for node in nodes:
        rid, kind = node["resource_id"], node["kind"]
        names = [_clean(a) for a in node["aliases"] if not a[1:].isdigit()]
        alias = next((_clean(a) for a in node["aliases"] if a[1:].isdigit()), "")
        name = _clean(node["label"])
        if kind == "git_repo" and names:
            name = names.pop(0)[1:]
        ident = Text(alias or rid[:8], style=green if alias else "dim")
        labels[rid] = Text.assemble(ident, " ", name)
        role = _clean(_GRAPH_TYPES.get(kind, kind.replace("_", " ").capitalize()))
        style = {"directory": "bold #7ddaff on #16375f", "git_repo": "bold #f1dfff on #47266d"}.get(
            kind, "bold #9defdf on #143d40"
        )
        badge = Text(" " + role + " " if terminal else role, style=style)
        detail = "Root project directory" if rid == project_id else ""
        if kind == "git_repo":
            detail = "Git worktree"
        if rid in notes:
            detail = f"{detail} ({notes[rid]})" if detail else notes[rid]
        if not detail:
            detail = f"{incoming[rid]} incoming link" + ("" if incoming[rid] == 1 else "s")
        if names:
            detail += " · " + ", ".join(names)
        if narrow:
            resources.add_row(ident, Text.assemble(name, " ", badge, "\n", _clean(detail)))
        else:
            resources.add_row(ident, Text(name), badge, Text(_clean(detail)))
    console.print(resources)

    heading("⛓", "Relationships")
    links = table("From / Relation / To") if narrow else table("From", "Relation", "To")
    for edge in edges:
        src, dst = edge["src_id"], edge["dst_id"]
        status = edge["status"]
        stale = status == "stale"
        relation = Text(_clean(edge["relation"]) + " " + arrow, style="yellow" if stale else "bold")
        if dst not in notes:
            note = (
                f"stale, originally {_clean(edge['original_status'])}" if stale else _clean(status)
            )
            proof = ", ".join(_clean(p["locator"]) for p in edge["evidence"])
            if proof:
                note += " via " + proof
            relation.append("\n" + note, style="yellow" if stale or status == "inferred" else "dim")
        if narrow:
            links.add_row(Text.assemble(labels[src], "\n", relation, "\n", labels[dst]))
        else:
            links.add_row(labels[src], relation, labels[dst])
    if edges:
        console.print(links)
    else:
        console.print("No relationships found.")
    console.print()
    footer = Text("✓ " if icons else "", style=green)
    footer.append("Snapshot loaded. " if saved else "Discovery completed. ", style=green)
    noun = "resource" if len(nodes) == 1 else "resources"
    link = "relationship" if len(edges) == 1 else "relationships"
    footer.append(f"Found {len(nodes)} {noun} and {len(edges)} {link}.", style="default")
    console.print(footer)


def _step_table(tasks: list[CommandSpec], border: box.Box, narrow: bool) -> Table:
    table = Table(
        box=border,
        show_lines=True,
        expand=True,
        border_style="#557794",
        header_style="bold #a6d6ff on #1e2e40",
    )
    table.add_column("Step", justify="center", no_wrap=True)
    table.add_column("Command" if not narrow else "Command / Purpose")
    if not narrow:
        table.add_column("Purpose")
    for i, task in enumerate(tasks, 1):
        command, purpose = plan_text.command_step(task)
        number = Text(f" {i} ", style="bold white on #21466a")
        line = Text(_clean(redact(command)))
        if narrow:
            line.append("\n" + _clean(redact(purpose)), style="dim")
            table.add_row(number, line)
        else:
            table.add_row(number, line, Text(_clean(redact(purpose))))
    return table


def _merge_preview(plan: "ProposalPlan | ExecutionPlan", *, dry_run: bool | None) -> None:
    """Display a preview only. Approval and execution retain the exact saved plan."""
    console = Console(markup=False, highlight=False, emoji=False)
    unicode_ok = _clean("╭⚠▶") == "╭⚠▶"
    border = box.ROUNDED if unicode_ok else box.ASCII
    blue = "bold #58afff"
    yellow = "bold #ffcf46"
    narrow = console.width < 65

    def safe(value: str) -> str:
        return _clean(redact(value))

    def panel(body: Text, color: str, icon: str) -> None:
        content = Table.grid(padding=(0, 1))
        if unicode_ok and not narrow:
            content.add_row(Text(icon, style=color), body)
        else:
            content.add_row(body)
        console.print(Panel(content, box=border, border_style=color, padding=(0, 1)))

    if isinstance(plan, ExecutionPlan):
        tasks = list(plan.tasks)
        requested = plan.mode
        count = len(tasks)
        reasons = plan_text.ordinary_reasons(plan)
        blocked = plan.blocked
        title = "Merge Analysis"
        review = "Local policy only"
    else:
        tasks = [step.task for step in plan.steps]
        requested = plan.requested
        count = sum(not step.added for step in plan.steps)
        reasons = plan_text.reasons_for(plan)
        blocked = bool(plan.blockers)
        title = "Merge Analysis (AI)"
        review = plan.review
    console.print()
    console.print(Text(("◈  " if unicode_ok else "") + title, style=blue))
    preview = "Saved plan" if dry_run is None else "Dry-run: " + ("Yes" if dry_run else "No")
    console.print(Text(f"Mode: {requested.title()}  |  {preview}  |  Commands: {count}"))
    console.print()
    label = (
        "Plan Blocked" if blocked else "Conflict Detected" if reasons else "No Conflicts Detected"
    )
    color = yellow if blocked or reasons else "bold bright_green"
    if review == "Local policy only":
        label += " (Checked Locally)"
    notice = Text(label, style=color)
    if review != "Local policy only":
        notice.append("\n" + safe(review), style="default")
    for reason in reasons:
        notice.append("\n" + safe(reason.strip()), style="default")
    panel(notice, color, "⚠" if reasons or blocked else "✓")
    if blocked:
        guidance = (
            "Review the order with --sequential --dry-run."
            if isinstance(plan, ExecutionPlan)
            else "Resolve these issues and try again."
        )
        console.print(Text("Nothing was executed. " + guidance))
        return

    console.print()
    heading = (
        "Recommended Execution Plan" if not isinstance(plan, ExecutionPlan) else "Execution Plan"
    )
    console.print(
        Text(("▤  " if unicode_ok else "") + f"{heading} ({plan.mode.title()})", style=blue)
    )
    if tasks[0].cwd != Path.cwd():
        console.print(Text("Working folder  " + safe(str(tasks[0].cwd))))
    console.print(_step_table(tasks, border, narrow))
    console.print()
    info = Text("Nothing was executed (dry-run)." if dry_run else "Nothing has been executed.")
    if not isinstance(plan, ExecutionPlan):
        until = datetime.fromtimestamp(plan.expires).strftime("%H:%M:%S")
        info.append(("\n" if console.width < 86 else "   |   ") + "Plan expires at: ")
        info.append(until, style=blue)
        info.append(" (local time).")
    panel(info, blue, "ⓘ")
    if not isinstance(plan, ExecutionPlan):
        action = Text("Next: Review and apply with:" + ("\n" if narrow else " "))
        action.append(f" ref apply {plan.digest[:12]} ", style="bold #ace0ff on #234261")
        panel(action, blue, "▶")


def _apply_review(plan: "ProposalPlan") -> None:
    """Use execution positions consistently, even when original step IDs were reordered."""
    console = Console(markup=False, highlight=False, emoji=False)
    border = box.ROUNDED if _clean("╭") == "╭" else box.ASCII
    blue = "bold #69d0ff"
    narrow = console.width < 70

    def section(title: str, body: Group | Text, color: str = blue) -> None:
        console.print(
            Panel(
                Group(Text(title, style=color), body),
                box=border,
                border_style=color,
                padding=(0, 1),
            )
        )

    source = "local policy" if plan.review == "Local policy only" else _clean(redact(plan.review))
    sep = "\n" if console.width < 88 else "   |   "
    header = sep.join((f"Plan: {plan.digest[:12]}", f"Source: {source}", "Status: review required"))
    section("Apply Merge Plan", Text(header))
    reasons = plan_text.reasons_for(plan)
    if reasons:
        warning = Text("\n".join(_clean(redact(reason)) for reason in reasons))
        if plan.requested == "parallel" and plan.mode == "sequential":
            warning.append("\nThe requested parallel commands will run one at a time.", style="dim")
        section("Conflict Detected", warning, "bold #ffcf46")
    else:
        section(
            "No Conflicts Detected",
            Text("Review the proposed commands before approving."),
            "bold bright_green",
        )

    tasks = [step.task for step in plan.steps]
    mode = f"{plan.mode.title()} | {plan.workers} worker(s)"
    section("Execution Order", Group(Text(mode), _step_table(tasks, border, narrow)))
    rows = plan.preview()["tasks"]
    assert isinstance(rows, list)
    positions = {row["step_id"]: i for i, row in enumerate(rows, 1)}
    cards = []
    for i, row in enumerate(rows, 1):
        fields = Table.grid(padding=(0, 1))
        fields.add_column(style="bold", max_width=16)
        fields.add_column(ratio=1, overflow="fold")

        def field(label: str, value: str, table: Table = fields) -> None:
            table.add_row(Text(label), Text(_clean(redact(value))))

        field("Command", plan_text.command_step(tasks[i - 1])[0])
        field("Exact argv", json.dumps(row["argv"], ensure_ascii=False))
        field("Working folder", row["cwd"])
        field("Effect", f"{row['risk']} | timeout {row['timeout']}s")
        if row["after"]:
            field("Depends on", ", ".join(f"Task {positions[key]}" for key in row["after"]))
        for key, label in (
            ("reads", "Reads"),
            ("writes", "Writes"),
            ("preconditions", "Checks"),
            ("postconditions", "Expected result"),
            ("evidence", "Evidence"),
        ):
            if row[key]:
                field(label, ", ".join(row[key]))
        label = f" Task {i} " + ("(added readiness check)" if row["added"] else "")
        cards.append(
            Panel(
                fields,
                title=Text(label, style="bold white on #21466a"),
                title_align="left",
                box=border,
                border_style="#579ad0",
            )
        )
    section("Exact Commands to Run", Group(*cards))
    if plan.save:
        console.print(
            Text(("Replace alias " if plan.replace else "Save as ") + _clean(redact(plan.save)))
        )
        if plan.alias_target:
            console.print(Text("Current alias target: " + _clean(plan.alias_target)))
    if plan.save_output:
        console.print("Bounded task output will be saved locally.")
    console.print(Text("Full plan ID: " + plan.digest, style="dim"))


def _confirm_apply(plan: "ProposalPlan", expected: str, plain: bool) -> bool:
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        return False
    remaining = max(0, int(plan.expires - time.time()))
    expires = datetime.fromtimestamp(plan.expires).strftime("%H:%M:%S")
    message = (
        "Nothing has started yet. Review before applying.\nNo automatic rollback.\n"
        f"Approval expires at {expires} local time ({remaining} seconds remaining)."
    )
    if plain:
        print(message, file=sys.stderr)
        print(f"To approve, type: {expected}\nPress Enter to decline.", file=sys.stderr, flush=True)
    else:
        console = Console(stderr=True, markup=False, highlight=False, emoji=False)
        border = box.ROUNDED if _clean("╭") == "╭" else box.ASCII
        console.print(Panel(Text(message), box=border, border_style="#58afff"))
        prompt = Text("To approve, type: ")
        prompt.append(expected, style="bold #69d0ff")
        prompt.append("\nPress Enter to decline.")
        console.print(prompt)
    return sys.stdin.readline().strip() == expected


@dataclass
class Output:
    json_mode: bool = False
    debug: bool = False
    plain: bool = False
    command_name: str = ""
    subject: str = ""

    def screen(self) -> Console | None:
        if self.json_mode or self.plain or not sys.stdout.isatty():
            return None
        return Console(markup=False, highlight=False, emoji=False)

    def _json(self, data: object = None, *, error: dict[str, str] | None = None) -> None:
        print(
            json.dumps(
                {
                    "schema_version": 1,
                    "ok": error is None,
                    "data": data,
                    "warnings": [],
                    "error": error,
                }
            )
        )

    def message(self, key: str, value: str) -> None:
        if self.json_mode:
            self._json({key: value})
        elif key == "forgotten" and (screen := self.screen()):
            result_view.details(screen, "Alias Removed", {"alias": value, "status": "Removed"})
            infrastructure.next_steps(screen, ["list"], result_view.border())
        else:
            print(value)

    def tracking(self, data: View) -> None:
        if self.json_mode:
            self._json(data)
            return
        if screen := self.screen():
            title = "Tracking Status"
            if "removed_sessions" in data:
                title = "History Cleared"
            elif data.get("preview"):
                title = "Privacy Preview"
            result_view.details(screen, title, data)
            if "removed_sessions" in data:
                screen.print("Project files are unchanged.")
            elif not data.get("sessions"):
                screen.print("No retained tracker history for this project.")
            if data.get("preview"):
                screen.print("Preview only. No history removed.")
            infrastructure.next_steps(screen, ["help timeline", "help track"], result_view.border())
            return
        print(f"Project  {_clean(data['project'])}")
        if "removed_sessions" in data:
            print(
                f"Cleared tracker history for {data['removed_sessions']} session(s). "
                "Project files are unchanged."
            )
            return
        if not data["sessions"]:
            print("No retained tracker history for this project.")
            return
        print(f"Tracker  {data['state']}  ({data['mode']})")
        if data.get("baseline"):
            print(f"Last session  {data['baseline']} to {data['last_check']}")
            print(f"Files checked  {data['files']}    Gaps  {data['gaps']}")
        print(
            f"Sessions  {data['sessions']}    Changes  {data['events']}    "
            f"Text stored  {data['snapshot_bytes']} bytes"
        )
        if data.get("expires"):
            print(f"Latest session expires  {data['expires']}")
        if data.get("runtime") or data.get("runtime_observations"):
            mode = "on" if data.get("runtime") else "off"
            print(
                f"TCP and process checks  {mode}   Samples  {data['runtime_observations']}   "
                f"Latest gaps  {data['runtime_gaps']}"
            )
        skipped = data.get("skipped")
        if isinstance(skipped, dict) and skipped:
            reasons = ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in skipped.items())
            print("Skipped or metadata only  " + _clean(reasons))
        if data.get("preview"):
            print("Preview only. " + _clean(data["action"]))

    def timeline(self, report: "Timeline") -> None:
        if self.json_mode:
            self._json({**report.model_dump(mode="json"), "count": len(report.events)})
            return
        period = report.window
        interval = f"{period.start:%Y-%m-%d %H:%M:%S} to {period.end:%Y-%m-%d %H:%M:%S} UTC"
        screen = (
            Console(markup=False, highlight=False, emoji=False)
            if (sys.stdout.isatty() and not self.plain)
            else None
        )
        blue = "bold #49abff"
        icons = _clean("╭◷●ⓘ") == "╭◷●ⓘ"
        border = box.ROUNDED if icons else box.ASCII
        narrow = screen is not None and screen.width < 72
        if screen:
            heading_text = Text("◷  Timeline" if icons else "Timeline", style=blue)
            count_label = Text.assemble(("Events: ", blue), str(len(report.events)))
            header = Table.grid(expand=True, padding=(0, 2))
            header.add_column(ratio=1)
            if narrow:
                header.add_row(heading_text)
                header.add_row(Text(interval))
                header.add_row(count_label)
            else:
                header.add_column(vertical="middle", style=blue)
                header.add_column(vertical="middle")
                divider = "│" if icons else "|"
                header.add_row(
                    Group(heading_text, Text(interval)), divider + "\n" + divider, count_label
                )
            screen.print(Panel(header, border_style=blue, box=border))
        else:
            print("Timeline   " + interval)
        labels = {
            "A": "Added",
            "M": "Edited",
            "D": "Deleted",
            "R": "Renamed",
            "C": "Copied",
            "T": "Type changed",
        }

        def event_line(line: str, style: str = "") -> None:
            if screen:
                screen.print(Text(line, style=style))
            else:
                print(line)

        if not report.events:
            event_line("No dated events found in the available history.")
        if len(report.events) > 20:
            event_line(
                f"Latest 20 of {len(report.events)} events. Use ref --json timeline for all."
            )
        for event in report.events[-20:]:
            stamp = event.source_time or event.observed_at
            if event.source == "git":
                kind = "Merge commit" if len(event.parents) > 1 else "Commit"
                title = f"{kind} {event.source_id[:8]}  {event.summary}"
            elif event.source == "file":
                title = "File observation"
                if not event.changes_available:
                    title += " (text unavailable)"
            elif event.source in ("docker", "port", "process"):
                title = f"{event.source.title()}  {event.summary}"
            else:
                title = f"RefShell  {event.summary}"
                if event.exit_code is not None:
                    title += f" (exit {event.exit_code})"
            citation = f" [{event.event_id[:8]}]" if report.analysis else ""
            event_line(
                f"{stamp:%Y-%m-%d %H:%M:%S}  {_clean(title)}{_clean(citation)}",
                "bold bright_red" if event.exit_code else blue,
            )
            for change in event.changes[:6]:
                previous = f"{change.previous_path} -> " if change.previous_path else ""
                event_line(f"  {labels[change.change]}  {_clean(previous + change.path)}")
            if len(event.changes) > 6:
                event_line(
                    f"  ... {len(event.changes) - 6} more changes. Use ref --json timeline for all."
                )
            if event.diff:
                event_line("    " + _stream(event.diff, "    "))
            if event.diff_truncated:
                event_line("    Diff shortened by the display limit.")
        coverage = report.coverage
        if coverage.status_available:
            changes = Table.grid(padding=(0, 2))
            changes.add_column(max_width=16 if narrow else 38)
            changes.add_column(ratio=1, overflow="fold")
            if not screen:
                print("\nCurrent changes (time unknown)")
            if not report.current_changes:
                if screen:
                    changes.add_row("", "No pending changes in scope.")
                else:
                    print("  No pending changes in scope.")
            for row in report.current_changes[:12]:
                x, y = row["index"], row["worktree"]
                if x == "?":
                    state = "Untracked"
                elif "U" in (x, y) or x + y in ("AA", "DD"):
                    state = "Unresolved conflict"
                else:
                    state = ", ".join(
                        f"{area} ({labels.get(code, code).lower()})"
                        for area, code in (("Staged", x), ("Unstaged", y))
                        if code != " "
                    )
                old = row["source"] + " -> " if "source" in row else ""
                path = _clean(old + row["path"])
                if screen:
                    badge = "white on #22394e"
                    if state == "Unresolved conflict":
                        badge = "bold white on #902f40"
                    elif state.startswith("Staged"):
                        badge = "bright_green on #123c32"
                    elif state.startswith("Unstaged"):
                        badge = "bright_yellow on #48351a"
                    changes.add_row(Text(f" {_clean(state)} ", style=badge), Text(path))
                else:
                    print(f"  {state}  {path}")
            more = len(report.current_changes) - 12
            changes_body = Group(changes)
            if more > 0:
                unit = "change" if more == 1 else "changes"
                hint = f"... {more} more {unit}. Use ref --json timeline with the same options."
                if screen:
                    changes_body.renderables.append(Text(hint, style="dim"))
                else:
                    print("  " + hint)
            if screen:
                screen.print()
                screen.print(
                    Text(("▰  " if icons else "") + "Current Changes (time unknown)", style=blue)
                )
                screen.print(Panel(changes_body, box=border, border_style=blue))

        heading = "Coverage" + (" (partial)" if coverage.truncated else "")
        notes = []
        if coverage.git_available:
            notes.append(coverage.git_scope)
        for session in coverage.tracking[-5:]:
            mode = "text enabled" if session["content"] else "metadata only"
            gap = " (gaps)" if session["gaps"] else ""
            notes.append(
                f"Tracker {session['state']}  {session['from']} to {session['through']}"
                f"  {mode}{gap}"
            )
        if len(coverage.tracking) > 5:
            notes.append("Showing the last five sessions. Use ref --json timeline for all.")
        for item in coverage.runtime[-5:]:
            notes.append(
                f"Process and TCP checks  {item['from']} to {item['through']}  "
                f"({item['gaps']} partial checks)"
            )
        if coverage.docker != "not requested":
            notes.append(f"Docker  {coverage.docker}")
        notes.extend(coverage.notes)
        if screen:
            screen.print()
            screen.print(Text(("ⓘ  " if icons else "") + heading, style=blue))
            bullets = Table.grid(padding=(0, 1))
            bullets.add_column(no_wrap=True)
            bullets.add_column(ratio=1, overflow="fold")
            for note in notes or ["No coverage information available."]:
                bullets.add_row(Text("●" if icons else "-", style=blue), Text(_clean(note)))
            screen.print(Panel(bullets, box=border, border_style=blue))
        else:
            print("\n" + heading)
            for note in notes:
                print("  " + _clean(note))
        if report.analysis:
            self.timeline_review(report.analysis)
        if report.collection:
            aliases = report.collection.get("aliases")
            if isinstance(aliases, (tuple, list)):
                count = len(report.events)
                unit = "event" if count == 1 else "events"
                if screen:
                    result_view.details(
                        screen, "Saved Timeline", {"events": count, "aliases": aliases}
                    )
                    result_view.suggest(screen, report.collection)
                else:
                    print(f"\nSaved {count} dated {unit} as {_clean(', '.join(aliases))}.")

    def timeline_review(self, data: View) -> None:
        screen = self.screen()
        if data["preview"]:
            lines = [
                f"Offline preview for {data['provider']}. Nothing sent.",
                f"  {data['reviewed']} events. Only categories, times, results, counts, "
                "question focus and relationship types.",
                "  Use ref --json timeline with the same options to see the payload.",
            ]
            if screen:
                result_view.explanation(screen, "Timeline Review", lines)
            else:
                print("\n" + "\n".join(map(_clean, lines)))
            return
        heading = "AI review" if data["sent"] else "No dated evidence. Nothing sent."
        if screen:
            result_view.heading(screen, heading)
        else:
            print("\n" + heading)
        summary = data["summary"]
        assert isinstance(summary, dict)
        for key, title in (
            ("facts", "Recorded facts"),
            ("possible_impacts", "Possible impacts"),
            ("hypotheses", "What to investigate"),
            ("missing_information", "Unknowns"),
        ):
            if not summary[key]:
                continue
            lines = []
            for row in summary[key]:
                if isinstance(row, str):
                    lines.append(row)
                    continue
                ids = row.get("event_ids") or [row["event_id"]]
                refs = ", ".join(i[:8] for i in ids)
                lines.append(f"{row['text']} [{refs}]")
            if screen:
                result_view.explanation(screen, title, lines)
            else:
                print(title)
                for line in lines:
                    print("  " + _clean(line))

    def error(self, code: str, message: str, exc: BaseException) -> None:
        detail = {"code": code, "message": message}
        if self.debug:
            # Exception text can include paths, arguments or configuration values.
            detail["exception"] = type(exc).__name__
        if self.json_mode:
            self._json(error=detail)
        else:
            suffix = f" ({detail['exception']})" if self.debug else ""
            print(f"Error [{code}] {message}{suffix}", file=sys.stderr)

    def enrich_error(self, exc: RefError) -> None:
        screen = Console(stderr=True, markup=False, highlight=False, emoji=False)
        message = Text("Enrichment failed", style="bold bright_red")
        message.append(f"\nError [{_clean(exc.code)}] {_clean(exc)}", style="default")
        if self.debug:
            message.append(f" ({type(exc).__name__})", style="dim")
        if exc.code == "unsupported_field":
            message.append("\nSee help enrich for supported fields.", style="bold cyan")
        border = box.ROUNDED if _clean("\u256d") == "\u256d" else box.ASCII
        screen.print(Panel(message, box=border, border_style="bright_red"))

    def partial(self, exc: PartialResult) -> None:
        if self.json_mode:
            self._json(exc.data, error={"code": exc.code, "message": str(exc)})
        else:
            self.resource(exc.data)
            self.error(exc.code, str(exc), exc)

    def tagged(self, result: View) -> None:
        if self.json_mode or self.plain or not sys.stdout.isatty():
            self.resource({key: result[key] for key in ("operation", "tag", "targets")})
            return
        from refshell.tag_view import render_tags

        render_tags(Console(markup=False, highlight=False, emoji=False), result)

    def confirm_tags(self, action: str, tag: str, records: list[Record]) -> bool:
        if self.json_mode or not sys.stdin.isatty() or not sys.stderr.isatty():
            return False
        print(f"{action} #{tag} on {len(records)} resources", file=sys.stderr)
        for record in records:
            item = record.resource
            label = (
                item.path if isinstance(item, Local) else item.url if isinstance(item, Link) else ""
            )
            print(
                f"{item.resource_id} {', '.join(record.aliases)} {_clean(label)}", file=sys.stderr
            )
        print("Apply to these members? [y/N] ", end="", flush=True, file=sys.stderr)
        return sys.stdin.readline().strip().lower() in {"y", "yes"}

    def pinned(self, view: View, name: str | None) -> None:
        if self.json_mode or self.plain or not sys.stdout.isatty():
            Output.resource(self, view)
            return
        from refshell.pin_view import render_pin

        render_pin(Console(markup=False, highlight=False, emoji=False), view, name)

    def resource(
        self,
        view: View,
        *,
        stream: bool = False,
        selection: str | None = None,
        follow: tuple[str, str | None] | None = None,
        enriched: str | None = None,
    ) -> None:
        if self.json_mode:
            self._json(view)
        elif enriched and not self.plain and sys.stdout.isatty():
            from refshell.enrich_view import render_enrich

            render_enrich(Console(markup=False, highlight=False, emoji=False), view, enriched)
        elif follow and not self.plain and sys.stdout.isatty():
            from refshell.follow_view import render_follow

            render_follow(Console(markup=False, highlight=False, emoji=False), view, *follow)
        elif isinstance(view.get("items"), list):
            items = view["items"]
            assert isinstance(items, list)
            header = {
                k: v
                for k, v in view.items()
                if k not in ("items", "member_ids", "collection", "unresolved")
            }
            if (
                not self.plain
                and sys.stdout.isatty()
                and header.get("dry_run")
                and items
                and all(row.get("kind") == "container" for row in items)
            ):
                header.pop("dry_run")
            mapping = header.pop("mapping", None)
            if isinstance(mapping, list):
                for edge in mapping:
                    src = ", ".join(edge["input_aliases"]) or edge["input_id"]
                    dst = ", ".join(a[0] for a in edge["output_aliases"] if a)
                    issue = edge.get("error") or ", ".join(edge.get("warnings", []))
                    print(_clean(f"{src} -> {dst or '(none)'}  {issue}").rstrip())
            unresolved = view.get("unresolved")
            if (
                isinstance(unresolved, list)
                and unresolved
                and not self.plain
                and sys.stderr.isatty()
            ):
                result_view.explanation(
                    Console(stderr=True, markup=False, highlight=False),
                    "Unresolved Locations",
                    [f"{issue.get('path', '')}  {issue['error']}" for issue in unresolved],
                )
            elif isinstance(unresolved, list):
                for issue in unresolved:
                    print(
                        _clean(f"Unresolved {issue.get('path', '')} {issue['error']}"),
                        file=sys.stderr,
                    )
            if header:
                if screen := self.screen():
                    title = {
                        "resolve": "Resolved Locations",
                        "open": "Open Requests",
                        "find": "Tag Search",
                        "inspect": "Resource Inspection",
                        "show": "Reference Details",
                    }.get(self.command_name, "Results")
                    result_view.details(
                        screen, title, {"reference": self.subject or None, **header}
                    )
                else:
                    self.resource(header)
            collection = view.get("collection")
            self.rows(
                items,
                collection if isinstance(collection, dict) else None,
                selection=selection,
                dry_run=bool(view.get("dry_run")),
            )
        elif (
            not self.plain
            and sys.stdout.isatty()
            and str(view.get("kind")) in infrastructure.TITLES
        ):
            infrastructure.render(
                Console(markup=False, highlight=False, emoji=False),
                str(view["kind"]),
                [view],
                inspect=True,
            )
            result_view.suggest(
                Console(markup=False, highlight=False, emoji=False),
                view,
                self.subject,
                self.command_name,
            )
        elif not stream and (screen := self.screen()):
            result_view.resource(screen, view, self.command_name, self.subject)
            if isinstance(view.get("rows"), list):
                self.rows(cast(list[View], view["rows"]))
        elif "value" in view:
            print((_stream if stream else _clean)(view["value"]))
        else:
            for name, value in view.items():
                if value is None or value == () or value == {}:
                    continue
                if name in ("stdout", "stderr"):
                    print(f"{name:<14} {_stream(value, ' ' * 15)}")
                    continue
                if isinstance(value, dict):
                    for key, field in value.items():
                        prefix = "meta" if name == "metadata" else name
                        print(f"{prefix + '.' + key:<14} {_clean(field)}")
                    continue
                if isinstance(value, list | tuple):
                    value = ", ".join(str(v) for v in value)
                print(f"{name:<14} {_clean(value)}")

    def rows(
        self,
        items: list[View],
        collection: View | None = None,
        *,
        offset: int = 0,
        selection: str | None = None,
        dry_run: bool = False,
    ) -> None:
        if self.json_mode:
            self._json({"items": items, **({"collection": collection} if collection else {})})
            return
        screen = self.screen()
        if collection:
            if screen:
                result_view.details(
                    screen,
                    "Saved Collection",
                    {
                        "aliases": collection.get("aliases"),
                        "count": collection.get("count"),
                        "resource_id": collection.get("resource_id"),
                    },
                )
            else:
                self.resource(collection)
        if screen:
            title = {
                "ls": "Folder Contents",
                "select": "Resource Selection",
                "create": "Group Members",
                "find": "Tag Matches",
                "resolve": "File Locations",
                "list": "Saved References",
                "inspect": "Members",
                "show": "Members",
                "open": "Launch Results",
                "capture": "Captured Resources",
            }.get(self.command_name, "Resources")
            if self.command_name == "find" and self.subject:
                title += "  " + self.subject
            result_view.heading(screen, f"{title} ({len(items)})")
        kinds = {str(row.get("kind")) for row in items} or {selection or ""}
        if (
            not self.plain
            and sys.stdout.isatty()
            and len(kinds) == 1
            and kinds <= infrastructure.TITLES.keys()
        ):
            infrastructure.render(
                Console(markup=False, highlight=False, emoji=False),
                kinds.pop(),
                items,
                offset=offset,
                dry_run=dry_run,
            )
            if screen and collection:
                result_view.suggest(screen, collection)
            elif screen and items and not dry_run and result_view.alias(items[0]):
                result_view.suggest(screen, items[0])
            return
        if not items:
            if screen:
                result_view.table(screen, [], [])
                if collection:
                    result_view.suggest(screen, collection)
            else:
                print("No items.")
            return
        headers = ["Index", "Aliases", "Type", "Target", "Status"]
        formatted: list[list[Text]] = []
        tagged = any(item.get("tags") for item in items)
        if tagged:
            headers.append("Tags")
        fields = sorted({key for item in items for key in _enrichments(item)})
        for field in fields:
            headers.append(field)
        for i, item in enumerate(items, offset):
            aliases = item.get("aliases", ())
            target = (
                item.get("id")
                or item.get("hash")
                or item.get("summary")
                or item.get("path")
                or item.get("url")
                or item.get("name")
                or item.get("operation")
                or f"{item.get('count')} members"
            )
            if item.get("id") and item.get("name"):
                target = f"{item['name']}  {target}"
            if item.get("kind") == "endpoint" and "host" in item:
                target = f"{item['protocol']}://{item['host']}:{item['port']}"
            if item.get("kind") == "pod" and "namespace" in item:
                target = f"{item['context']} / {item['namespace']}/{item['name']}"
                if "ready" in item:
                    target += f"  ready={item['ready']}"
            if "region" in item and "id" in item:
                target = f"{item['region']} / {item['id']}"
            if item.get("kind") == "git_file" and "change" in item:
                old = item.get("previous_path")
                target = f"{item['change']} {str(old) + ' -> ' if old else ''}{item['path']}"
            if "label" in item:
                target = f"{item['label']} ({item['duration_ms']} ms, exit {item['exit_code']})"
                if item.get("truncated"):
                    target += " [truncated]"
            if "line" in item:
                target = f"{target}:{item['line']}:{item['column']}"
            if "argv" in item:
                target = f"{item['name']}  {item['argv']}"
            row = [
                str(i),
                ", ".join(aliases) if isinstance(aliases, tuple) else "",
                str(item["kind"]),
                _clean(target),
                str(item.get("error", item.get("status", ""))),
            ]
            if tagged:
                labels = item.get("tags")
                row.append(", ".join(labels) if isinstance(labels, tuple) else "")
            if screen:
                cells = [Text(_clean(value)) for value in row]
                for field in fields:
                    observation = _enrichments(item).get(field)
                    cells.append(
                        infrastructure.observation_value(field, observation["value"])
                        if observation
                        else Text("")
                    )
                status = row[4] or ("available" if "path" in item else "unknown")
                cells[4] = infrastructure.badge("Available" if status == "available" else status)
                if item.get("error"):
                    cells[4] = Text(_clean(item["error"]), style="bright_red")
                if item.get("label") and "duration_ms" in item:
                    exit_code = item.get("exit_code")
                    exit_text = f"exit {exit_code}" if exit_code is not None else "no exit code"
                    cells[3] = Text(
                        _clean(f"{item['label']} ({item['duration_ms']} ms, {exit_text})")
                    )
                    if item.get("truncated"):
                        cells[3].append(" [truncated]", style="yellow")
                if tagged and row[5]:
                    cells[5] = Text(_clean(row[5]), style="bold #b4efff on #103747")
                formatted.append(cells)
            else:
                for field in fields:
                    observation = _enrichments(item).get(field)
                    text = (
                        json.dumps(observation["value"], ensure_ascii=False) if observation else ""
                    )
                    row.append(_clean(f"{field}={text}") if text else "")
                print("\t".join(row))
        if screen:
            result_view.table(screen, headers, formatted)
            if collection:
                ref = result_view.alias(collection)
                if ref and all(item.get("kind") == "file_location" for item in items):
                    infrastructure.next_steps(
                        screen, [f"inspect {ref}", f"open {ref}"], result_view.border()
                    )
                else:
                    result_view.suggest(screen, collection)
            elif (
                self.subject
                and self.command_name in ("show", "inspect")
                and self.subject.startswith("@")
            ):
                first = result_view.alias(items[0]) if "[" in self.subject else self.subject + "[0]"
                if first:
                    infrastructure.next_steps(screen, [f"inspect {first}"], result_view.border())
            elif result_view.alias(items[0]):
                result_view.suggest(screen, items[0])

    def prompt_groq_key(self) -> str:
        """Reject redirected input and prevent getpass from falling back to visible input."""
        import getpass
        import warnings

        if self.json_mode or not sys.stdin.isatty() or not sys.stderr.isatty():
            return ""
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                return getpass.getpass("Groq API key for this run only (hidden): ").strip()
            except (EOFError, OSError, getpass.GetPassWarning):
                return ""

    def approve_ai(self, description: str, expected: str) -> bool:
        if self.json_mode or not sys.stdin.isatty() or not sys.stderr.isatty():
            return False
        print(_clean(description), file=sys.stderr)
        print(
            "Type the line below within 120 seconds to approve, or press Enter to decline.\n"
            f"  {expected}\nApproval > ",
            end="",
            file=sys.stderr,
            flush=True,
        )
        reply = sys.stdin.readline().strip()
        return reply in (expected, f"'{expected}'", f'"{expected}"')

    def analysis(self, data: View) -> None:
        if self.json_mode:
            self._json(data)
            return
        if screen := self.screen():
            result_view.analysis(screen, data)
            if "signals" not in data and ("nodes" in data or "source" in data):
                self.graph(data)
                evidence = data.get("items")
                if isinstance(evidence, list) and evidence:
                    result_view.heading(screen, "Evidence")
                    result_view.table(
                        screen,
                        ["Resource", "Evidence"],
                        [
                            [
                                Text(_clean(row["label"])),
                                Text(
                                    _clean(
                                        ", ".join(
                                            p["locator"]
                                            for edge in row["steps"]
                                            for p in edge["evidence"]
                                        )
                                    )
                                ),
                            ]
                            for row in evidence
                        ],
                    )
            return
        if "signals" in data:
            print("Offline review. Nothing sent.")
            selected = data["provider"]
            if data["model"]:
                selected = f"{selected} ({data['model']})"
            print(_clean(f"{selected} | {data['categories']}"))
            summary = data["local_summary"]
            assert isinstance(summary, list)
            if summary:
                print("Local labels for review only")
                for item in summary:
                    print("  " + _clean(item))
            if data.get("assessment"):
                print(_clean(data["assessment"]))
            if data["coverage_warnings"]:
                print("Coverage", _clean(data["coverage_warnings"]))
            print("Use ref --json ai discover --preview with the same options to inspect IDs.")
            return
        if "target" in data:
            print(_clean(f"Impact of {data['operation']} on {data['target']} | no execution"))
        else:
            print(_clean(f"{data['provider']} ({data['model']})"))
            print(
                f"Accepted {data['accepted']}, saved {data['saved']}, rejected {data['rejected']}"
            )
        print(_clean(data["assessment"]))
        if "nodes" in data or "source" in data:
            self.graph(data)
            rows = data.get("items")
            if isinstance(rows, list):
                for row in rows:
                    citations = ", ".join(p["locator"] for e in row["steps"] for p in e["evidence"])
                    print(_clean(f"  {row['label']} via {citations}"))
        elif data["coverage_warnings"]:
            print("Coverage", _clean(data["coverage_warnings"]))

    def graph(self, data: View, *, saved: bool = False, current: bool = False) -> None:
        if self.json_mode:
            self._json(data)
            return
        warnings = data["coverage_warnings"]
        nodes = data.get("nodes")
        if isinstance(nodes, list):
            _graph_panels(
                cast("list[Node]", nodes),
                cast("list[Edge]", data["edges"]),
                str(data["project_id"]),
                cast(list[str], warnings),
                self.plain,
                saved,
                current,
            )
            if screen := self.screen():
                infrastructure.next_steps(
                    screen, ["help dependencies", "help dependents"], result_view.border()
                )
            return
        if screen := self.screen():
            result_view.graph_paths(screen, data)
            infrastructure.next_steps(
                screen,
                ["help graph show", "help dependencies", "help dependents"],
                result_view.border(),
            )
            return
        if isinstance(warnings, list) and warnings:
            print("Coverage", _clean(", ".join(warnings)))
        source = data["source"]
        rows = data["items"]
        assert isinstance(source, dict) and isinstance(rows, list)
        print(_clean(f"{source['label']} | {data['direction']}"))
        arrow = " <- " if data["direction"] == "dependents" else " -> "
        for row in rows:
            path = arrow.join(row["path_labels"])
            distance = "direct" if row["direct"] else f"{row['distance']} hops"
            print(_clean(f"  {path} [{distance}, {row['certainty']}]"))
        if not rows:
            print("No supported paths in this snapshot. Other dependencies may exist.")
        if data["stale_edges"]:
            print(f"Excluded {data['stale_edges']} stale links. Run graph discover to refresh.")

    def interactive(self) -> bool:
        return not self.json_mode and all(t.isatty() for t in (sys.stdin, sys.stdout, sys.stderr))

    def saved_plan(
        self,
        plan: "ProposalPlan",
        status: str,
        result_id: str | None,
        *,
        details: bool,
        dry_run: bool | None = None,
    ) -> None:
        if details and (screen := self.screen()):
            from datetime import UTC

            data = plan.preview()
            tasks = data.pop("tasks")
            assert isinstance(tasks, list)
            data.update(
                status=status,
                result_id=result_id,
                expires_at=datetime.fromtimestamp(plan.expires, UTC).isoformat(),
            )
            result_view.details(screen, "Saved Merge Plan", data)
            for i, task in enumerate(tasks, 1):
                result_view.details(screen, f"Step {i}", task)
            if status == "pending":
                screen.print("Nothing started. Review before applying. No automatic rollback.")
                infrastructure.next_steps(
                    screen, [f"apply {plan.digest[:12]}"], result_view.border()
                )
            return
        if self.json_mode or details:
            self.semantic_plan({**plan.preview(), "status": status, "result_id": result_id})
            return
        if sys.stdout.isatty() and not self.plain and status in ("pending", "blocked"):
            _merge_preview(plan, dry_run=dry_run)
        elif screen := self.screen():
            result_view.explanation(
                screen, "Saved Merge Plan", [redact(line) for line in plan_text.saved(plan, status)]
            )
        else:
            for line in plan_text.saved(plan, status):
                print(_clean(redact(line)))
        if plan.save:
            print("Replace alias" if plan.replace else "Save as", _clean(plan.save))
        if plan.save_output:
            print("Task output will be saved locally.")
        if result_id:
            print("Result", _clean(result_id))

    def semantic_plan(self, data: View) -> None:
        from datetime import UTC, datetime

        if self.json_mode:
            self._json(data)
            return
        print(_clean(f"Plan {data['plan_id']} | {data['status']} | {data['analysis']}"))
        expiry = datetime.fromtimestamp(float(str(data["expires_at"])), UTC).isoformat()
        print(
            f"Requested {data['requested_mode']} -> proposed {data['mode']} "
            f"({data['workers']} worker(s)) | expires {expiry}"
        )
        hazards = data["hazards"]
        rows = data["tasks"]
        blockers = data["blockers"]
        assert isinstance(hazards, list) and isinstance(rows, list) and isinstance(blockers, tuple)
        for hazard in hazards:
            label = {
                "availability": "Restart may interrupt a required service",
                "worktree": "Switch may change files needed by tests or build",
                "overlap": "Overlapping read/write effects",
            }[hazard["reason"]]
            print(f"Conflict {hazard['before']} -> {hazard['after']} | {label}")
        for i, row in enumerate(rows, 1):
            added = " added readiness check" if row["added"] else ""
            print(
                _clean(
                    f"{i}. Task {row['step_id']}{added} | {row['operation']} "
                    f"({row['risk']}, {row['timeout']}s) after {row['after']}"
                )
            )
            print("   argv", _clean(json.dumps(row["argv"])))
            print("   cwd", _clean(row["cwd"]))
            for field in ("reads", "writes", "preconditions", "postconditions", "evidence"):
                if row[field]:
                    print("  ", field, _clean(", ".join(row[field])))
        for reason in blockers:
            print("Blocked.", _clean(reason))
        if data["save"]:
            print("Replace" if data["replace"] else "Save", _clean(data["save"]))
            if data["alias_target"]:
                print("Current alias target", data["alias_target"])
        if data["save_output"]:
            print("Bounded task output will be saved locally.")
        if data.get("result_id"):
            print("Result", data["result_id"])
        if data["status"] == "pending":
            print("Nothing started. Review before applying. No automatic rollback.")

    def approve_plan(self, plan: "ProposalPlan", expected: str) -> bool:
        if not self.interactive():
            return False
        if self.plain or not sys.stdout.isatty():
            for line in plan_text.saved(plan, "pending", approving=True):
                print(_clean(redact(line)))
            self.semantic_plan({**plan.preview(), "status": "pending"})
        else:
            _apply_review(plan)
        return _confirm_apply(plan, expected, self.plain)

    def merge_plan(
        self, plan: ExecutionPlan, *, details: bool = False, dry_run: bool = False
    ) -> None:
        if self.json_mode:
            error = (
                {"code": "merge_conflict", "message": "Parallel execution is blocked."}
                if plan.blocked
                else None
            )
            self._json(plan.preview(), error=error)
            return
        if not details:
            if sys.stdout.isatty() and not self.plain:
                _merge_preview(plan, dry_run=dry_run)
            else:
                for line in plan_text.ordinary(plan):
                    print(_clean(redact(line)))
            if plan.save:
                print("Replace alias" if plan.replace else "Save as", _clean(plan.save))
            if plan.save_output:
                print("Task output will be saved locally.")
            return
        print(f"{plan.mode} | {plan.workers} worker(s) | plan {plan.digest[:12]}")
        print("Directory", _clean(plan.cwd_identity.path))
        for i, task in enumerate(plan.tasks, 1):
            print(_clean(f"[{i}] {task.risk} ({task.timeout}s) {task.preview()['argv']}"))
            if task.branch_hash:
                print("    Branch commit", task.branch_hash)
            if task.reads:
                print("    Reads", _clean(", ".join(task.reads)))
            if task.writes:
                print("    Writes", _clean(", ".join(task.writes)))
        if plan.save:
            print("Replace alias" if plan.replace else "Save alias", _clean(plan.save))
        if plan.save_output:
            print("Task output will be stored locally.")
        for conflict in plan.conflicts:
            print(conflict)
        if plan.blocked:
            print("Blocked. No tasks started. Review the order with --sequential --dry-run.")

    def confirm_merge(self, plan: ExecutionPlan) -> bool:
        if self.json_mode:
            return False
        self.merge_plan(plan, details=True)
        if not (sys.stdin.isatty() and sys.stdout.isatty() and sys.stderr.isatty()):
            return False
        answer = "approve " + plan.digest[:12]
        print(
            f"Type '{answer}' to run these commands. No rollback. ",
            file=sys.stderr,
            end="",
            flush=True,
        )
        return sys.stdin.readline().strip() == answer

    def merge_stream(self, number: int, channel: str, value: str) -> None:
        self.stream(
            channel, "".join(f"[{number} {channel}] {line}\n" for line in value.splitlines())
        )

    def merge_result(self, code: int, result: View, tasks: tuple[CommandSpec, ...] = ()) -> None:
        if self.json_mode:
            error = None
            if code:
                error = {
                    "code": "interrupted" if code == 130 else "merge_failed",
                    "message": "Check the status of each task before retrying.",
                }
            self._json(result, error=error)
        elif not self.plain and sys.stdout.isatty():
            from refshell.merge_view import render_merge

            render_merge(Console(markup=False, highlight=False, emoji=False), result, tasks)
        else:
            Output.resource(self, result)

    def confirm_restart(self, rows: list[View]) -> bool:
        if self.json_mode or not sys.stdin.isatty() or not sys.stderr.isatty():
            return False
        for row in rows:
            print(_clean(f"{row['name']}  {row['argv']}"), file=sys.stderr)
        print(
            "Restart these containers? Services may be interrupted. [y/N] ",
            end="",
            flush=True,
            file=sys.stderr,
        )
        return sys.stdin.readline().strip().lower() in {"y", "yes"}

    def confirm_files(self, question: str, paths: list[str]) -> bool:
        if self.json_mode or not sys.stdin.isatty() or not sys.stderr.isatty():
            return False
        for path in paths:
            print("  " + _clean(path), file=sys.stderr)
        print(question + " [y/N] ", file=sys.stderr, end="", flush=True)
        return sys.stdin.readline().strip().lower() in {"y", "yes"}

    def stream(self, name: str, value: str) -> None:
        dest = sys.stdout if name == "stdout" else sys.stderr
        try:
            encoding = dest.encoding or "utf-8"
            text = value.replace("\r\n", "\n").replace("\r", "\n")
            dest.write(text.encode(encoding, errors="backslashreplace").decode(encoding))
            dest.flush()
        except (OSError, ValueError):
            # Keep draining the child if the terminal or a downstream pipe closes.
            return

    def capture(self, saved: Capture) -> None:
        if self.json_mode:
            error = None
            if saved.data.get("timed_out"):
                error = {"code": "timeout", "message": "Command timed out. Partial output saved."}
            elif saved.result.exit_code:
                error = {"code": "child_failed", "message": "Command failed. Output saved."}
            self._json({**saved.data, **asdict(saved.result), "items": saved.rows}, error=error)
            return
        if saved.rows:
            self.rows(saved.rows)
        elif not saved.streamed:
            self.child(saved.result)
        elif saved.result.truncated:
            print("Output truncated.", file=sys.stderr)
        if saved.data.get("timed_out"):
            print("Command timed out.", file=sys.stderr)
        aliases = saved.data["aliases"]
        assert isinstance(aliases, tuple | list)
        if screen := self.screen():
            screen.print()
            result_view.resource(screen, saved.data, "capture", "")
        else:
            print("Saved result", ", ".join(map(_clean, aliases)), file=sys.stderr)
        report = saved.data.get("resolution")
        if isinstance(report, dict):
            self.resource(report)

    def child(self, result: Result) -> None:
        if self.json_mode:
            error = None
            if result.exit_code:
                error = {
                    "code": "child_failed",
                    "message": "The command returned a nonzero exit code.",
                }
            self._json(asdict(result), error=error)
        else:
            for value, stream in ((result.stdout, sys.stdout), (result.stderr, sys.stderr)):
                if value:
                    stream.write("".join(c for c in value if c.isprintable() or c in "\n\t"))
            if result.truncated:
                print("Output truncated.", file=sys.stderr)
            if (
                self.command_name in ("run", "logs")
                and not self.plain
                and sys.stderr.isatty()
                and sys.stdout.isatty()
            ):
                screen = Console(stderr=True, markup=False, highlight=False, emoji=False)
                screen.print()
                result_view.details(
                    screen,
                    "Container Logs" if self.command_name == "logs" else "Command Result",
                    {
                        "reference": self.subject or None,
                        "status": "Succeeded" if result.exit_code == 0 else "Failed",
                        "exit_code": result.exit_code,
                        "truncated": result.truncated,
                    },
                )
                if self.subject:
                    result_view.suggest(screen, {}, self.subject, "logs")

    def report(self, report: Report, *, plain: bool) -> None:
        if self.json_mode:
            self._json(
                {
                    "checked_at": report.checked_at.isoformat(),
                    "checks": [asdict(check) for check in report.checks],
                }
            )
        elif plain or not sys.stdout.isatty():
            for check in report.checks:
                print(f"{check.name:<16} {check.status:<10} {check.detail}")
        else:
            # Rich's no_color alone still emits ANSI for bold and dim text.
            screen = Console(
                markup=False,
                highlight=False,
                emoji=False,
                color_system=None if os.getenv("NO_COLOR") else "auto",
            )
            result_view.heading(screen, "RefShell diagnostics")
            result_view.table(
                screen,
                ["Component", "Status", "Details"],
                [
                    [
                        Text(_clean(check.name)),
                        infrastructure.badge(check.status),
                        Text(_clean(check.detail)),
                    ]
                    for check in report.checks
                ],
            )
