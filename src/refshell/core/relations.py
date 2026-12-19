"""Resolve relationships against fixed input identities with per-input evidence."""

from datetime import UTC, datetime
from pathlib import Path

from refshell.adapters import docker, git, process
from refshell.adapters import filesystem as fs
from refshell.core.models import (
    Collection,
    Commit,
    DockerObject,
    Endpoint,
    FileLocation,
    Local,
    Process,
    Record,
    Reference,
    RefError,
    Repository,
    Resource,
    Worktree,
)
from refshell.core.references import PartialResult, View, describe
from refshell.core.selectors import RELATIONS
from refshell.core.storage import Store, identity_key


def inputs(store: Store, token: str) -> tuple[Record, list[Record]]:
    ref = Reference.parse(token)
    if ref.field:
        raise RefError("expected_resource", "Use a resource or collection without a property.")
    source = store.lookup(ref)
    item = source.resource
    return source, store.members(item) if isinstance(item, Collection) else [source]


def _owners(item: Endpoint) -> tuple[list[Resource], list[str]]:
    processes, warnings = process.owners(item)
    targets: list[Resource] = list(processes)
    try:
        session = docker.Session.connect()
        listing = session.listing("container", all_containers=False)
        for obj, details in session.rows("container", listing):
            ports = details["published_ports"]
            assert isinstance(ports, list)
            if details["status"] == "running" and any(
                p["protocol"] == item.protocol
                and p["host_port"] == item.port
                and process.binding_matches(item, p["host"])
                for p in ports
            ):
                targets.append(obj)
    except RefError as exc:
        if exc.code != "missing_tool":
            warnings.append(exc.code)
    if not targets:
        warnings.append("no_verified_owner")
    return targets, warnings


def _discover(
    item: Resource, relation: str, roots: dict[Path, Worktree]
) -> tuple[list[Resource], list[str]]:
    if relation not in RELATIONS.get(item.kind, ()):
        raise RefError("unsupported_relation", f"{item.kind} does not support {relation}.")
    if isinstance(item, DockerObject):
        session = docker.Session.connect()
        oid = str(session.validate(item)["image_id"])
        details = session.details("image", oid)
        if details["id"] != oid:
            raise RefError("stale_reference", "Image ID changed.", 3)
        return [session.object("image", details)], []
    if isinstance(item, Commit):
        return list(git.changed_files(item)), []
    if isinstance(item, Local | FileLocation):
        file = item.file if isinstance(item, FileLocation) else item
        fs.properties(file)
        parent = Path(file.path).parent
        if parent not in roots:
            roots[parent] = git.worktree(parent)
        return [Repository(repo=roots[parent])], []
    if isinstance(item, Process):
        path = process.inspect(item)["executable"]
        if not isinstance(path, str) or not Path(path).is_absolute():
            raise RefError("process_denied", "No verified process executable available.", 4)
        tool = fs.local(Path(path), executable=True)
        if process.inspect(item)["executable"] != path:
            raise RefError("stale_reference", "Process executable changed.", 3)
        return [tool], []
    if isinstance(item, Endpoint):
        return _owners(item)
    raise RefError("unsupported_relation", "No relationship for this resource.")


_EVIDENCE = {
    "image": "docker.inspect.image_id",
    "git_file": "git.diff-tree",
    "git_repo": "git.rev-parse",
    "executable": "process.exe",
    "process": "local_socket",
    "container": "docker.published_port",
}


def follow(store: Store, token: str, relation: str, save: str | None, replace: bool) -> View:
    source, records = inputs(store, token)
    if not any(relation in names for names in RELATIONS.values()):
        raise RefError("unsupported_relation", "Unknown relation. See ref follow --help.")
    if records and not any(relation in RELATIONS.get(r.resource.kind, ()) for r in records):
        raise RefError("unsupported_relation", "This relation is unavailable for these resources.")
    store.check_name(save, replace)
    unique: dict[str, Resource] = {}
    mapping: list[View] = []
    keys: list[list[str]] = []
    partial = False
    roots: dict[Path, Worktree] = {}
    for record in records:
        item = record.resource
        row: View = {
            "input_id": str(item.resource_id),
            "input_aliases": record.aliases,
            "relation": relation,
        }
        try:
            found, warnings = _discover(item, relation, roots)
            if warnings:
                partial = True
                row["warnings"] = warnings
        except RefError as exc:
            if not isinstance(source.resource, Collection):
                raise
            partial = True
            found = []
            row["error"] = exc.code
        row["observed_at"] = datetime.now(UTC).isoformat()
        ids = []
        for target in found:
            key = identity_key(target)
            unique.setdefault(key, target)
            ids.append(key)
            if len(unique) > 1000:
                raise RefError("selection_limit", "More than 1000 related resources.", 6)
        keys.append(ids)
        mapping.append(row)

    result: View = {"relation": relation, "mapping": mapping}
    resources = list(unique.values())
    single = not isinstance(source.resource, Collection) and relation not in (
        "changed-files",
        "owner",
    )
    if save and single and resources:
        outputs = [store.save(resources[0], save, replace)]
    elif save and (resources or not partial):
        group = Collection(count=len(resources))
        result["collection"] = describe(store.save(group, save, replace, resources))
        outputs = store.members(group)
    else:
        outputs = store.register_many(resources)
    by_key = dict(zip(unique, outputs, strict=True))
    for row, matches in zip(mapping, keys, strict=True):
        row["output_ids"] = [str(by_key[k].resource.resource_id) for k in matches]
        row["output_aliases"] = [by_key[k].aliases for k in matches]
        row["evidence"] = [_EVIDENCE[by_key[k].resource.kind] for k in matches]
    rows = [describe(r, summary=True) for r in outputs]
    partial |= any("error" in row for row in rows)
    result.update(items=rows, count=len(rows), complete=not partial)
    if partial:
        raise PartialResult(result, "Some relationships could not be verified. See mapping.")
    return result
