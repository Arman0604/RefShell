"""Explicit command capture and confirmed Docker operations."""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from refshell.adapters import docker, launch
from refshell.adapters import filesystem as fs
from refshell.core.models import Collection, CommandResult, DockerObject, Reference, RefError
from refshell.core.privacy import clean_output, redact
from refshell.core.references import PartialResult, References, View, describe
from refshell.timeline import runtime


@dataclass(frozen=True)
class Capture:
    data: View
    result: launch.Result
    rows: list[View]
    item: CommandResult
    streamed: bool


def run(service: References, argv: list[str], timeout: int) -> launch.Result:
    activity = runtime.classify(argv)
    if not activity:
        return service.run(argv, timeout)
    cwd, started = str(fs.cwd().resolve()), time.time()
    try:
        result = service.run(argv, timeout)
    except launch.TimedOut as exc:
        runtime.record(service.store, cwd, started, activity, "timeout", exc.result.exit_code)
        raise
    except KeyboardInterrupt:
        runtime.record(service.store, cwd, started, activity, "interrupted", None)
        raise
    runtime.record(
        service.store,
        cwd,
        started,
        activity,
        "failed" if result.exit_code else "succeeded",
        result.exit_code,
    )
    return result


def capture(
    service: References,
    name: str | None,
    argv: list[str],
    replace: bool,
    timeout: int,
    stream: launch.Stream | None = None,
    *,
    checked_run: Callable[[], launch.Result] | None = None,
) -> Capture:
    if name is not None and not name.startswith("@"):
        raise RefError("invalid_alias", "Use capture @name -- PROGRAM [ARGS...].")
    service.store.check_name(name, replace)
    cwd = str(fs.cwd().resolve(strict=True))
    started = datetime.now(UTC).isoformat()
    before = time.monotonic_ns()
    typed = argv in (["docker", "ps"], ["docker", "ps", "-a"], ["docker", "ps", "--all"])
    rows: list[tuple[DockerObject, View]] = []
    timed_out = False
    if typed:
        session = docker.Session.connect()
        try:
            result = session.listing("container", all_containers=len(argv) == 3, timeout=timeout)
            if not result.exit_code:
                rows = session.rows("container", result)
        except launch.TimedOut as exc:
            # Incomplete IDs or unverified inspect data must never become references.
            timed_out = True
            result = exc.result
        if not result.exit_code:
            text = "\n".join(json.dumps(data, ensure_ascii=False) for _, data in rows)
            encoded = text.encode()
            result = launch.Result(
                0,
                encoded[: launch.MAX_BYTES].decode("utf-8", "replace"),
                "",
                len(encoded) > launch.MAX_BYTES,
            )
        else:
            message = "Docker listing timed out." if timed_out else "Docker listing failed."
            result = launch.Result(result.exit_code, "", message, result.truncated)
    else:
        try:
            result = checked_run() if checked_run else service.run(argv, timeout, stream)
        except launch.TimedOut as exc:
            timed_out = True
            result = exc.result
    elapsed = (time.monotonic_ns() - before) // 1_000_000
    item = CommandResult(
        cwd=cwd,
        started_at=started,
        ended_at=datetime.now(UTC).isoformat(),
        duration_ms=elapsed,
        exit_code=result.exit_code,
        truncated=result.truncated,
        timed_out=timed_out,
        operation="docker_ps" if typed else "capture",
        activity=runtime.classify(argv),
    )
    output = (redact(clean_output(result.stdout)), redact(clean_output(result.stderr)))
    objects = [obj for obj, _ in rows]
    try:
        saved = service.store.save(item, name, replace, output=output, rows=objects)
    except RefError as exc:
        if exc.code != "duplicate_alias":
            raise
        # Another writer claimed the name while the child ran. Preserve output without rerunning.
        saved = service.store.save(item, None, output=output, rows=objects)
        raise PartialResult(
            describe(saved), "Alias claimed during capture. Saved by number only."
        ) from None
    records = service.store.capture_output(item)[2]
    views = [describe(record, details=row[1]) for record, row in zip(records, rows, strict=True)]
    return Capture(
        describe(saved),
        launch.Result(result.exit_code, *output, result.truncated),
        views,
        item,
        stream is not None and not typed,
    )


def containers(service: References, token: str) -> list[DockerObject]:
    ref = Reference.parse(token)
    if ref.field:
        raise RefError("expected_resource", "Use a container reference without a property.")
    item = service.store.lookup(ref).resource
    targets = (
        [r.resource for r in service.store.members(item)]
        if isinstance(item, Collection)
        else [item]
    )
    unique: dict[str, DockerObject] = {}
    for target in targets:
        if not isinstance(target, DockerObject) or target.kind != "container":
            raise RefError("incompatible_members", "All targets must be Docker containers.")
        unique.setdefault(target.scope + target.id, target)
    if not unique:
        raise RefError("empty_group", "Choose at least one container.")
    return list(unique.values())


def logs(service: References, token: str, tail: int) -> launch.Result:
    ref = Reference.parse(token)
    item = service.store.lookup(ref).resource
    if ref.field or not isinstance(item, DockerObject) or item.kind != "container":
        raise RefError("expected_container", "Use a single container or indexed member.")
    return docker.logs(item, tail)


def restart(
    service: References, token: str, dry_run: bool, confirm: Callable[[list[View]], bool]
) -> View:
    targets = containers(service, token)
    rows: list[View] = []
    for item in targets:
        row: View = {
            "kind": "container",
            "name": item.name,
            "id": item.id,
            "context": item.context,
            "argv": ["docker", "--context", item.context, "restart", item.id],
            "status": "pending",
        }
        try:
            details = docker.Session.connect().validate(item)
            row["name"] = details["name"]
        except RefError as exc:
            if len(targets) == 1:
                raise
            row.update(status="blocked", error=exc.code)
        rows.append(row)
    if any("error" in row for row in rows):
        raise PartialResult({"items": rows}, "Restart preflight failed. No containers restarted.")
    if dry_run:
        return {"dry_run": True, "items": rows}
    if not confirm(rows):
        raise RefError("approval_refused", "Restart needs interactive confirmation.", 5)
    for index, item in enumerate(targets):
        cwd, started = str(fs.cwd().resolve()), time.time()
        try:
            docker.restart(item)
            rows[index]["status"] = "acknowledged"
        except RefError as exc:
            runtime.record(service.store, cwd, started, "restart", "failed", None)
            rows[index].update(status="failed", error=exc.code)
            for pending in rows[index + 1 :]:
                pending["status"] = "skipped"
            raise PartialResult(
                {"items": rows}, "Restart stopped. Check each container before retrying."
            ) from None
        runtime.record(service.store, cwd, started, "restart", "acknowledged", None)
    return {"items": rows}
