"""Filter stored locators without expanding patterns in a shell or filesystem."""

from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path
from urllib.parse import urlsplit

from refshell.core.models import (
    AWSNetwork,
    AWSResource,
    CommandResult,
    Commit,
    ComposeService,
    DockerObject,
    Endpoint,
    FileLocation,
    GitFile,
    HistoricalEvent,
    Link,
    Local,
    Pod,
    PodImage,
    Process,
    Record,
    RefError,
    Repository,
)

RELATIONS = {
    "file": ("repository",),
    "file_location": ("repository",),
    "git_commit": ("changed-files",),
    "container": ("image",),
    "process": ("executable",),
    "endpoint": ("owner",),
}
_GIT_FIELDS = ("git.status", "git.lastCommit")
FIELDS = {
    "file": _GIT_FIELDS,
    "file_location": _GIT_FIELDS,
    "container": ("docker.image", "docker.status", "docker.ports"),
}

_COMMON = ("inspect", "tag", "note", "meta")
CAPABILITIES = {
    "file": (*_COMMON, "open"),
    "file_location": (*_COMMON, "open"),
    "directory": (*_COMMON, "open", "ls"),
    "executable": (*_COMMON, "run"),
    "url": (*_COMMON, "open"),
    "collection": _COMMON,
    "container": (*_COMMON, "logs", "restart"),
    "image": _COMMON,
    "pod": _COMMON,
    "pod_image": _COMMON,
    "ec2": _COMMON,
    "rds": _COMMON,
    "s3": _COMMON,
    "aws_subnet": _COMMON,
    "aws_vpc": _COMMON,
    "git_commit": _COMMON,
    "git_file": _COMMON,
    "timeline_event": _COMMON,
    "endpoint": _COMMON,
    "compose_service": _COMMON,
    "git_repo": _COMMON,
    "process": _COMMON,
    "command_result": _COMMON,
}

for _kind, _caps in CAPABILITIES.items():
    if _kind in RELATIONS:
        CAPABILITIES[_kind] += ("follow",)
    if _kind in FIELDS:
        CAPABILITIES[_kind] += ("enrich",)


@dataclass(frozen=True)
class Selector:
    kinds: tuple[str, ...]
    pattern: str

    @classmethod
    def build(cls, kind: str | None, name: str, capability: str | None) -> "Selector":
        kinds = tuple(k for k in CAPABILITIES if k != "collection")
        if kind is not None:
            if kind not in kinds:
                raise RefError("invalid_type", "Valid types are " + ", ".join(kinds) + ".")
            kinds = (kind,)
        if capability is not None:
            if not any(capability in caps for caps in CAPABILITIES.values()):
                raise RefError(
                    "invalid_capability",
                    "See ref select --help or inspect a resource for supported capabilities.",
                )
            kinds = tuple(k for k in kinds if capability in CAPABILITIES[k])
        if not name or len(name) > 256 or not name.isprintable():
            raise RefError(
                "invalid_pattern", "Use a printable name pattern of 1 to 256 characters."
            )
        return cls(kinds, name.casefold())

    def matches(self, record: Record) -> bool:
        item = record.resource
        if item.kind not in self.kinds:
            return False
        names = [alias[1:] for alias in record.aliases if not alias[1:].isdigit()]
        if isinstance(item, Local):
            names.append(Path(item.path).name or Path(item.path).anchor)
        if isinstance(item, FileLocation):
            names.append(Path(item.file.path).name)
        if isinstance(item, Endpoint):
            names.append(item.host)
        if isinstance(item, GitFile):
            names.append(Path(item.path).name)
        if isinstance(item, HistoricalEvent):
            names.append(item.summary)
        if isinstance(item, Link):
            names.append(urlsplit(item.url).hostname or "")
        if isinstance(item, DockerObject | Process | ComposeService | Pod | PodImage):
            names.append(item.name)
        if isinstance(item, AWSResource | AWSNetwork):
            names.append(item.id)
        if isinstance(item, Repository | Commit):
            names.append(Path(item.repo.path).name)
        if isinstance(item, Commit):
            names.append(item.hash)
        if isinstance(item, CommandResult):
            names.append(item.operation)
        return any(fnmatchcase(name.casefold(), self.pattern) for name in names)
