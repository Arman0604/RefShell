"""Portable syntax, immutable command plans and conservative effect checks."""

import hashlib
import json
import os
import re
import time
from itertools import combinations
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from refshell.adapters import docker, git, launch
from refshell.adapters import filesystem as fs
from refshell.core.models import DockerObject, Local, Reference, RefError, Worktree
from refshell.core.privacy import redact
from refshell.core.references import References, View

MAX_TASKS = 32
MAX_WORKERS = 16
type Mode = Literal["parallel", "sequential"]
type Risk = Literal["read", "write", "unknown"]
# Only these exact operations qualify for effect-based scheduling.
EFFECTS: dict[str, Risk] = {
    "ls": "read",
    "mkdir": "write",
    "git.status": "read",
    "git.switch": "write",
    "docker.ps": "read",
    "docker.restart": "write",
    "docker.health": "read",
    "npm.test": "read",
    "npm.build": "read",
    "external": "unknown",
}


def split_command(text: str) -> list[str]:
    parts: list[str] = []
    quote = ""
    token = ""
    active = False
    for c in text:
        if not c.isprintable() and c != "\t":
            raise RefError("invalid_command", "Use one command per argument.")
        if quote:
            if c == quote:
                quote = ""
            else:
                token += c
        elif c in "'\"":
            active, quote = True, c
        elif c.isspace():
            if active:
                parts.append(token)
            active, token = False, ""
        elif c in "|;&<>$" + chr(96) + "*?(){}%~^" or (c in "[]" and not token.startswith("@")):
            raise RefError("shell_syntax", "Use plain arguments without shell syntax.")
        else:
            token += c
            active = True
    if quote:
        raise RefError("invalid_command", "Close the quoted argument.")
    if active:
        parts.append(token)
    if not parts or not parts[0]:
        raise RefError("invalid_command", "Empty merge command.")
    return parts


def commands(strings: list[str], path: Path | None) -> list[list[str]]:
    if path is not None:
        if strings:
            raise RefError("invalid_command", "Choose command strings or --commands-file.")
        try:
            source = fs.local(path)
            if source.kind != "file":
                raise ValueError
            with Path(source.path).open("rb") as handle:
                raw = handle.read(65537)
            if len(raw) > 65536:
                raise ValueError
            parsed = json.loads(raw.decode("utf-8-sig"))
            if not isinstance(parsed, list):
                raise ValueError
        except (ValueError, RecursionError, OSError):
            raise RefError(
                "invalid_commands_file", "Expected a UTF-8 JSON array up to 64 KiB."
            ) from None
        rows: list[list[str]] = parsed
    else:
        rows = [split_command(s) for s in strings]
    if not 2 <= len(rows) <= MAX_TASKS:
        raise RefError("command_count", f"Supply 2 to {MAX_TASKS} commands.")
    for row in rows:
        if (
            not isinstance(row, list)
            or not row
            or len(row) > 256
            or any(not isinstance(a, str) or not a.isprintable() for a in row)
            or not row[0].strip()
            or sum(map(len, row)) > 16000
        ):
            raise RefError(
                "invalid_command", "Each command needs a program and printable argv tokens."
            )
    return rows


class CommandSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    argv: tuple[str, ...]
    cwd: Path
    timeout: int
    provenance: Literal["cli", "json"]
    operation: str
    risk: Risk
    reads: tuple[str, ...] = ()
    writes: tuple[str, ...] = ()
    bindings: tuple[tuple[str, str, str], ...] = ()
    tool: Local | None = None
    guard: Local | None = None
    repo: Worktree | None = None
    branch_hash: str | None = None
    container: DockerObject | None = None
    docker_scope: str | None = None

    def preview(self) -> View:
        return {
            "argv": [redact(a) for a in self.argv],
            "cwd": str(self.cwd),
            "timeout": self.timeout,
            "provenance": self.provenance,
            "operation": self.operation,
            "risk": self.risk,
            "known": self.risk != "unknown",
            "branch_hash": self.branch_hash,
            "reads": self.reads,
            "writes": self.writes,
        }


