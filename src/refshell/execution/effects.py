"""Translate only registered MERGE actions to fixed requests and evidence."""

import hashlib
import json
import re
from pathlib import Path
from typing import Literal

from refshell.adapters import docker, git
from refshell.adapters import filesystem as fs
from refshell.ai.contracts import Contract
from refshell.core.models import DockerObject, Local, RefError
from refshell.core.privacy import redact
from refshell.core.references import References
from refshell.core.storage import Store, _record, identity_key
from refshell.execution import plans
from refshell.execution.plans import CommandSpec
from refshell.graph import repository
from refshell.graph.evidence import Graph

_FIXTURE = "c1800c061c68a77de8d9228479215491b39b503e76bcb3aa06d07154061b4edc"
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")


class Stamp(Contract):
    file: Local
    sha256: str


class Availability(Contract):
    target: DockerObject
    run_id: str
    edge_id: str
    evidence_id: str
    expires: str
    healthcheck: bool


class EffectSpec(Contract):
    step_id: int
    task: CommandSpec
    added: bool = False
    head: str | None = None
    requires: tuple[Availability, ...] = ()
    changes: Availability | None = None
    files: tuple[Stamp, ...] = ()
    preconditions: tuple[str, ...] = ()
    postconditions: tuple[str, ...] = ()
    uncertainty: str | None = None


def _member(cwd: Path, name: str) -> tuple[Stamp, bytes]:
    path = cwd / name
    if path.is_symlink() or path.is_junction() or not path.is_file():
        raise ValueError
    item = fs.local(path)
    raw = fs.read_member(cwd, item, name, 65536)
    return Stamp(file=item, sha256=hashlib.sha256(raw).hexdigest()), raw


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    if len(dict(pairs)) != len(pairs):
        raise ValueError
    return dict(pairs)


def _script(cwd: Path, name: str) -> tuple[tuple[str, ...], tuple[Stamp, ...], list[str]]:
    manifest, raw = _member(cwd, "package.json")
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    scripts = data["scripts"]
    command = scripts[name]
    if not isinstance(command, str) or any(k + name in scripts for k in ("pre", "post")):
        raise ValueError
    contract = data["refshell"][name]
    targets = contract["requires"]
    if (
        set(contract) != {"requires"}
        or not isinstance(targets, list)
        or len(targets) > 4
        or any(not isinstance(t, str) or not _NAME.fullmatch(t) or redact(t) != t for t in targets)
        or len(set(targets)) != len(targets)
    ):
        raise ValueError
    # The contract cannot authorize code. Never run npm, lifecycle hooks or a shell.
    if name == "test" and command == "node --test database.test.cjs":
        script, body = _member(cwd, "database.test.cjs")
        compose, _ = _member(cwd, "compose.yaml")
        if hashlib.sha256(body.replace(b"\r\n", b"\n")).hexdigest() != _FIXTURE or targets != [
            "postgres-db"
        ]:
            raise ValueError
        return ("--test", "database.test.cjs"), (manifest, script, compose), targets
    match = re.fullmatch(r"node --check ([A-Za-z0-9_][A-Za-z0-9_.-]{0,79}\.[cm]?js)", command)
    if not match or redact(match[1]) != match[1]:
        raise ValueError
    source, _ = _member(cwd, match[1])
    return ("--check", match[1]), (manifest, source), targets


def _binding(store: Store, graph: Graph, name: str) -> Availability:
    matches = [
        rid for rid, n in graph.nodes.items() if n["kind"] == "container" and n["label"] == name
    ]
    if len(matches) != 1:
        for edge in graph.edges:
            node = graph.nodes[edge["src_id"]]
            if (
                node["kind"] == "compose_service"
                and node["label"] == name
                and edge["relation"] == "contains"
                and edge["status"] == "inferred"
                and graph.nodes[edge["dst_id"]]["kind"] == "container"
            ):
                raise RefError(
                    "inferred_only",
                    f"Potential conflict. Service mapping is inferred (edge {edge['edge_id']}). "
                    "Specify the observed container name in the contract.",
                    5,
                )
        raise RefError(
            "missing_evidence", "No unique observed project container. Refresh the graph.", 5
        )
    edges = [
        e
        for e in graph.edges
        if e["src_id"] == graph.project_id
        and e["dst_id"] == matches[0]
        and e["relation"] == "contains"
        and e["status"] == "observed"
    ]
    for edge in edges:
        for proof in edge["evidence"]:
            if proof["source"] != "docker" or proof["locator"] != "compose.working_dir":
                continue
            with store.connect() as db:
                item = _record(db, matches[0]).resource
            if not isinstance(item, DockerObject) or item.kind != "container" or item.name != name:
                break
            session = docker.Session.connect()
            current = session.validate(item)
            if current["name"] != name or current["status"] != "running":
                raise RefError("stale_reference", "Container changed or stopped.", 3)
            return Availability(
                target=item,
                run_id=graph.run_id,
                edge_id=edge["edge_id"],
                evidence_id=proof["evidence_id"],
                expires=edge["expires_at"],
                healthcheck=docker.health(session, item.id) != "none",
            )
    raise RefError(
        "missing_evidence", "Missing fresh Docker project evidence. Run graph discover.", 5
    )


def _unknown(index: int, base: CommandSpec, reason: str) -> EffectSpec:
    return EffectSpec(step_id=index, task=base, uncertainty=reason)


