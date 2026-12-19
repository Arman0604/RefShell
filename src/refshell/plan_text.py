"""Plain-language explanations for MERGE previews. Execution still uses the exact plan."""

import json
from datetime import datetime
from itertools import combinations
from pathlib import Path
from typing import TYPE_CHECKING

from refshell.execution.plans import CommandSpec, ExecutionPlan, conflicts

if TYPE_CHECKING:
    from refshell.execution.semantic import ProposalPlan


def _name(value: str) -> str:
    return json.dumps(value, ensure_ascii=False) if any(c.isspace() for c in value) else value


def _command(task: CommandSpec) -> str:
    op = task.operation
    if op in ("ls", "mkdir"):
        path = Path(task.argv[1])
        if path.is_relative_to(task.cwd):
            path = path.relative_to(task.cwd)
        return f"{op} {_name(str(path))}"
    if op == "git.switch":
        return "git switch " + task.argv[-1]
    if op == "docker.restart":
        return "docker restart " + (task.container.name if task.container else task.argv[-1])
    if op == "docker.health" and task.container:
        return f"Wait for {task.container.name} to be healthy (up to {task.timeout}s)"
    if op == "external":
        return (
            "Unrecognized command"
            if task.argv == ("<unregistered>",)
            else _name(Path(task.argv[0]).name)
        )
    if op == "npm.build":
        return "npm run build"
    return op.replace(".", " ")


def _why(a: CommandSpec, b: CommandSpec) -> str:
    if not a.writes and b.writes:
        a, b = b, a
    left, right = _command(a), _command(b)
    if a.operation == "mkdir" and b.operation == "ls":
        if Path(a.argv[1]) == Path(b.argv[1]):
            return f"'{right}' may fail if it runs before '{left}' creates the folder."
        return f"'{right}' could miss the new folder created by '{left}'."
    if a.operation == "docker.restart" and b.operation in ("npm.test", "npm.build"):
        target = a.container.name if a.container else a.argv[-1]
        return f"'{right}' needs {target} to be healthy after the restart."
    if a.operation == "docker.restart" and b.operation == "docker.ps":
        return f"'{right}' could show a temporary state during '{left}'."
    if a.operation == "git.switch" and not b.writes:
        return f"'{left}' can change files while '{right}' reads them."
    if a.writes and b.writes:
        return f"'{left}' and '{right}' can change the same resource."
    return f"'{left}' can change a resource while '{right}' reads it."


def _steps(tasks: list[CommandSpec], heading: str) -> list[str]:
    lines = ["", heading]
    lines.extend(f"  {i}. {_command(task)}" for i, task in enumerate(tasks, 1))
    if tasks[0].cwd != Path.cwd():
        lines.append(f"Working folder  {tasks[0].cwd}")
    return lines


def command_step(task: CommandSpec) -> tuple[str, str]:
    command = _command(task)
    if task.operation == "mkdir":
        return command, f'Create the "{Path(task.argv[1]).name}" folder.'
    purpose = {
        "ls": "List the contents of the folder.",
        "docker.restart": "Restart the selected container.",
        "docker.health": "Verify readiness before continuing.",
        "docker.ps": "List running containers.",
        "git.status": "Check the working tree for changes.",
        "git.switch": "Switch the working tree to the selected branch.",
        "npm.test": "Run the project tests.",
        "npm.build": "Build the project.",
    }
    return command, purpose.get(task.operation, "Effects unknown. Review before running.")


def reasons_for(plan: "ProposalPlan") -> list[str]:
    by_id = {s.step_id: s.task for s in plan.steps}
    reasons = [_why(by_id[h.before], by_id[h.after]) for h in plan.hazards]
    lines = list(reasons)
    if plan.blockers:
        for s in plan.steps:
            if s.uncertainty:
                reason = s.uncertainty
                if reason.startswith("Unknown npm script"):
                    reason = "Check the script and its required services in package.json."
                elif reason.startswith("No supported container healthcheck"):
                    reason = "Add a Docker healthcheck to verify the service is ready."
                elif "Run ref graph discover" in reason:
                    reason = "Run 'ref graph discover' in the project folder first."
                lines.append(f"  {_command(s.task)} - {reason}")
        for blocker in plan.blockers:
            if blocker.startswith("Potential availability conflict"):
                if not reasons:
                    lines.append("The tests may need the service while it restarts.")
            elif not blocker.startswith("Task "):
                lines.append(blocker)
    return lines


def saved(plan: "ProposalPlan", status: str, *, approving: bool = False) -> list[str]:
    reasons = reasons_for(plan)
    tasks = [step.task for step in plan.steps]
    if plan.blockers:
        lines = ["Plan blocked", *reasons]
        lines.append("Nothing ran. Resolve these issues and try again.")
    else:
        lines = ["Conflict detected" if reasons else "No conflicts detected", *reasons]
        if status != "pending":
            heading = f"Plan {status} ({plan.mode})"
        elif plan.mode == "parallel":
            heading = "Can run in parallel"
        elif plan.requested == "parallel":
            heading = "Recommended order (one at a time)"
        else:
            heading = "Requested order"
        lines.extend(_steps(tasks, heading))
    lines.append("")
    if approving:
        lines.append("Review the exact commands before approving")
    elif status == "pending":
        until = datetime.fromtimestamp(plan.expires).strftime("%H:%M:%S")
        lines.extend(
            [
                f"Nothing ran. This plan expires at {until} local time.",
                f"Review and run with 'ref apply {plan.digest[:12]}'.",
            ]
        )
    else:
        lines.append(f"Plan {plan.digest[:12]} | {status}")
    if plan.review != "Local policy only":
        lines.append(plan.review)
    else:
        lines[0] += " (checked locally)"
    return lines


def ordinary_reasons(plan: ExecutionPlan) -> list[str]:
    lines = []
    for a, b in combinations(plan.tasks, 2):
        if "unknown" not in (a.risk, b.risk) and conflicts((a, b)):
            lines.append(_why(a, b))
    for i, t in enumerate(plan.tasks, 1):
        if t.risk == "unknown":
            lines.append(f"Cannot verify what command {i} ({_command(t)}) might change.")
    return lines


def ordinary(plan: ExecutionPlan) -> list[str]:
    lines = ordinary_reasons(plan)
    if plan.blocked:
        lines.insert(0, "Parallel execution blocked. Nothing ran.")
        lines.append("Review the order with --sequential --dry-run.")
    else:
        lines.insert(0, "Review these commands" if lines else "No conflicts detected")
        lines.extend(
            _steps(
                list(plan.tasks),
                "Requested order" if plan.mode == "sequential" else "Can run in parallel",
            )
        )
        lines.append("Nothing ran.")
    return lines