class ExecutionPlan(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    tasks: tuple[CommandSpec, ...]
    mode: Mode
    workers: int
    cwd_identity: Local
    conflicts: tuple[str, ...]
    save: str | None
    save_output: bool
    replace: bool
    expires: float

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()

    @property
    def approval(self) -> bool:
        return any(t.risk != "read" for t in self.tasks)

    @property
    def blocked(self) -> bool:
        return self.mode == "parallel" and bool(self.conflicts)

    def preview(self) -> View:
        return {
            "plan_id": self.digest,
            "mode": self.mode,
            "workers": self.workers,
            "blocked": self.blocked,
            "conflicts": self.conflicts,
            "approval_required": self.approval,
            "save": self.save,
            "replace": self.replace,
            "save_output": self.save_output,
            "tasks": [t.preview() for t in self.tasks],
        }


def overlaps(a: str, b: str) -> bool:
    if a == b:
        return True
    ak, _, av = a.partition(":")
    bk, _, bv = b.partition(":")
    if ak == "tree" and bk in ("tree", "metadata"):
        return Path(bv).is_relative_to(Path(av)) or (
            bk == "tree" and Path(av).is_relative_to(Path(bv))
        )
    if bk == "tree" and ak == "metadata":
        return Path(av).is_relative_to(Path(bv))
    return False


def conflicts(tasks: tuple[CommandSpec, ...]) -> tuple[str, ...]:
    found = [
        f"Task {i} has unknown effects." for i, t in enumerate(tasks, 1) if t.risk == "unknown"
    ]
    for (i, a), (j, b) in combinations(enumerate(tasks, 1), 2):
        if any(overlaps(w, r) for w in a.writes for r in (*b.reads, *b.writes)) or any(
            overlaps(w, r) for w in b.writes for r in a.reads
        ):
            found.append(f"Tasks {i} and {j} have overlapping write or read effects.")
    return tuple(found)


def _directory(argv: list[str], cwd: Path) -> tuple[Path, Local]:
    name = argv[0]
    if len(argv) == 1 and name == "ls":
        return cwd, fs.local(cwd)
    if len(argv) != 2 or not argv[1] or argv[1].startswith("-"):
        raise RefError("invalid_command", "Use ls [DIRECTORY] or mkdir DIRECTORY.")
    path = cwd / argv[1]
    if os.name == "nt" and (path.drive.startswith("\\\\") or ":" in str(path)[len(path.drive) :]):
        raise RefError("unsafe_path", "Choose a local directory.", 5)
    if name == "ls" and path.exists():
        target = fs.local(path)
        if target.kind != "directory":
            raise RefError("not_directory", "ls requires a directory.")
        return Path(target.path), target
    if not path.name or path.name == ".." or path.is_symlink() or path.is_junction():
        raise RefError("unsafe_path", "Invalid directory target.", 5)
    parent = fs.local(path.parent)
    if parent.kind != "directory":
        raise RefError("not_directory", "Parent must be an existing directory.")
    return Path(parent.path) / path.name, parent


def command_spec(
    refs: References, raw: list[str], cwd: Path, timeout: int, provenance: Literal["cli", "json"]
) -> CommandSpec:
    bindings = []
    argv = []
    for index, arg in enumerate(raw):
        if arg.startswith("@") and not arg.startswith("@@"):
            record = refs.store.lookup(Reference.parse(arg))
            if index == 0 and (
                record.resource.kind != "executable"
                or Reference.parse(arg).field not in (None, "path")
            ):
                raise RefError("invalid_tool", "Use a pinned executable as the program.")
            expanded = refs.expand(arg)
            bindings.append((arg, str(record.resource.resource_id), expanded))
            argv.append(expanded)
        else:
            argv.append(refs.expand(arg))
    name = argv[0]
    base = CommandSpec(
        argv=tuple(argv),
        cwd=cwd,
        timeout=timeout,
        provenance=provenance,
        operation="external",
        risk=EFFECTS["external"],
        bindings=tuple(bindings),
    )
    ids = tuple("resource:" + uid for _, uid, _ in bindings)
    if name in ("ls", "mkdir"):
        target, guard = _directory(argv, cwd)
        tree = f"tree:{target}"
        return base.model_copy(
            update={
                "operation": name,
                "argv": (name, str(target)),
                "guard": guard,
                "risk": EFFECTS[name],
                "reads": (tree, *ids) if name == "ls" else (),
                "writes": () if name == "ls" else (tree, f"metadata:{target.parent}", *ids),
            }
        )
    if name == "git":
        switching = len(argv) == 3 and argv[1] == "switch"
        if argv != ["git", "status"] and not switching:
            raise RefError("unsupported_git", "Use git status or git switch BRANCH.")
        if switching and not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./-]*", argv[2]):
            raise RefError("invalid_branch", "Use an explicit local branch name.")
        repo = git.worktree(cwd)
        git.check_filters(cwd, switching=switching)
        branch = git.resolve(repo, "refs/heads/" + argv[2]) if switching else None
        tool = fs.program(name)
        args = (
            ["switch", "--no-guess", "--no-recurse-submodules", argv[2]]
            if switching
            else ["status", "--ignore-submodules=all"]
        )
        effects = (f"tree:{repo.path}", f"tree:{repo.common_dir}", *ids)
        return base.model_copy(
            update={
                "tool": tool,
                "repo": repo,
                "branch_hash": branch,
                "operation": "git." + argv[1],
                "argv": (tool.path, *git.arguments(cwd, *args)),
                "risk": EFFECTS["git." + argv[1]],
                "reads": () if switching else effects,
                "writes": effects if switching else (),
            }
        )
    if name == "docker":
        restart = len(argv) == 3 and argv[1] == "restart"
        if argv != ["docker", "ps"] and not restart:
            raise RefError("unsupported_docker", "Use docker ps or docker restart CONTAINER.")
        container = docker.pin("container", argv[2]) if restart else None
        session = docker.Session.connect()
        scope = "docker:" + session.scope
        if container:
            session.validate(container)
            args = ["restart", container.id]
        else:
            args = ["ps", "--no-trunc", "--format", "{{.ID}}\t{{.Names}}\t{{.Status}}"]
        return base.model_copy(
            update={
                "tool": session.tool,
                "container": container,
                "docker_scope": session.scope,
                "argv": (session.tool.path, "--context", session.context, *args),
                "operation": "docker." + argv[1],
                "risk": EFFECTS["docker." + argv[1]],
                "reads": () if restart else (scope,),
                "writes": (scope, *ids) if restart else (),
            }
        )
    if name.lower() in ("cd", "pushd", "popd", "chdir"):
        raise RefError("invalid_command", "Use --cwd for the working directory.")
    tool, prefix = launch.command(name)
    if Path(tool.path).stem.lower() in {
        "cmd",
        "powershell",
        "pwsh",
        "wsl",
        "csh",
        "ksh",
        "sh",
        "bash",
        "zsh",
        "fish",
        "dash",
        "vim",
        "vi",
        "nano",
        "less",
        "more",
        "ssh",
        "telnet",
        "docker",
        "git",
    } or any(a in ("-i", "--interactive", "-it", "--tty") for a in argv[1:]):
        raise RefError("interactive_command", "Shells and interactive commands are unsupported.", 5)
    return base.model_copy(update={"tool": tool, "argv": (tool.path, *prefix, *argv[1:])})


