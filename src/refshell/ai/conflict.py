"""Two bounded proposals over opaque task and effect IDs. No executable model text."""

import asyncio
import json
from collections.abc import Callable

from refshell.ai import cloud, workflow
from refshell.ai.contracts import Findings, Provider, Schedule
from refshell.core.models import RefError
from refshell.execution.semantic import ProposalPlan


def payloads(plan: ProposalPlan) -> tuple[str, str]:
    # Repeated resource properties share a per-request ordinal. Never send names or argv.
    tokens: dict[str, int] = {}

    def ids(values: tuple[str, ...]) -> list[int]:
        return [tokens.setdefault(v, len(tokens) + 1) for v in values]

    facts = [
        {
            "id": s.step_id,
            "op": s.task.operation,
            "reads": ids(s.task.reads),
            "writes": ids(s.task.writes),
            "requires": ids(tuple("availability:" + a.target.id for a in s.requires)),
        }
        for s in plan.steps
        if not s.added
    ]
    evidence = {
        "tasks": sorted(facts, key=lambda t: int(str(t["id"]))),
        "overlap_pairs": [[h.before, h.after] for h in plan.hazards if h.reason == "overlap"],
    }
    schedule = {
        "mode": plan.mode,
        "steps": [
            {"step_id": s.step_id, "op": s.task.operation}
            for s in sorted(plan.steps, key=lambda s: s.step_id)
        ],
        "precedence": plan.precedence,
    }
    return json.dumps(evidence), json.dumps(schedule)


async def _reason(plan: ProposalPlan, provider: Provider, inputs: tuple[str, str]) -> ProposalPlan:
    size = sum(len(s.encode()) for s in inputs)
    size += sum(len(json.dumps(t.model_json_schema())) + 768 for t in (Findings, Schedule))
    if size > workflow.MAX_INPUT_BYTES or workflow.MAX_CALLS < 2:
        raise RefError("ai_budget", "Conflict analysis exceeds the request budget.", 6)
    async with asyncio.timeout(workflow.CALL_SECONDS):
        findings = Findings.model_validate(await provider.ask(Findings, inputs[0]), strict=True)
    if len(findings.hazards) != len(plan.hazards) or set(findings.hazards) != set(plan.hazards):
        raise RefError("unverified_hazards", "Model and local evidence disagree. No execution.", 5)
    async with asyncio.timeout(workflow.CALL_SECONDS):
        order = Schedule.model_validate(await provider.ask(Schedule, inputs[1]), strict=True)
    return plan.ordered(order)


def review(
    plan: ProposalPlan,
    provider: str,
    model: str | None,
    prompt: Callable[[], str],
    approve: cloud.Approve,
) -> ProposalPlan:
    label, model, key_name = cloud.select(provider, model)
    connect = cloud.prepare(label, model, key_name, prompt)
    inputs = payloads(plan)
    notice = (
        f"Send MERGE facts for {plan.root.path} to {label} ({model})? "
        "Two requests maximum. Charges may apply. Only operation types, task IDs, "
        "property IDs and dependency ordering. This does not approve execution. " + " ".join(inputs)
    )
    if not cloud.check(approve, notice, "send"):
        raise RefError("ai_consent", "Cloud review declined. No commands started.", 5)
    result = asyncio.run(workflow.guarded(lambda: _reason(plan, connect(), inputs)))
    return result.model_copy(update={"review": f"{label} ({model}) and local policy"})
