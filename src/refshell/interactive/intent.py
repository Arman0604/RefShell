"""Shared entry point for one-shot requests and prompt turns."""

import re
import time as timer
from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta

from pydantic import ValidationError

from refshell.adapters import filesystem as fs
from refshell.console import Output, _clean
from refshell.core.models import DockerObject, RefError
from refshell.core.references import References, View
from refshell.interactive.catalog import (
    CATALOG,
    Plan,
    Question,
    Response,
    Step,
    Unsupported,
    single,
)
from refshell.interactive.dispatch import validate_shape
from refshell.interactive.session import Remembered, State
from refshell.interactive.tools import Context


def read_request(text: str, ctx: Context, out: Output) -> Response:
    from refshell.interactive.language import match

    local = match(text, ctx)
    if local is not None:
        return local
    lower = text.casefold()
    if lower in {
        "saved refs",
        "saved references",
        "show all my saved references",
        "list references",
    }:
        return single("list")
    if lower == "project graph" or "relationship graph" in lower:
        return single("graph")
    from refshell.interactive.semantic import predict

    prediction = predict(text, ctx)
    if prediction is not None:
        return prediction
    if not ctx.state.provider:
        return Unsupported(
            message="I couldn't identify one supported request. Try 'inspect @2', "
            "'list', or type help for examples."
        )
    from refshell.ai.intent import interpret

    return interpret(text, ctx, out)


def period(value: str, now: datetime) -> list[str]:
    if value not in ("today", "yesterday"):
        return ["--last", value]
    today = now.astimezone().date()
    end = datetime.combine(today, time.min)
    start = end - timedelta(days=1) if value == "yesterday" else end
    until = end - timedelta(microseconds=1) if value == "yesterday" else now
    return [
        "--since",
        start.astimezone(UTC).isoformat(),
        "--until",
        until.astimezone(UTC).isoformat(),
    ]


def arguments(step: Step, ctx: Context, now: datetime) -> list[str]:
    op = step.operation
    value = step.value or ""
    name = step.name or ""
    target = step.target or (
        f"<step-{step.binding.producer}.{step.binding.field}>" if step.binding else ""
    )
    if op in {"doctor", "forget", "untag"}:
        return [op, *([target] if target else []), *([value] if value else [])]
    if op in {"help", "version"}:
        return ["--" + op]
    if op == "show":
        return ["show", target + ("." + value if value else "")]
    if op in {"ls", "ls_save"}:
        return ["ls", target or ".", *(["--save", name] if name else [])]
    if op == "mkdir":
        return ["mkdir", value]
    if op == "pin_remote":
        if value.startswith("aws:"):
            locator, region = value.rsplit(":", 1)
            return ["pin", locator, "--region", region, "--as", name]
        return ["pin", value, "--as", name]
    if op in {"inspect_aws", "inspect_pod"}:
        return ["inspect", target]
    if op in {"scan_aws", "scan_pod"}:
        return ["graph", "discover", "--no-runtime", "--" + op.removeprefix("scan_"), target]
    if op == "browse":
        scope = "--namespace" if value == "pod" else "--region"
        return ["select", "--type", value, *([scope, name] if name else [])]
    if op == "group":
        return ["group", "create", name, "--from", target]
    if op.startswith("meta_"):
        return ["meta", op.removeprefix("meta_"), target, value, *([name] if name else [])]
    if op == "scan":
        return ["graph", "discover", "--project", ".", "--no-runtime"]
    if op == "ai_preview":
        return ["ai", "discover", "--preview", "--no-runtime"]
    if op == "track":
        return ["track", ".", "--metadata-only"]
    if op == "track_status":
        return ["track-status", "."]
    if op in {"privacy", "purge_preview"}:
        return ["privacy", "inspect" if op == "privacy" else "purge", "."]
    if op in {"plan_show", "apply"}:
        return ["plan", "show", value] if op == "plan_show" else ["apply", value]
    if op == "restart_preview":
        return ["restart", target, "--dry-run"]
    if op in {"run_check", "capture_check"}:
        return [op.removesuffix("_check"), *(["@" + name] if name else []), "--", "git", "status"]
    if op == "list_pair":
        return ["merge", "ls " + value, "ls " + name, "--parallel"]
    if op == "folder_conflict":
        return ["merge", "ls " + value, "mkdir " + value, "--parallel", "--ai", "--dry-run"]
    if op == "logs":
        return ["logs", target, *(["--tail", value] if value else [])]
    if op in {"open", "inspect", "dependents", "dependencies"}:
        return [op, target]
    if op == "list":
        return ["list"]
    if op == "graph":
        return ["graph", "show", "--project", "."]
    if op == "pin":
        return ["pin", value, "--as", name]
    if op == "endpoint":
        return ["pin", "endpoint:" + value]
    if op == "select":
        return ["select", "--type", "container", "--name", value, "--save", name]
    if op == "follow":
        return ["follow", target, "--to", value, *(["--save", name] if name else [])]
    if op == "enrich":
        return ["enrich", target, "--with", value]
    if op in ("tag", "note"):
        row = ctx.lookup(target) if step.target else None
        members = op == "tag" and (step.binding or (row and row.resource.kind == "collection"))
        return [
            op,
            target,
            *(["--tag"] if op == "tag" and "," in value else []),
            value,
            *(["--members"] if members else []),
        ]
    if op == "meta":
        return ["meta", "set", target, "environment", value]
    if op == "find":
        return ["find", "--tag", value]
    if op == "impact":
        resource = ctx.lookup(target).resource
        if not isinstance(resource, DockerObject) or resource.kind != "container":
            raise RefError("intent_kind", "Choose a pinned container for the impact query.")
        return ["ai", "impact", "docker stop " + resource.name]
    if op == "resolve":
        return ["resolve", target, "--type", "file", "--save", name or "<new collection>"]
    if op == "capture":
        from refshell.execution.effects import _script

        try:
            args, _, _ = _script(ctx.root, "test")
        except (ValueError, KeyError, TypeError, OSError, RefError, RecursionError):
            raise RefError(
                "test_contract",
                "No verified test contract. Configure a supported test or use ref capture.",
                5,
            ) from None
        return ["capture", *(["@" + name] if name else []), "--", "node", *args]
    if op == "merge":
        rows = (
            ["docker ps", "git status"]
            if value == "docker_git"
            else ["ls Downloads", "mkdir " + value.split(":")[1]]
        )
        return ["merge", *rows, "--parallel"]
    cloud = ["--provider", ctx.state.provider] if ctx.state.provider else []
    if ctx.state.model:
        cloud += ["--model", ctx.state.model]
    if op == "conflict":
        if value == "switch_build":
            rows = ["git switch " + name, "npm run build"]
        elif value == "restart_test":
            rows = ["docker restart " + name, "npm test"]
        else:
            rows = ["docker restart " + arg for arg in name.split(",")]
        return ["merge", *rows, "--parallel", "--ai", "--dry-run", *cloud]
    if op == "discover":
        return [
            "ai",
            "discover",
            "--project",
            ".",
            *(cloud if ctx.state.provider else ["--preview"]),
        ]
    if op == "created":
        return ["timeline", ".", *period("today", now)]
    if op == "timeline":
        focus = {
            "failure": "Why is the service failing?",
            "connection": "What could affect the backend database connection?",
        }
        review = ["--ai", *cloud] if cloud else ["--all"]
        if name and cloud:
            review += ["--question", focus[name]]
        return ["timeline", target or ".", *period(value, now), *review]
    raise RefError("unsupported", "Unsupported operation.")


