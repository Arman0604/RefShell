"""Local-only Docker CLI queries. Project only explicitly public inspect fields."""

import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from refshell.adapters import filesystem as fs
from refshell.adapters import launch
from refshell.core.models import DockerObject, Local, RefError
from refshell.core.privacy import redact

type Kind = Literal["container", "image"]
type Details = dict[str, object]
_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,254}")
_ID = re.compile("[0-9a-f]{64}")
_IMAGE = re.compile("sha256:[0-9a-f]{64}")
_CONTAINER_FORMAT = (
    '{"id":{{json .Id}},"name":{{json .Name}},"image_id":{{json .Image}},'
    '"image":{{json .Config.Image}},"status":{{json .State.Status}},'
    '"ports":{{json .NetworkSettings.Ports}}}'
)
_IMAGE_FORMAT = '{"id":{{json .Id}},"tags":{{json .RepoTags}}}'


def _malformed() -> RefError:
    return RefError("docker_response", "Cannot verify the Docker response.", 4)


def _checked(result: launch.Result) -> str:
    if result.exit_code:
        msg = result.stderr.lower()
        if "permission denied" in msg or "access is denied" in msg:
            raise RefError("docker_denied", "Docker denied access.", 4)
        if "no such" in msg or "not found" in msg:
            raise RefError("docker_missing", "Docker resource not found.", 3)
        raise RefError("docker_unavailable", "Check the local Docker context and engine.", 4)
    if result.truncated:
        raise RefError("docker_limit", "Docker response exceeded the output limit.", 6)
    return result.stdout.strip()


def _parse(kind: Kind, text: str) -> Details:
    try:
        raw = json.loads(text)
        oid = raw["id"]
        if kind == "image":
            tags = raw["tags"] or []
            if (
                not _IMAGE.fullmatch(oid)
                or not isinstance(tags, list)
                or not all(isinstance(t, str) and t.isprintable() for t in tags)
            ):
                raise _malformed()
            return {"id": oid, "name": tags[0] if tags else oid, "image_tags": tags}
        name = raw["name"].removeprefix("/")
        if (
            not _ID.fullmatch(oid)
            or not _NAME.fullmatch(name)
            or not _IMAGE.fullmatch(raw["image_id"])
            or not _NAME.fullmatch(raw["status"])
            or not isinstance(raw["image"], str)
        ):
            raise _malformed()
        published = []
        for key, bindings in (raw["ports"] or {}).items():
            port, proto = key.split("/")
            if proto not in ("tcp", "udp", "sctp") or not 0 < int(port) <= 65535:
                raise _malformed()
            for binding in bindings or []:
                host_port = int(binding["HostPort"])
                if not 0 < host_port <= 65535 or not isinstance(binding["HostIp"], str):
                    raise _malformed()
                published.append(
                    {
                        "container_port": int(port),
                        "protocol": proto,
                        "host": binding["HostIp"],
                        "host_port": host_port,
                    }
                )
        return {
            "id": oid,
            "name": name,
            "image_id": raw["image_id"],
            "image": redact(raw["image"]),
            "status": raw["status"],
            "published_ports": published,
        }
    except (KeyError, TypeError, AttributeError, ValueError):
        raise _malformed() from None


@dataclass(frozen=True)
class Session:
    tool: Local
    context: str
    scope: str

    @classmethod
    def connect(cls) -> "Session":
        tool = fs.program("docker")

        def query(*args: str) -> str:
            return _checked(launch.run(tool, list(args), 10))

        context = query("context", "show")
        if not _NAME.fullmatch(context):
            raise RefError("docker_context", "Cannot resolve the Docker context.", 4)
        host = query("context", "inspect", context, "--format", "{{.Endpoints.docker.Host}}")
        local = (host.startswith("unix:///") and not host.startswith("unix:////")) or bool(
            re.fullmatch(r"npipe:////\./pipe/[a-zA-Z0-9_.-]+", host)
        )
        if not local or os.getenv("DOCKER_HOST", host) != host:
            raise RefError("remote_context", "Select a local Docker socket or named pipe.", 5)
        engine = query("--context", context, "info", "--format", "{{.ID}}")
        if not engine or not re.fullmatch(r"[\w:-]+", engine):
            raise _malformed()
        scope = hashlib.sha256(f"{context}\0{host}\0{engine}".encode()).hexdigest()
        return cls(tool, context, scope)

    def call(self, *args: str, timeout: int = 15) -> launch.Result:
        return launch.run(self.tool, ["--context", self.context, *args], timeout)

    def details(self, kind: Kind, value: str) -> Details:
        fmt = _CONTAINER_FORMAT if kind == "container" else _IMAGE_FORMAT
        return _parse(kind, _checked(self.call(kind, "inspect", "--format", fmt, value)))

    def object(self, kind: Kind, data: Details) -> DockerObject:
        return DockerObject(
            kind=kind,
            context=self.context,
            scope=self.scope,
            id=str(data["id"]),
            name=str(data["name"]),
        )

    def validate(self, item: DockerObject) -> Details:
        if self.context != item.context or self.scope != item.scope:
            raise RefError("stale_context", "Docker context or engine identity changed.", 3)
        data = self.details(item.kind, item.id)
        if data["id"] != item.id:
            raise RefError("stale_reference", "Docker object identity changed.", 3)
        return {**data, "context": self.context}

    def listing(self, kind: Kind, all_containers: bool = True, timeout: int = 15) -> launch.Result:
        args = ["ps"] if kind == "container" else ["image", "ls"]
        if all_containers and kind == "container":
            args.append("-a")
        return self.call(*args, "--no-trunc", "--format", "{{.ID}}", timeout=timeout)

    def rows(self, kind: Kind, result: launch.Result) -> list[tuple[DockerObject, Details]]:
        ids = list(dict.fromkeys(_checked(result).splitlines()))
        if len(ids) > 1000:
            raise RefError("docker_limit", "More than 1000 Docker resources.", 6)
        rows = []
        for oid in ids:
            if not (_ID if kind == "container" else _IMAGE).fullmatch(oid):
                raise _malformed()
            data = self.details(kind, oid)
            if data["id"] != oid:
                raise RefError("stale_reference", "Docker resource changed during listing.", 3)
            rows.append((self.object(kind, data), {**data, "context": self.context}))
        return rows


