"""Typed identities and the public reference grammar."""

import re
from dataclasses import dataclass, field
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, RootModel


class RefError(Exception):
    """Display-safe error with a stable machine code and exit status."""

    def __init__(self, code: str, message: str, status: int = 2):
        super().__init__(message)
        self.code = code
        self.status = status


_NAME = r"[A-Za-z][A-Za-z0-9_-]{0,63}"
_REFERENCE = re.compile(
    rf"@(?P<alias>{_NAME}|[1-9][0-9]{{0,17}})"
    r"(?:\[(?P<index>0|[1-9][0-9]{0,8})\])?(?:\.(?P<field>[a-z][a-z_]*))?"
)


def alias_name(value: str) -> str:
    name = value.removeprefix("@")
    if not re.fullmatch(_NAME, name):
        raise RefError(
            "invalid_alias", "Use a letter followed by up to 63 letters, digits, - or _."
        )
    return name


@dataclass(frozen=True)
class Reference:
    alias: str
    index: int | None = None
    field: str | None = None

    @classmethod
    def parse(cls, value: str) -> "Reference":
        match = _REFERENCE.fullmatch(value)
        if not match:
            raise RefError("invalid_reference", "Expected @name, @1, @files[0] or @name.property.")
        index = match["index"]
        return cls(match["alias"].lower(), int(index) if index else None, match["field"])


class Identity(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    resource_id: UUID = Field(default_factory=uuid4)


class Local(Identity):
    kind: Literal["file", "directory", "executable"]
    path: str
    device: int
    inode: int
    birth_ns: int | None


class FileLocation(Identity):
    kind: Literal["file_location"] = "file_location"
    file: Local
    line: int = Field(ge=1, le=2147483647)
    column: int = Field(default=1, ge=1, le=2147483647)


class Link(Identity):
    kind: Literal["url"] = "url"
    url: str


class Collection(Identity):
    kind: Literal["collection"] = "collection"
    count: int = Field(ge=0)


class HistoricalEvent(Identity):
    """A saved event ID and display metadata, never a live filesystem target."""

    kind: Literal["timeline_event"] = "timeline_event"
    event_id: str
    source: Literal["git", "execution", "file", "process", "port", "docker"]
    occurred_at: str
    summary: str
    source_id: str


class DockerObject(Identity):
    kind: Literal["container", "image"]
    context: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
    scope: str = Field(pattern=r"^[a-f0-9]{64}$")
    id: str = Field(pattern=r"^(sha256:)?[a-f0-9]{64}$")
    name: str


Namespace = Annotated[str, Field(max_length=63, pattern=r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")]
PodName = Annotated[
    str,
    Field(
        max_length=253,
        pattern=r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*$",
    ),
]


class Pod(Identity):
    kind: Literal["pod"] = "pod"
    context: str = Field(min_length=1, max_length=512)
    scope: str = Field(pattern=r"^[a-f0-9]{64}$")
    namespace: Namespace
    name: PodName
    uid: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


class PodImage(Identity):
    """Image reference declared by a pod, scoped to one Kubernetes context."""

    kind: Literal["pod_image"] = "pod_image"
    scope: str = Field(pattern=r"^[a-f0-9]{64}$")
    name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:@/+-]{0,511}$")


AWSRegion = Annotated[str, Field(pattern=r"^[a-z]{2}(-[a-z0-9]+)+-[0-9]+$", max_length=40)]
AWSScope = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class AWSResource(Identity):
    kind: Literal["ec2", "rds", "s3"]
    region: AWSRegion
    scope: AWSScope
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{0,62}$")
    fingerprint: AWSScope


class AWSNetwork(Identity):
    """Network IDs from the saved configuration, never a live action target."""

    kind: Literal["aws_vpc", "aws_subnet"]
    region: AWSRegion
    scope: AWSScope
    id: str = Field(pattern=r"^(vpc|subnet)-([a-f0-9]{8}|[a-f0-9]{17})$")


class Worktree(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    path: str
    common_dir: str
    fingerprint: str


class Repository(Identity):
    kind: Literal["git_repo"] = "git_repo"
    repo: Worktree


class Commit(Identity):
    kind: Literal["git_commit"] = "git_commit"
    repo: Worktree
    hash: str = Field(pattern=r"^(?:[a-f0-9]{40}|[a-f0-9]{64})$")


class GitFile(Identity):
    """A change in a commit, independent of today's worktree contents."""

    kind: Literal["git_file"] = "git_file"
    repo: Worktree
    hash: str = Field(pattern=r"^(?:[a-f0-9]{40}|[a-f0-9]{64})$")
    path: str
    change: str
    previous_path: str | None = None


class ComposeService(Identity):
    kind: Literal["compose_service"] = "compose_service"
    project: str
    scope: str
    name: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")


class Endpoint(Identity):
    kind: Literal["endpoint"] = "endpoint"
    scope: str
    host: str
    protocol: Literal["tcp", "udp"]
    port: int = Field(ge=1, le=65535)


class Process(Identity):
    kind: Literal["process"] = "process"
    host: str
    pid: int = Field(gt=0, le=2147483647)
    create_time: float
    name: str


class MergeInfo(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    plan_id: str
    mode: Literal["parallel", "sequential"]
    label: str
    status: str
    start_ms: int
    end_ms: int
    output_saved: bool


class CommandResult(Identity):
    kind: Literal["command_result"] = "command_result"
    cwd: str
    started_at: str
    ended_at: str
    duration_ms: int
    exit_code: int | None
    truncated: bool
    operation: Literal["capture", "docker_ps", "merge", "merge_task"]
    activity: Literal["start", "restart", "test"] | None = None
    merge: MergeInfo | None = None
    timed_out: bool = False


type Resource = Annotated[
    Local
    | FileLocation
    | Link
    | Collection
    | DockerObject
    | Pod
    | PodImage
    | AWSResource
    | AWSNetwork
    | Repository
    | Commit
    | GitFile
    | HistoricalEvent
    | Endpoint
    | ComposeService
    | Process
    | CommandResult,
    Field(discriminator="kind"),
]
StoredResource = RootModel[Resource]


@dataclass(frozen=True)
class Record:
    resource: Resource
    aliases: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    note: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)
    enrichments: dict[str, dict[str, object]] = field(default_factory=dict)
