"""Build an immutable, local execution envelope. Models may only order its IDs."""

import hashlib
import time
from itertools import combinations
from pathlib import Path
from typing import Literal

from refshell.ai.contracts import Action, Contract, Hazard, Schedule
from refshell.core.models import Local, RefError
from refshell.core.privacy import redact
from refshell.core.references import References, View
from refshell.execution import effects, plans
from refshell.execution.effects import EffectSpec
from refshell.graph.discovery import project


class ProposalPlan(Contract):
    version: Literal[1] = 1
    root: Local
    requested: plans.Mode
    mode: plans.Mode
    workers: int
    steps: tuple[EffectSpec, ...]
    hazards: tuple[Hazard, ...]
    precedence: tuple[tuple[int, int], ...]
    blockers: tuple[str, ...]
    review: str
    save: str | None
    replace: bool
    alias_target: str | None
    save_output: bool
    created: float
    expires: float

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()

    def preview(self) -> View:
        rows = []
        previous = None
        for s in self.steps:
            rows.append(
                {
                    **s.task.preview(),
                    "step_id": s.step_id,
                    "added": s.added,
                    "after": [previous] if previous and self.mode == "sequential" else [],
                    "preconditions": s.preconditions + ((f"HEAD {s.head}",) if s.head else ()),
                    "postconditions": s.postconditions,
                    "uncertainty": s.uncertainty,
                    "evidence": [f"{Path(f.file.path).name} sha256 {f.sha256}" for f in s.files]
                    + [
                        f"{a.target.name} ({a.target.id}) observed edge {a.edge_id}, "
                        f"evidence {a.evidence_id}, expires {a.expires}"
                        for a in ((s.changes,) if s.changes else s.requires)
                    ],
                }
            )
            previous = s.step_id
        return {
            "plan_id": self.digest,
            "requested_mode": self.requested,
            "mode": self.mode,
            "workers": self.workers,
            "tasks": rows,
            "blocked": bool(self.blockers),
            "blockers": self.blockers,
            "hazards": [h.model_dump() for h in self.hazards],
            "analysis": self.review,
            "approval_required": True,
            "expires_at": self.expires,
            "save": self.save,
            "replace": self.replace,
            "alias_target": self.alias_target,
            "save_output": self.save_output,
        }

    def ordered(self, schedule: Schedule) -> "ProposalPlan":
        lookup = {s.step_id: s for s in self.steps}
        ids = [action.step_id for action in schedule.steps]
        if set(ids) != set(lookup) or len(ids) != len(lookup):
            raise RefError("invalid_plan", "Planner added, omitted or repeated a step.", 5)
        for i, action in enumerate(schedule.steps):
            expected = [ids[i - 1]] if i and self.mode == "sequential" else []
            if action.after != expected:
                raise RefError("invalid_plan", "Unsupported or cyclic step dependencies.", 5)
        if any(ids.index(a) >= ids.index(b) for a, b in self.precedence):
            raise RefError("invalid_plan", "Planner violated a required dependency.", 5)
        return self.model_copy(update={"steps": tuple(lookup[k] for k in ids)})


def _order(steps: list[EffectSpec], pairs: list[tuple[int, int]], mode: plans.Mode) -> Schedule:
    remaining = {s.step_id for s in steps}
    actions: list[Action] = []
    while remaining:
        ready = sorted(k for k in remaining if not any(b == k and a in remaining for a, b in pairs))
        if not ready:
            raise RefError("invalid_plan", "Conflicting goals require a different order.", 5)
        previous = [actions[-1].step_id] if mode == "sequential" and actions else []
        actions.append(Action(step_id=ready[0], after=previous))
        remaining.remove(ready[0])
    return Schedule(steps=actions)


def build(
    refs: References,
    rows: list[list[str]],
    mode: plans.Mode,
    workers: int,
    timeout: int,
    cwd: Path,
    from_file: bool,
    save: str | None,
    replace: bool,
    save_output: bool,
) -> ProposalPlan:
    if not 2 <= len(rows) <= 8:
        raise RefError("command_count", "AI planning supports two to eight commands.")
    root = project(cwd)
    if redact(root.path) != root.path or (save and redact(save) != save):
        raise RefError("sensitive_plan", "Choose a non-sensitive project and result name.", 5)
    refs.store.check_name(save, replace)
    steps = [
        effects.resolve(refs, root, row, i, timeout, "json" if from_file else "cli")
        for i, row in enumerate(rows, 1)
    ]
    blockers = [f"Task {s.step_id}. {s.uncertainty}" for s in steps if s.uncertainty]
    hazards = []
    pairs = [(i, i + 1) for i in range(1, len(steps))] if mode == "sequential" else []
    checks: dict[int, int] = {}
    for left, right in combinations(steps, 2):
        if left.task.risk == "unknown" or right.task.risk == "unknown":
            continue
        first, second = left, right
        if not first.task.writes and second.task.writes:
            first, second = second, first
        a, b = first.task, second.task
        if not plans.conflicts((a, b)):
            continue
        x, y = first.step_id, second.step_id
        reason: Literal["availability", "worktree", "overlap"] = "overlap"
        if first.changes and first.changes in second.requires:
            reason = "availability"
            if not first.changes.healthcheck:
                hazards.append(Hazard(before=x, after=y, reason=reason))
                continue
            if x not in checks:
                checks[x] = len(steps) + 1
                steps.append(effects.readiness(checks[x], first))
                pairs.append((x, checks[x]))
            pairs.append((checks[x], y))
        elif a.operation == "git.switch" and b.operation in ("npm.build", "npm.test"):
            reason = "worktree"
        elif (
            a.writes
            and b.writes
            and ("git.switch" in (a.operation, b.operation) or a.argv == b.argv)
        ):
            blockers.append(f"Tasks {x} and {y} have competing writes. Choose one goal.")
        hazards.append(Hazard(before=x, after=y, reason=reason))
        if mode == "parallel":
            pairs.append((x, y))
        elif x > y and reason in ("availability", "worktree"):
            blockers.append(
                "Requested order conflicts with prerequisites. Choose the order explicitly."
            )
    if (
        blockers
        and any(s.task.operation == "npm.test" for s in steps)
        and any(s.task.operation == "docker.restart" for s in steps)
    ):
        blockers.append(
            "Potential availability conflict. Verify the test contract, graph and healthcheck."
        )
    actual: plans.Mode = "sequential" if hazards or mode == "sequential" else "parallel"
    now = time.time()
    result = ProposalPlan(
        root=root,
        requested=mode,
        mode=actual,
        workers=1 if actual == "sequential" else workers,
        steps=tuple(steps),
        hazards=tuple(hazards),
        precedence=tuple(pairs),
        blockers=tuple(blockers),
        review="Local policy only",
        save=save,
        replace=replace,
        alias_target=refs.store.alias_target(save) if save and replace else None,
        save_output=save_output,
        created=now,
        expires=now + 120,
    )
    if blockers:
        return result
    return result.ordered(_order(steps, pairs, actual))
