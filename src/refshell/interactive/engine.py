"""Run a reviewed stage at a time. Never pass a model response to a launcher."""

import hashlib
import json
import os
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from refshell import cli
from refshell.adapters import docker, git, launch
from refshell.adapters import filesystem as fs
from refshell.console import Output
from refshell.core import locations, operations
from refshell.core.models import Collection, CommandResult, FileLocation, Record, RefError, Resource
from refshell.core.organization import Organization
from refshell.core.references import describe
from refshell.core.selectors import Selector
from refshell.core.storage import identity_key
from refshell.execution import effects, ledger, plans, runner
from refshell.interactive.catalog import CATALOG, Plan, Step
from refshell.interactive.dispatch import Display, commands, remember
from refshell.interactive.intent import arguments, render
from refshell.interactive.tools import Context


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def number(row: Record) -> str:
    for alias in row.aliases:
        if alias[1:].isdigit():
            return alias
    raise RefError("missing_reference", "This reference is no longer available.", 3)


def describe_target(item: Resource) -> str:
    if isinstance(item, FileLocation):
        return f"{item.file.path}:{item.line}:{item.column}"
    return (
        str(
            getattr(item, "path", None)
            or getattr(item, "url", None)
            or getattr(item, "name", None)
            or item.kind
        )
        + "  "
        + str(getattr(item, "id", ""))
    )


def selection(ctx: Context, pattern: str) -> list[Resource]:
    session = docker.Session.connect()
    result = session.listing("container")
    if result.exit_code or result.truncated:
        raise RefError("docker_unavailable", "Cannot verify the Docker selection.", 4)
    selector = Selector.build("container", pattern, None)
    live = [obj for obj, _ in session.rows("container", result)]
    records = ctx.refs.store.discovered(live)
    items: list[Resource] = [
        obj for obj, row in zip(live, records, strict=True) if selector.matches(row)
    ]
    if not items or len(items) > 100:
        raise RefError("intent_limit", "Choose a pattern matching 1 to 100 containers.", 6)
    return items


def snapshot(ctx: Context, step: Step) -> tuple[Record | None, list[Resource], str | None]:
    fs.properties(ctx.state.cwd)
    row = ctx.validate(step)
    items: list[Resource] = []
    name = step.name
    if step.operation in ("pin", "endpoint"):
        ctx.refs.store.check_name(name, False)
        items = [
            ctx.refs.resolve_pin(
                ("endpoint:" if step.operation == "endpoint" else "") + (step.value or "")
            )
        ]
    elif step.operation == "select":
        ctx.refs.store.check_name(name, False)
        items = selection(ctx, step.value or "")
    elif step.operation == "resolve":
        assert row and isinstance(row.resource, CommandResult)
        report, found = locations.resolve(ctx.refs, row.resource, lambda *_: False)
        if report["unresolved"] or not found:
            from refshell.core.references import PartialResult

            raise PartialResult(
                report, "No complete set of verified locations. Review ref resolve."
            )
        items.extend(found)
        if name:
            ctx.refs.store.check_name(name, False)
        else:
            name = None if ctx.refs.store.alias_target("failedFiles") else "failedFiles"
    elif row:
        items = (
            [r.resource for r in ctx.refs.store.members(row.resource)]
            if isinstance(row.resource, Collection)
            else [row.resource]
        )
    return row, items, name


