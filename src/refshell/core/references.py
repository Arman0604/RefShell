"""Reference operations. Persist identities, recompute metadata on use."""

from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

from refshell.adapters import aws, browser, docker, git, kubernetes, launch, process
from refshell.adapters import filesystem as fs
from refshell.core.config import Settings
from refshell.core.metadata import tag_name
from refshell.core.models import (
    AWSNetwork,
    AWSResource,
    Collection,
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
    Reference,
    RefError,
    Repository,
    Resource,
)
from refshell.core.selectors import CAPABILITIES, FIELDS, RELATIONS
from refshell.core.storage import Store

type View = dict[str, object]


def properties(resource: Resource) -> View:
    if isinstance(resource, AWSResource):
        return aws.validate(resource).details()
    if isinstance(resource, AWSNetwork):
        return {"region": resource.region, "id": resource.id, "status": "declared"}
    if isinstance(resource, Pod):
        return kubernetes.Session.connect().validate(resource).details()
    if isinstance(resource, PodImage):
        return {"name": resource.name, "status": "declared"}
    if isinstance(resource, HistoricalEvent):
        return {**resource.model_dump(exclude={"resource_id", "kind"}), "status": "historical"}
    if isinstance(resource, DockerObject):
        return docker.Session.connect().validate(resource)
    if isinstance(resource, ComposeService):
        return {"name": resource.name, "project": resource.project, "status": "stored"}
    if isinstance(resource, Endpoint):
        return process.endpoint_details(resource)
    if isinstance(resource, GitFile):
        return {
            "path": resource.path,
            "hash": resource.hash,
            "change": resource.change,
            "previous_path": resource.previous_path,
            "repository": resource.repo.path,
            "status": "historical",
        }
    if isinstance(resource, Repository | Commit):
        return git.inspect(resource)
    if isinstance(resource, Process):
        return process.inspect(resource)
    if isinstance(resource, CommandResult):
        state = "timeout" if resource.timed_out else "failed" if resource.exit_code else "succeeded"
        data = resource.model_dump(exclude={"resource_id", "kind", "merge"})
        if resource.merge:
            return {**data, **resource.merge.model_dump()}
        return {**data, "status": state}
    if isinstance(resource, FileLocation):
        return {**fs.properties(resource.file), "line": resource.line, "column": resource.column}
    if isinstance(resource, Local):
        return dict(fs.properties(resource))
    if isinstance(resource, Link):
        url = browser.link(resource.url).url
        return {"url": url, "host": urlsplit(url).hostname or ""}
    return {"count": resource.count}


def scalar(resource: Resource, field: str | None) -> str | int:
    if not field:
        if isinstance(resource, GitFile | HistoricalEvent):
            raise RefError("historical_path", "Historical paths cannot be used as live files.")
        if isinstance(resource, Collection):
            raise RefError("collection_argument", "Select a collection member using [index].")
        if isinstance(resource, AWSResource | AWSNetwork):
            field = "id"
        elif isinstance(resource, Pod):
            field = "uid"
        elif isinstance(resource, PodImage):
            field = "name"
        elif isinstance(resource, DockerObject):
            field = "id"
        elif isinstance(resource, Process):
            field = "pid"
        elif isinstance(resource, Commit):
            field = "hash"
        else:
            field = "url" if isinstance(resource, Link) else "path"
    values = properties(resource)
    if field not in values:
        raise RefError("unknown_property", "Available properties are " + ", ".join(values) + ".")
    value = values[field]
    if not isinstance(value, str | int | float):
        raise RefError("not_scalar", "Choose an available scalar property.")
    return str(value) if isinstance(value, float) else value


def describe(record: Record, *, summary: bool = False, details: View | None = None) -> View:
    item = record.resource
    view: View = {
        "resource_id": str(item.resource_id),
        "kind": item.kind,
        "aliases": record.aliases,
        "tags": record.tags,
        "note": record.note,
        "metadata": record.metadata,
        "capabilities": CAPABILITIES[item.kind],
        "relations": RELATIONS.get(item.kind, ()),
        "enrichment_fields": FIELDS.get(item.kind, ()),
        "enrichments": record.enrichments,
    }
    if summary and isinstance(item, AWSResource) and details is None:
        details = aws.stored(item)
    if summary and isinstance(item, Pod) and details is None:
        # Browsing the local store must never initiate cluster requests.
        details = kubernetes.stored(item)
    try:
        view.update(properties(item) if details is None else details)
        view.setdefault(
            "status",
            "stored" if isinstance(item, (Link, Collection, CommandResult)) else "available",
        )
    except RefError as exc:
        if not summary or exc.status not in (3, 4, 5, 6):
            raise
        if isinstance(item, Local):
            view["path"] = item.path
        if isinstance(item, FileLocation):
            view.update(path=item.file.path, line=item.line, column=item.column)
        view.update(status="stale" if exc.status == 3 else "unavailable", error=exc.code)
    if isinstance(item, Local) and not item.inode:
        view["identity"] = "path only"
    return view


