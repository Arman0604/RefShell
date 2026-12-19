"""Single-use SQLite plans. Never hold a database lock while prompting or running."""

import asyncio
import hashlib
import re
import time
from collections.abc import Callable

from pydantic import ValidationError

from refshell.core.models import RefError
from refshell.core.references import References, View
from refshell.core.storage import Store
from refshell.execution import effects, plans, runner
from refshell.execution.semantic import ProposalPlan


def save(store: Store, plan: ProposalPlan) -> None:
    with store.connect(write=True) as db:
        db.execute(
            "INSERT INTO plans (plan_id,body,created,expires,status) VALUES(?,?,?,?,?)",
            (
                plan.digest,
                plan.model_dump_json(),
                plan.created,
                plan.expires,
                "blocked" if plan.blockers else "pending",
            ),
        )


def load(store: Store, plan_id: str) -> tuple[ProposalPlan, str, str | None]:
    with store.connect(write=True) as db:
        if re.fullmatch(r"[0-9a-f]{12,63}", plan_id):
            matches = db.execute(
                "SELECT plan_id FROM plans WHERE plan_id GLOB ? LIMIT 2", (plan_id + "*",)
            ).fetchall()
            if len(matches) > 1:
                raise RefError("ambiguous_plan", "More than one plan matches. Use the full ID.", 3)
            if matches:
                plan_id = matches[0][0]
        row = db.execute(
            "SELECT body,status,result_id FROM plans WHERE plan_id=?", (plan_id,)
        ).fetchone()
        if not row:
            raise RefError("missing_plan", "Plan not found. Use the full plan ID.", 3)
        raw, status, result = row
        if hashlib.sha256(raw.encode()).hexdigest() != plan_id:
            raise RefError("invalid_plan", "Stored plan content changed.", 5)
        try:
            plan = ProposalPlan.model_validate_json(raw)
        except ValidationError:
            raise RefError("invalid_plan", "Invalid plan contents.", 5) from None
        if plan.digest != plan_id:
            raise RefError("invalid_plan", "Plan representation changed.", 5)
        if status == "pending" and plan.expires <= time.time():
            status = "expired"
            db.execute("UPDATE plans SET status='expired' WHERE plan_id=?", (plan_id,))
    return plan, status, result


def _finish(store: Store, plan_id: str, status: str, result: str | None = None) -> None:
    with store.connect(write=True) as db:
        db.execute(
            "UPDATE plans SET status=?,result_id=? WHERE plan_id=? AND status='running'",
            (status, result, plan_id),
        )


def claim(store: Store, plan_id: str, body: str, created: float, expires: float) -> None:
    """Claim an exact, unexpired preview once for either execution service."""
    with store.connect(write=True) as db:
        now = time.time()
        if now >= expires or now < created:
            raise RefError("approval_expired", "Plan expired. Create a new plan.", 5)
        if (
            hashlib.sha256(body.encode()).hexdigest() != plan_id
            or db.execute(
                "UPDATE plans SET status='running',approved=? WHERE plan_id=? AND status='pending' "
                "AND body=? AND expires=? AND created=? AND expires>?",
                (now, plan_id, body, expires, created, now),
            ).rowcount
            != 1
        ):
            raise RefError("plan_unavailable", "Plan changed or was already claimed.", 5)


def apply(
    refs: References,
    plan_id: str,
    approve: Callable[[ProposalPlan, str], bool],
    emit: runner.Emit | None,
) -> tuple[int, View]:
    plan, status, _ = load(refs.store, plan_id)
    plan_id = plan.digest
    if status == "expired":
        raise RefError("approval_expired", "Plan expired. Create a new plan.", 5)
    if status != "pending" or plan.blockers or any(s.task.risk == "unknown" for s in plan.steps):
        raise RefError("plan_unavailable", "Plan is blocked, invalidated or already claimed.", 5)
    if not approve(plan, "approve " + plan_id[:12]):
        raise RefError("approval_refused", "Interactive approval is required. Nothing started.", 5)
    claim(refs.store, plan_id, plan.model_dump_json(), plan.created, plan.expires)

    state = "invalidated"
    result = None
    try:
        refs.store.check_name(plan.save, plan.replace)
        if plan.save and refs.store.alias_target(plan.save) != plan.alias_target:
            raise RefError("stale_plan", "Result alias changed since preview.", 3)
        for step in plan.steps:
            plans.validate(refs, step.task, plan.root)
            effects.validate_step(refs.store, plan.root, step, preflight=True)
        execution = plans.ExecutionPlan(
            tasks=tuple(s.task for s in plan.steps),
            mode=plan.mode,
            workers=plan.workers,
            cwd_identity=plan.root,
            conflicts=(),
            save=plan.save,
            save_output=plan.save_output,
            replace=plan.replace,
            expires=time.monotonic() + plan.expires - time.time(),
        )
        run = runner.Run(refs, execution, emit)
        run.plan_id = plan_id
        run.alias_guard = (plan.alias_target,)

        def check(task: plans.CommandSpec) -> None:
            latest, active, _ = load(refs.store, plan_id)
            if active != "running" or latest != plan or plan.expires <= time.time():
                raise RefError("stale_plan", "Plan expired or changed. Stopping.", 5)
            step = next(s for s in plan.steps if s.task == task)
            effects.validate_step(refs.store, plan.root, step)

        run.before_step = check
        state = "failed"
        try:
            asyncio.run(run.schedule())
        except KeyboardInterrupt:
            run.interrupted = True
        code, data = run.persist()
        state = "interrupted" if code == 130 else "failed" if code else "succeeded"
        result = str(data["resource_id"])
        data["plan_id"] = plan_id
        return code, data
    finally:
        _finish(refs.store, plan_id, state, result)