def resolve(
    refs: References,
    root: Local,
    row: list[str],
    index: int,
    timeout: int,
    source: Literal["cli", "json"],
) -> EffectSpec:
    cwd = Path(root.path)
    base = CommandSpec(
        argv=("<unregistered>",),
        cwd=cwd,
        timeout=timeout,
        provenance=source,
        operation="external",
        risk="unknown",
    )
    if any(redact(word) != word or word.startswith("@") for word in row):
        return _unknown(index, base, "Use literal, non-sensitive registered arguments.")
    if row in (["npm", "test"], ["npm", "run", "build"]):
        name = row[-1]
        op = "npm." + name
        base = base.model_copy(update={"argv": tuple(row), "operation": op})
        try:
            args, files, names = _script(cwd, name)
        except (TypeError, ValueError, KeyError, RecursionError, OSError, RefError):
            return _unknown(
                index, base, "Unknown npm script or missing verified package.json contract."
            )
        try:
            tool = fs.program("node")
            needs = tuple(_binding(refs.store, repository.load(refs.store, root), n) for n in names)
        except RefError as exc:
            return _unknown(index, base, "Unverified script prerequisite. " + str(exc))
        reads = (f"tree:{cwd}", *("availability:" + b.target.id for b in needs))
        task = base.model_copy(
            update={
                "argv": (tool.path, *args),
                "tool": tool,
                "reads": reads,
                "risk": plans.EFFECTS[op],
            }
        )
        return EffectSpec(
            step_id=index,
            task=task,
            files=files,
            requires=needs,
            preconditions=("Unchanged package.json and approved script",)
            + tuple("Healthy container " + b.target.name for b in needs),
            postconditions=("Node exits successfully",),
            uncertainty="No supported container healthcheck."
            if any(not b.healthcheck for b in needs)
            else None,
        )
    if row[:2] == ["docker", "restart"] and len(row) == 3 and _NAME.fullmatch(row[2]):
        base = base.model_copy(update={"operation": "docker.restart", "argv": tuple(row)})
        try:
            binding = _binding(refs.store, repository.load(refs.store, root), row[2])
            spec = plans.command_spec(refs, row, cwd, timeout, source)
        except RefError as exc:
            return _unknown(index, base, "Unverified restart target. " + str(exc))
        if not spec.container or identity_key(spec.container) != identity_key(binding.target):
            raise RefError("stale_reference", "Docker target changed.", 3)
        spec = spec.model_copy(
            update={"writes": (*spec.writes, "availability:" + binding.target.id)}
        )
        return EffectSpec(
            step_id=index,
            task=spec,
            changes=binding,
            preconditions=("Same running project container and Docker engine",),
            postconditions=("Restart requested. Readiness remains unknown.",),
        )
    if not (
        row[0] in ("ls", "mkdir")
        or row in (["docker", "ps"], ["git", "status"])
        or (len(row) == 3 and row[:2] == ["git", "switch"])
    ):
        return _unknown(index, base, "Unknown effects. This operation cannot enter an AI plan.")
    task = plans.command_spec(refs, row, cwd, timeout, source)
    if task.repo and Path(task.repo.path) != cwd:
        raise RefError("project_scope", "Run from the root of the worktree.", 5)
    if task.guard:
        path = Path(task.argv[1])
        if not path.is_relative_to(cwd) or (task.operation == "mkdir" and path.exists()):
            raise RefError(
                "project_scope", "Choose an in-project target and a new directory for mkdir.", 5
            )
    return EffectSpec(
        step_id=index,
        task=task,
        head=git.resolve(task.repo, "HEAD") if task.repo and task.branch_hash else None,
        preconditions=("Recheck project and target identities",),
        postconditions=(
            ("Branch " + row[2] + " at " + str(task.branch_hash))
            if task.branch_hash
            else "Operation succeeds",
        ),
    )


def readiness(index: int, restart: EffectSpec) -> EffectSpec:
    binding = restart.changes
    task = restart.task
    assert binding and task.tool
    item = binding.target
    check = task.model_copy(
        update={
            "operation": "docker.health",
            "risk": "read",
            "argv": (task.tool.path, "--context", item.context, *docker.health_argv(item.id)),
            "timeout": min(30, task.timeout),
            "reads": ("availability:" + item.id,),
            "writes": (),
        }
    )
    return EffectSpec(
        step_id=index,
        task=check,
        added=True,
        changes=binding,
        preconditions=("Restart succeeded",),
        postconditions=("Healthcheck reports healthy",),
    )


def validate_step(store: Store, root: Local, step: EffectSpec, *, preflight: bool = False) -> None:
    if step.head and step.task.repo and git.resolve(step.task.repo, "HEAD") != step.head:
        raise RefError("stale_plan", "Worktree HEAD changed since preview.", 3)
    for stamp in step.files:
        try:
            fs.properties(stamp.file)
            current, _ = _member(Path(root.path), Path(stamp.file.path).name)
            if current.sha256 != stamp.sha256:
                raise ValueError
        except (ValueError, OSError, RefError):
            raise RefError("stale_plan", "Script inputs changed. Create a new plan.", 3) from None
    if step.task.operation == "mkdir" and Path(step.task.argv[1]).exists():
        raise RefError("stale_plan", "Directory already exists.", 3)
    for binding in (step.changes,) if step.changes else step.requires:
        latest = repository.load(store, root)
        if (
            latest.run_id != binding.run_id
            or _binding(store, latest, binding.target.name) != binding
        ):
            raise RefError("stale_plan", "Graph evidence or container changed.", 3)
        if step.requires and not preflight:
            session = docker.Session.connect()
            session.validate(binding.target)
            if docker.health(session, binding.target.id) != "healthy":
                raise RefError("not_ready", "Required container is not healthy.", 5)