def pin(kind: Kind, value: str) -> DockerObject:
    if kind == "image":
        if not re.fullmatch(r"(?:sha256:)?[0-9a-f]{12,64}", value):
            raise RefError("invalid_image", "Use image: followed by an image ID.")
        session = Session.connect()
        data = session.details(kind, value)
        if not str(data["id"]).removeprefix("sha256:").startswith(value.removeprefix("sha256:")):
            raise _malformed()
        return session.object(kind, data)
    if not _NAME.fullmatch(value):
        raise RefError("invalid_container", "Use an exact container name or ID.")
    session = Session.connect()
    lines = _checked(session.call("ps", "-a", "--no-trunc", "--format", "{{.ID}}\t{{.Names}}"))
    matches = set()
    for line in lines.splitlines():
        oid, _, name = line.partition("\t")
        if not _ID.fullmatch(oid) or not _NAME.fullmatch(name):
            raise _malformed()
        if value == name or (len(value) >= 12 and oid.startswith(value)):
            matches.add(oid)
    if len(matches) != 1:
        raise RefError(
            "docker_ambiguous" if matches else "docker_missing",
            "Expected one matching Docker container.",
            3,
        )
    oid = matches.pop()
    data = session.details(kind, oid)
    if data["id"] != oid or (data["name"] != value and not oid.startswith(value)):
        raise RefError("stale_reference", "Container changed during discovery.", 3)
    return session.object(kind, data)


HEALTH_FORMAT = "{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}"


def health_argv(oid: str) -> list[str]:
    if not _ID.fullmatch(oid):
        raise _malformed()
    return ["container", "inspect", "--format", HEALTH_FORMAT, oid]


def health(session: Session, oid: str) -> str:
    value = _checked(session.call(*health_argv(oid), timeout=5))
    if value not in {"none", "starting", "unhealthy", "healthy"}:
        raise _malformed()
    return value


def logs(item: DockerObject, tail: int) -> launch.Result:
    session = Session.connect()
    session.validate(item)
    result = session.call("logs", "--tail", str(tail), item.id)
    if result.exit_code:
        _checked(result)
    return launch.Result(0, redact(result.stdout), redact(result.stderr), result.truncated)


def events(
    item: DockerObject, start: datetime, end: datetime
) -> tuple[list[tuple[int, str]], bool]:
    """Read a finite interval. Reconnect once after a transport failure only."""
    if item.kind != "container" or not _ID.fullmatch(item.id):
        raise RefError("expected_container", "Use a pinned container.")
    actions = ("start", "restart", "stop", "die", "kill", "pause", "unpause", "oom")
    args = [
        "events",
        "--since",
        start.isoformat(),
        "--until",
        end.isoformat(),
        "--filter",
        "type=container",
        "--filter",
        "container=" + item.id,
        "--format",
        "{{.Actor.ID}} {{.TimeNano}} {{.Action}}",
    ]
    for action in actions:
        args.extend(["--filter", "event=" + action])
    for attempt in range(2):
        session = Session.connect()
        session.validate(item)
        try:
            text = _checked(session.call(*args, timeout=10))
        except RefError as exc:
            if attempt or exc.code not in ("docker_unavailable", "timeout"):
                raise
            continue
        session.validate(item)
        rows = set()
        for line in text.splitlines():
            fields = line.split()
            if (
                len(fields) != 3
                or fields[0] != item.id
                or fields[2] not in actions
                or not re.fullmatch(r"[0-9]{1,20}", fields[1])
            ):
                raise _malformed()
            nanos = int(fields[1])
            if start.timestamp() <= nanos / 1e9 <= end.timestamp():
                rows.add((nanos, fields[2]))
        return sorted(rows), bool(attempt)
    raise _malformed()


def restart(item: DockerObject) -> None:
    session = Session.connect()
    session.validate(item)
    result = session.call("restart", item.id, timeout=60)
    if _checked(result) != item.id:
        raise RefError("restart_unverified", "Cannot verify restart acknowledgement.", 6)


def project_containers(session: Session, root: str) -> list[tuple[str, str]]:
    """Match an exact Compose working directory and ask for only one service label."""
    result = session.call(
        "ps",
        "--no-trunc",
        "--filter",
        "label=com.docker.compose.project.working_dir=" + root,
        "--format",
        '{{.ID}}\t{{.Label "com.docker.compose.service"}}',
    )
    lines = _checked(result).splitlines()
    if len(lines) > 64:
        raise RefError("docker_limit", "Too many project containers.", 6)
    pairs = []
    for line in lines:
        oid, _, service = line.partition("\t")
        if not _ID.fullmatch(oid):
            raise _malformed()
        pairs.append((oid, service))
    return pairs
