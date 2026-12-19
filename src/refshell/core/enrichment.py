"""Batch provider observations and store them separately from user annotations."""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from refshell.adapters import docker, git
from refshell.adapters import filesystem as fs
from refshell.core.models import (
    Collection,
    DockerObject,
    FileLocation,
    Local,
    RefError,
    Worktree,
)
from refshell.core.references import PartialResult, View, describe, properties
from refshell.core.relations import inputs
from refshell.core.selectors import FIELDS
from refshell.core.storage import Store


def _git_values(paths: set[Path], history: bool) -> dict[Path, View | RefError]:
    parents: dict[Path, Worktree | RefError] = {}
    groups: dict[Worktree, set[Path]] = {}
    result: dict[Path, View | RefError] = {}
    for path in paths:
        parent = path.parent
        if parent not in parents:
            try:
                parents[parent] = git.worktree(parent)
            except RefError as exc:
                parents[parent] = exc
        repo = parents[parent]
        if isinstance(repo, RefError):
            if repo.code == "outside_repository":
                result[path] = {
                    "git.status": {"state": "outside_repository"},
                    "git.lastCommit": None,
                }
            else:
                result[path] = repo
        elif path.is_relative_to(repo.path):
            groups.setdefault(repo, set()).add(path)
        else:
            result[path] = RefError("invalid_repository", "File is outside the worktree.", 3)
    for group, files in groups.items():
        try:
            result.update(git.file_metadata(group, files, history))
        except RefError as exc:
            result.update(dict.fromkeys(files, exc))
    return result


def _observations(values: View, fields: list[str]) -> dict[str, View]:
    observed = datetime.now(UTC).isoformat()
    return {
        field: {
            "value": values[field],
            "source": field.split(".")[0],
            "observed_at": observed,
            "status": "ok" if values[field] is not None else "not_applicable",
        }
        for field in fields
    }


def enrich(store: Store, token: str, raw: str) -> View:
    fields = list(dict.fromkeys(f.strip() for f in raw.split(",")))
    if any(not any(f in supported for supported in FIELDS.values()) for f in fields):
        raise RefError("unsupported_field", "Unknown enrichment field. See ref enrich --help.")
    source, records = inputs(store, token)
    if not any(set(fields).issubset(supported) for supported in FIELDS.values()):
        raise RefError("unsupported_field", "Choose fields from the same provider.")
    if records and not any(set(fields).issubset(FIELDS.get(r.resource.kind, ())) for r in records):
        raise RefError("unsupported_field", "These fields are unavailable for the input type.")

    errors: dict[str, RefError] = {}
    paths: dict[str, Path] = {}
    details: dict[str, View] = {}
    updates: dict[str, dict[str, View]] = {}
    session: docker.Session | None = None
    for record in records:
        item = record.resource
        rid = str(item.resource_id)
        try:
            if not set(fields).issubset(FIELDS.get(item.kind, ())):
                raise RefError("unsupported_field", "Unsupported member type.")
            if isinstance(item, Local | FileLocation):
                file = item.file if isinstance(item, FileLocation) else item
                fs.properties(file)
                paths[rid] = Path(file.path)
            elif isinstance(item, DockerObject):
                session = session or docker.Session.connect()
                data = session.validate(item)
                details[rid] = data
                values = {
                    "docker.image": {"id": data["image_id"], "name": data["image"]},
                    "docker.status": data["status"],
                    "docker.ports": data["published_ports"],
                }
                updates[rid] = _observations(values, fields)
        except RefError as exc:
            errors[rid] = exc
    git_data = _git_values(set(paths.values()), "git.lastCommit" in fields)
    rows = []
    for record in records:
        rid = str(record.resource.resource_id)
        if rid in paths:
            observed = git_data[paths[rid]]
            if isinstance(observed, RefError):
                errors[rid] = observed
            else:
                try:
                    details[rid] = properties(record.resource)
                    updates[rid] = _observations(observed, fields)
                except RefError as exc:
                    errors[rid] = exc
        if rid in errors:
            if not isinstance(source.resource, Collection):
                raise errors[rid]
            row = describe(record, details={"error": errors[rid].code, "status": "unavailable"})
            if rid in paths:
                row["path"] = str(paths[rid])
        else:
            merged = {**record.enrichments, **updates[rid]}
            row = describe(replace(record, enrichments=merged), details=details[rid])
        rows.append(row)
    store.enrich(updates)
    result: View = {"items": rows, "fields": fields, "updated": len(updates)}
    if isinstance(source.resource, Collection):
        result["collection"] = describe(source)
    if errors:
        raise PartialResult(result, "Only verified resources were updated.")
    return result