def stage(ctx: Context, step: Step, now: datetime, out: Output) -> tuple[int, Record | None]:
    op = step.operation
    refs = ctx.refs
    root = ctx.state.cwd
    store = refs.store
    row, items, name = snapshot(ctx, step)
    fixed = step.model_copy(update={"target": number(row)}) if row and op != "forget" else step
    args = arguments(fixed, ctx, now)
    if op == "resolve":
        args = args[:-2] + (["--save", name] if name else [])
    details = [render(args), *[describe_target(i) for i in items]]
    if op == "resolve" and not name:
        details.append("Save a new numbered collection. Keep the existing @failedFiles.")
    effect = None
    parallel = None
    extra = ""
    if op == "mkdir":
        effect = effects.resolve(refs, root, args, 1, 60, "cli")
        if effect.task.operation != "mkdir" or effect.uncertainty:
            raise RefError("intent_scope", "Choose a new folder in this project.", 5)
        details = [" ".join(args), effect.task.argv[1]]
        extra = effect.model_dump_json()
    if op in {"capture", "run_check", "capture_check"}:
        if name:
            store.check_name(name, False)
        check = ["npm", "test"] if op == "capture" else ["git", "status"]
        effect = effects.resolve(refs, root, check, 1, 60, "cli")
        if effect.uncertainty or not effect.task.tool or effect.task.risk == "unknown":
            raise RefError("test_contract", effect.uncertainty or "Cannot verify this test.", 5)
        if op == "capture" and list(effect.task.argv[1:]) != args[args.index("--") + 2 :]:
            raise RefError("stale_plan", "Test contract changed.", 3)
        effects.validate_step(store, root, effect, preflight=True)
        details.extend([effect.task.tool.path, *effect.preconditions])
        extra = effect.model_dump_json()
    if op in {"merge", "list_pair"}:
        parallel = plans.plan(
            refs,
            [plans.split_command(s) for s in args[1:3]],
            "parallel",
            4,
            60,
            ctx.root,
            False,
            None,
            False,
            False,
        )
        if parallel.blocked or any(task.risk == "unknown" for task in parallel.tasks):
            raise RefError(
                "merge_conflict",
                "Cannot verify independent effects. Review ref merge --dry-run.",
                5,
            )
        for task in parallel.tasks:
            if task.guard and not (task.cwd / task.argv[1]).resolve().is_relative_to(ctx.root):
                raise RefError("intent_scope", "Folder outside the project.", 5)
            details.append(json.dumps(task.argv))
        extra = parallel.digest

    def signature(record: Record | None, targets: list[Resource], alias: str | None) -> str:
        return digest(
            json.dumps(
                [
                    identity_key(root),
                    str(record.resource.resource_id) if record else None,
                    step.model_dump(),
                    args,
                    alias,
                    [identity_key(i) for i in targets],
                    details,
                    extra,
                ],
                sort_keys=True,
            )
        )

    proof = signature(row, items, name)
    created = time.time()
    expires = created + 120
    body = json.dumps(
        dict(
            kind="intent",
            session=ctx.state.session_id,
            operation=op,
            nonce=str(uuid4()),
            created=created,
            expires=expires,
            fingerprint=proof,
        ),
        sort_keys=True,
    )
    key = digest(body)
    if not out.confirm_files(f"Approve {CATALOG[op].effect} ({key[:12]}, 2 minutes)?", details):
        raise RefError("approval_refused", "Cancelled. No further steps started.", 5)
    with store.connect(write=True) as db:
        db.execute(
            "INSERT INTO plans (plan_id,body,created,expires,status) VALUES(?,?,?,?,'pending')",
            (key, body, created, expires),
        )
    ledger.claim(store, key, body, created, expires)
    status = "invalidated"
    saved = None
    code = 0
    try:
        if signature(*snapshot(ctx, step)) != proof:
            raise RefError("stale_plan", "The reviewed targets changed.", 3)
        if effect:
            plans.validate(refs, effect.task, root)
            effects.validate_step(store, root, effect)
        if time.time() >= expires:
            raise RefError("approval_expired", "Approval expired.", 5)
        status = "failed"
        if op == "mkdir":
            assert effect
            runner._builtin(effect.task)
            out.message("created", effect.task.argv[1])
        elif effect:
            tool = effect.task.tool
            assert tool
            argv = list(effect.task.argv)
            env = {
                k: v
                for k, v in os.environ.items()
                if k.upper() in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG"}
            }
            if effect.task.repo:
                env = git.environment()
            if op == "run_check":
                result = launch.run(tool, argv[1:], 60, env=env)
                out.child(result)
                code = result.exit_code
                status = "failed" if code else "succeeded"
                return code, None
            capture = operations.capture(
                refs,
                "@" + name if name else None,
                argv,
                False,
                60,
                checked_run=lambda: launch.run(tool, argv[1:], 60, env=env),
            )
            out.capture(capture)
            remember(ctx.state, capture.data)
            if capture.item.timed_out:
                raise RefError("test_timeout", "Test timed out. No further steps started.", 6)
            aliases = capture.data["aliases"]
            assert isinstance(aliases, tuple)
            saved = ctx.lookup(aliases[0])
            code = capture.result.exit_code
        elif parallel:
            code, report = runner.execute(
                refs, parallel, lambda p: p.digest == extra, out.merge_stream
            )
            out.merge_result(code, report, parallel.tasks)
        elif op in ("select", "resolve", "endpoint", "pin"):
            if op in ("select", "resolve"):
                saved = store.save(Collection(count=len(items)), name, members=items)
            else:
                saved = store.save(items[0], name)
            view = describe(saved)
            remember(ctx.state, view)
            if op == "pin":
                out.pinned(view, name)
            else:
                out.resource(view)
        elif op == "tag" and row:
            out.tagged(
                Organization(store).tag(
                    number(row),
                    (step.value or "").split(","),
                    remove=False,
                    members=isinstance(row.resource, Collection),
                    confirm=lambda *_: True,
                )
            )
        elif op == "open" and row:
            out.resource(refs.open(number(row), None, None, lambda *_: True))
        elif op == "created":
            from refshell.timeline.service import query

            report_data = query(store, ".", since=args[3], until=args[5], clock=lambda: now)
            report_data.events = [
                e.model_copy(update={"changes": [c for c in e.changes if c.change == "A"]})
                for e in report_data.events
                if any(c.change == "A" for c in e.changes)
            ]
            report_data.current_changes = []
            report_data.coverage.notes.append("Only dated additions from the available history.")
            out.timeline(report_data)
        elif op == "timeline" and step.name and "--ai" not in args:
            from refshell.ai.timeline import GAPS, collect
            from refshell.console import _clean
            from refshell.timeline.service import query

            query_args = dict(zip(args[2:-1:2], args[3:-1:2], strict=True))
            timeline = query(
                store,
                args[1],
                last=query_args.get("--last"),
                since=query_args.get("--since"),
                until=query_args.get("--until"),
                include_all=True,
                clock=lambda: now,
            )
            subject = (
                "backend database connection impact" if step.name == "connection" else "failure"
            )
            evidence = collect(store, fs.local(Path(timeline.coverage.target)), timeline, subject)
            out.timeline(timeline)
            lines = ["Current graph links are clues. Cause is unknown."]
            for eid, source, relation, dest in list(evidence.paths.values())[:6]:
                ref = evidence.events[eid].event_id[:8]
                lines.append(_clean(f"  [{ref}] {source} {relation} {dest}"))
            lines.extend("  " + GAPS[gap] for gap in evidence.gaps)
            if screen := out.screen():
                from refshell.result_view import explanation

                explanation(screen, "Local investigation", lines)
            else:
                print("Local investigation. " + "\n".join(lines))
        else:
            code = cli.invoke(args, Display(ctx.state), commands())
        status = "failed" if code else "succeeded"
        return code, saved
    except KeyboardInterrupt:
        status = "interrupted"
        raise
    finally:
        ledger._finish(store, key, status, str(saved.resource.resource_id) if saved else None)


def execute(plan: Plan, ctx: Context, now: datetime, out: Output) -> int:
    if any(CATALOG[s.operation].approval for s in plan.steps) and not out.interactive():
        raise RefError("approval_refused", "Review this request in an interactive terminal.", 5)
    results: dict[int, Record] = {}
    exit_code = 0
    for index, step in enumerate(plan.steps, 1):
        if step.binding:
            source = results.get(step.binding.producer)
            if not source or str(ctx.lookup(number(source)).resource.resource_id) != str(
                source.resource.resource_id
            ):
                raise RefError("missing_result", "A required result is unavailable.", 3)
            step = Step(
                operation=step.operation, target=number(source), value=step.value, name=step.name
            )
        if CATALOG[step.operation].approval:
            code, saved = stage(ctx, step, now, out)
            if saved:
                results[index] = saved
        else:
            row = ctx.validate(step)
            fixed = step.model_copy(update={"target": number(row)}) if row else step
            code = cli.invoke(
                arguments(fixed, ctx, now), out if out.json_mode else Display(ctx.state), commands()
            )
        if code:
            if (
                step.operation != "capture"
                or index >= len(plan.steps)
                or plan.steps[index].operation != "resolve"
            ):
                return code
            exit_code = code
    return exit_code