def plan(
    refs: References,
    rows: list[list[str]],
    mode: Mode,
    jobs: int,
    timeout: int,
    cwd: Path,
    from_file: bool,
    save: str | None,
    replace: bool,
    save_output: bool,
) -> ExecutionPlan:
    refs.store.check_name(save, replace)
    root = fs.local(cwd)
    if root.kind != "directory":
        raise RefError("not_directory", "Choose an existing working directory.")
    tasks = tuple(
        command_spec(refs, row, Path(root.path), timeout, "json" if from_file else "cli")
        for row in rows
    )
    return ExecutionPlan(
        tasks=tasks,
        mode=mode,
        workers=1 if mode == "sequential" else jobs,
        cwd_identity=root,
        conflicts=conflicts(tasks),
        save=save,
        replace=replace,
        save_output=save_output,
        expires=time.monotonic() + 120,
    )


def validate(refs: References, spec: CommandSpec, root: Local) -> None:
    fs.properties(root)
    if spec.tool:
        fs.properties(spec.tool)
    for arg, uid, expected in spec.bindings:
        record = refs.store.lookup(Reference.parse(arg))
        if str(record.resource.resource_id) != uid:
            raise RefError("stale_reference", "An approved reference changed.", 3)
        if refs.expand(arg) != expected:
            raise RefError("stale_reference", "The approved property changed.", 3)
    if spec.guard:
        fs.properties(spec.guard)
        target = Path(spec.argv[1])
        if target.is_symlink() or target.is_junction():
            raise RefError("stale_reference", "The directory target changed.", 3)
    if spec.repo:
        if git.worktree(spec.cwd) != spec.repo:
            raise RefError("stale_reference", "Git worktree changed.", 3)
        git.check_filters(spec.cwd, switching=spec.branch_hash is not None)
        if (
            spec.branch_hash
            and git.resolve(spec.repo, "refs/heads/" + spec.argv[-1]) != spec.branch_hash
        ):
            raise RefError("stale_reference", "Branch changed after preview.", 3)
    if spec.docker_scope:
        session = docker.Session.connect()
        if session.scope != spec.docker_scope:
            raise RefError("stale_context", "Docker engine changed.", 3)
        if spec.container:
            session.validate(spec.container)