def render(args: list[str]) -> str:
    def quote(s: str) -> str:
        return s if re.fullmatch(r"[A-Za-z0-9_./:-]+", s) else "'" + s.replace("'", "''") + "'"

    return "ref " + " ".join(map(quote, args))


def plan_view(plan: Plan, ctx: Context, now: datetime) -> View:
    rows = []
    for index, step in enumerate(plan.steps, 1):
        ctx.validate(step)
        argv = arguments(step, ctx, now)
        spec = CATALOG[step.operation]
        if step.operation != "mkdir":
            validate_shape(argv)
        rows.append(
            {
                "step": index,
                "operation": step.operation,
                "command": " ".join(argv) if step.operation == "mkdir" else render(argv),
                "effect": spec.effect,
                "approval_required": spec.approval,
                "binding": step.binding.model_dump() if step.binding else None,
            }
        )
    return {"kind": "plan", "cwd": str(ctx.root), "steps": rows}


def ask(
    text: str,
    state: State,
    refs: References,
    out: Output,
    dry: bool,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> int:
    if not text.strip() or len(text) > 1024 or not text.isprintable():
        raise RefError("invalid_request", "Enter one request of up to 1024 characters.")
    ctx = Context(state, refs)
    fs.properties(state.cwd)
    try:
        result = read_request(text.strip(), ctx, out)
        if isinstance(result, Question) and result.choices and out.interactive():
            state.pending = tuple(
                Remembered(a, str(ctx.lookup(a).resource.resource_id), ctx.lookup(a).resource.kind)
                for a in result.choices
            )
            deadline = timer.monotonic() + 120
            try:
                print(_clean(result.message))
                for i, candidate in enumerate(state.pending, 1):
                    print(f"  {i}. {_clean(candidate.alias)} ({candidate.kind})")
                answer = input("Number or cancel > ").strip()
                if (
                    not answer.isascii()
                    or not answer.isdigit()
                    or len(answer) > 2
                    or not 1 <= int(answer) <= len(state.pending)
                ):
                    state.clear()
                    print("Cancelled.")
                    return 0
                picked = state.pending[int(answer) - 1]
                if (
                    timer.monotonic() > deadline
                    or str(ctx.lookup(picked.alias).resource.resource_id) != picked.identity
                ):
                    raise RefError("stale_reference", "Choice expired or changed.", 3)
                ctx.choice = picked.alias
                result = read_request(text.strip(), ctx, out)
            finally:
                state.pending = ()
    except ValidationError:
        raise RefError("invalid_intent", "Check the requested operation and arguments.") from None
    if not isinstance(result, Plan):
        state.clear()
        if isinstance(result, Unsupported):
            raise RefError("unsupported_intent", result.message)
        if out.json_mode:
            out.resource(result.model_dump())
        else:
            print(_clean(result.message))
        return 0
    if (state.provider or state.model) and any(
        s.operation in ("timeline", "conflict", "discover") for s in result.steps
    ):
        from refshell.ai.cloud import select

        select(state.provider or "openai", state.model)
    now = clock()
    preview = plan_view(result, ctx, now)
    if screen := out.screen():
        from refshell.result_view import request

        request(screen, preview, dry)
    elif not out.json_mode:
        print("Folder  " + _clean(state.cwd.path))
        rows = preview["steps"]
        assert isinstance(rows, list)
        for row in rows:
            print(_clean(f"AI > {row['command']}  ({row['effect']})"))
    if dry:
        if out.json_mode:
            out.resource({**preview, "dry_run": True})
        elif not screen:
            print("Preview only. No operations executed.")
        return 0
    from refshell.interactive.engine import execute

    return execute(result, ctx, now, out)