class PartialResult(RefError):
    def __init__(
        self, data: View, message: str = "Some targets are stale or unavailable. No changes made."
    ):
        super().__init__("partial_result", message, 6)
        self.data = data


def preflight(records: list[Record], header: View | None = None) -> View:
    """Keep all rows, including stale ones, and fail before any change."""
    items = [describe(record, summary=True) for record in records]
    result: View = {**(header or {}), "items": items}
    if any("error" in row for row in items):
        raise PartialResult(result)
    return result


class References:
    def __init__(self, settings: Settings):
        self.store = Store(settings.data_dir)
        self.editor = settings.preferences.editor
        self.open_limit = settings.preferences.open_limit

    def target(self, token: str) -> Resource:
        ref = Reference.parse(token)
        if ref.field:
            raise RefError("expected_resource", "Use a reference without a property.")
        item = self.store.lookup(ref).resource
        properties(item)
        return item

    def resolve_pin(self, value: str) -> Resource:
        resource: Resource
        if not value:
            raise RefError("missing_target", "Provide a path, HTTP(S) URL, tool or reference.")
        if value.startswith("@"):
            resource = self.target(value)
        elif value.startswith("container:"):
            resource = docker.pin("container", value[10:])
        elif value.startswith("image:"):
            resource = docker.pin("image", value[6:])
        elif value.startswith("endpoint:"):
            resource = process.endpoint(value[9:])
        elif value.startswith("process:"):
            resource = process.pin(value[8:])
        elif value.startswith("git:"):
            resource = git.pin(value[4:])
        elif value.startswith("repo:"):
            resource = Repository(repo=git.worktree(fs.canonical(Path(value[5:] or "."))))
        elif value.startswith("tool:"):
            resource = fs.program(value[5:])
        elif "://" in value or value.lower().startswith(("http:", "https:")):
            resource = browser.link(value)
        else:
            resource = fs.local(Path(value))
        return resource

    def pin(self, value: str, name: str | None, replace: bool, region: str | None = None) -> View:
        if value.startswith("aws:"):
            self.store.check_name(name, replace)
            result = aws.pin(value.removeprefix("aws:"), region)
            return describe(self.store.save(result.item, name, replace), details=result.details())
        if region is not None:
            raise RefError("aws_region", "Use --region with an aws: target only.")
        if value.startswith("@"):
            ref = Reference.parse(value)
            if ref.field:
                raise RefError("expected_resource", "Use a reference without a property.")
            item = self.store.lookup(ref).resource
            verified = properties(item)
            return describe(self.store.save(item, name, replace), details=verified)
        if value.startswith("k8s:pod:"):
            self.store.check_name(name, replace)
            observation = kubernetes.pin(value.removeprefix("k8s:pod:"))
            saved = self.store.save(observation.pod, name, replace)
            return describe(saved, details=observation.details())
        resource = self.resolve_pin(value)
        # Initializing the store can change a parent directory's size and mtime.
        details = None if resource.kind == "directory" else properties(resource)
        return describe(self.store.save(resource, name, replace), details=details)

    def show(self, token: str, *, inspect: bool = False) -> View:
        if inspect and token.startswith("#"):
            tag = tag_name(token)
            records = self.store.tagged(tag)
            return preflight(records, {"tag": tag, "count": len(records)})
        ref = Reference.parse(token)
        record = self.store.lookup(ref)
        if isinstance(record.resource, CommandResult):
            stdout, stderr, rows = self.store.capture_output(record.resource)
            streams = {"stdout": stdout, "stderr": stderr}
            if ref.field in streams:
                return {"value": streams[ref.field]}
            if not ref.field:
                view = describe(record)
                view.update(streams)
                if record.resource.operation == "merge":
                    view["items"] = [describe(row) for row in rows]
                elif rows:
                    view["rows"] = [
                        {"resource_id": str(r.resource.resource_id), "aliases": r.aliases}
                        for r in rows
                    ]
                return view
        if ref.field:
            return {"value": scalar(record.resource, ref.field)}
        details = properties(record.resource)
        view = describe(record, details=details)
        if inspect:
            view["properties"] = list(details)
            if isinstance(record.resource, Collection):
                members = self.store.members(record.resource)
                view["member_ids"] = [str(r.resource.resource_id) for r in members]
                return preflight(members, view)
        return view

    def listing(self, limit: int, offset: int) -> list[View]:
        return [describe(record, summary=True) for record in self.store.records(limit, offset)]

    def forget(self, token: str) -> None:
        self.store.forget(Reference.parse(token))

    def ls(self, source: str, name: str | None, replace: bool) -> tuple[View | None, list[View]]:
        if not source:
            raise RefError("not_directory", "ls requires a directory.")
        directory = self.target(source) if source.startswith("@") else fs.local(Path(source))
        if not isinstance(directory, Local):
            raise RefError("not_directory", "ls requires a directory.")
        members = fs.directory_items(directory)
        if name is None:
            if replace:
                raise RefError("missing_alias", "Use --save with --replace.")
            return None, [{"kind": m.kind, **properties(m)} for m in members]
        collection = Collection(count=len(members))
        saved = self.store.save(collection, name, replace, members)
        return describe(saved), [describe(r, summary=True) for r in self.store.members(collection)]

    def open_locations(
        self, locations: list[FileLocation], confirm: Callable[[str, list[str]], bool]
    ) -> View:
        if len(locations) > self.open_limit and not confirm(
            f"Open all {len(locations)} locations (limit {self.open_limit})?",
            [f"{loc.file.path}:{loc.line}:{loc.column}" for loc in locations],
        ):
            raise RefError("approval_refused", "Opening this many locations requires approval.", 5)
        rows: list[View] = []
        sent = 0
        for loc in locations:
            row: View = {
                "path": loc.file.path,
                "line": loc.line,
                "column": loc.column,
                "kind": loc.kind,
            }
            try:
                launch.open_editor(loc.file, self.editor, line=loc.line, column=loc.column)
                sent += 1
                row["status"] = "requested"
            except RefError as exc:
                row.update(status="failed", error=exc.code)
            rows.append(row)
        result: View = {"requested": sent, "failed": len(rows) - sent, "items": rows}
        if sent != len(rows):
            raise PartialResult(result, "Some editor requests failed.")
        return result

    def open(
        self,
        token: str,
        line: int | None,
        column: int | None,
        confirm: Callable[[str, list[str]], bool],
    ) -> View:
        ref = Reference.parse(token)
        if ref.field:
            raise RefError("expected_resource", "Choose a resource without a property.")
        item = self.store.lookup(ref).resource
        if line is not None or column is not None:
            if not isinstance(item, Local) or item.kind != "file" or line is None:
                raise RefError("invalid_location", "Use --line with an ordinary file.")
            properties(item)
            launch.open_editor(item, self.editor, line=line, column=column or 1)
            return {"status": "Launch request sent to editor."}
        if isinstance(item, FileLocation):
            return self.open_locations([item], confirm)
        if isinstance(item, Link):
            properties(item)
            browser.open_url(item)
            return {"status": "Launch request sent to browser."}
        if isinstance(item, Local) and item.kind != "executable":
            properties(item)
            launch.open_editor(item, self.editor)
            return {"status": "Launch request sent to editor."}
        if isinstance(item, Collection):
            members = self.store.members(item)
            locations = [m.resource for m in members if isinstance(m.resource, FileLocation)]
            if locations and len(locations) == len(members):
                return self.open_locations(locations, confirm)
            preflight(members)
            unsupported = sorted(
                {
                    member.resource.kind
                    for member in members
                    if "open" not in CAPABILITIES[member.resource.kind]
                }
            )
            if unsupported:
                raise RefError(
                    "incompatible_members",
                    "Open is unavailable for member types " + ", ".join(unsupported) + ".",
                )
            raise RefError("unsupported_open", "Choose one member with a zero-based index.")
        raise RefError("unsupported_open", "Open a file, directory, or URL.")

    def expand(self, arg: str) -> str:
        if arg.startswith("@@"):
            return arg[1:]
        if not arg.startswith("@"):
            return arg
        ref = Reference.parse(arg)
        item = self.store.lookup(ref).resource
        if isinstance(item, HistoricalEvent):
            raise RefError("historical_path", "Timeline entries cannot be passed to commands.")
        if isinstance(item, GitFile) and ref.field in (None, "path", "previous_path"):
            raise RefError("historical_path", "Historical paths cannot be used as live files.")
        expanded = str(scalar(item, ref.field))
        if expanded.startswith("-"):
            raise RefError("unsafe_argument", "Reference expands to an option-like value.", 5)
        return expanded

    def run(
        self, argv: list[str], timeout: int, stream: launch.Stream | None = None
    ) -> launch.Result:
        if not argv:
            raise RefError("missing_command", "Use ref run -- PROGRAM [ARGS...].")
        first = argv[0]
        if first.startswith("@") and not first.startswith("@@"):
            ref = Reference.parse(first)
            exe = self.store.lookup(ref).resource
            if (
                not isinstance(exe, Local)
                or exe.kind != "executable"
                or ref.field not in (None, "path")
            ):
                raise RefError("invalid_tool", "Pin a tool and use @tool or @tool.path.")
            prefix: list[str] = []
        else:
            exe, prefix = launch.command(self.expand(first))
        args = [self.expand(arg) for arg in argv[1:]]
        if stream is not None:
            return launch.run(exe, prefix + args, timeout, stream=stream)
        return launch.run(exe, prefix + args, timeout)
