"""Resource-scoped annotations and immutable, flat collections."""

from collections.abc import Callable, Iterable
from uuid import UUID

from refshell.adapters import aws, docker, kubernetes
from refshell.core.metadata import checked_text, metadata_key, tag_name
from refshell.core.models import (
    AWSResource,
    Collection,
    DockerObject,
    Pod,
    Record,
    Reference,
    RefError,
)
from refshell.core.references import View, describe, preflight, properties
from refshell.core.selectors import Selector
from refshell.core.storage import Store


def unique(records: Iterable[Record]) -> list[Record]:
    by_id: dict[UUID, Record] = {}
    for record in records:
        by_id.setdefault(record.resource.resource_id, record)
        if len(by_id) > 1000:
            raise RefError("selection_limit", "Choose at most 1000 resources.", 6)
    return list(by_id.values())


class Organization:
    def __init__(self, store: Store):
        self.store = store

    def _lookup(self, token: str) -> Record:
        ref = Reference.parse(token)
        if ref.field:
            raise RefError("expected_resource", "Choose a resource without a property.")
        return self.store.lookup(ref)

    def _record(self, token: str) -> Record:
        record = self._lookup(token)
        if not isinstance(record.resource, Pod | AWSResource):
            properties(record.resource)
        return record

    def _members(self, source: str) -> list[Record]:
        item = self._record(source).resource
        if not isinstance(item, Collection):
            raise RefError("expected_collection", "Choose a saved collection.")
        return self.store.members(item)

    def _snapshot(self, records: list[Record], name: str | None, replace: bool) -> View:
        if replace and not name:
            raise RefError("missing_alias", "Specify the snapshot name to replace.")
        result = preflight(records)
        if name is not None:
            saved = self.store.save(Collection(count=len(records)), name, replace, records)
            result["collection"] = describe(saved)
        return result

    def select(
        self,
        selector: Selector,
        source: str | None,
        name: str | None,
        replace: bool,
        namespace: str | None = None,
        region: str | None = None,
    ) -> View:
        is_aws = len(selector.kinds) == 1 and selector.kinds[0] in aws.KINDS
        if region is not None and (source is not None or not is_aws):
            raise RefError("aws_region", "Use --region with live --type ec2, rds or s3.")
        if namespace is not None and (source is not None or selector.kinds != ("pod",)):
            raise RefError("invalid_namespace", "Use --namespace with live --type pod only.")
        if (
            source is None
            and len(selector.kinds) == 1
            and (is_aws or selector.kinds[0] in ("container", "image", "pod"))
        ):
            if replace and not name:
                raise RefError("missing_alias", "Specify the snapshot name to replace.")
            live: list[tuple[DockerObject | Pod | AWSResource, View]]
            if is_aws:
                self.store.check_name(name, replace)
                live = [(r.item, r.details()) for r in aws.listing(selector.kinds[0], region)]
            elif selector.kinds == ("pod",):
                self.store.check_name(name, replace)
                live = [(obs.pod, obs.details()) for obs in kubernetes.listing(namespace)]
            else:
                session = docker.Session.connect()
                kind: docker.Kind = "container" if selector.kinds[0] == "container" else "image"
                live = list(session.rows(kind, session.listing(kind)))
            stored = self.store.discovered([obj for obj, _ in live])
            rows = [
                row for record, row in zip(stored, live, strict=True) if selector.matches(record)
            ]
            if name is None:
                return {
                    "items": [
                        describe(record, details=row[1])
                        for record, row in zip(stored, live, strict=True)
                        if selector.matches(record)
                    ]
                }
            collection = Collection(count=len(rows))
            saved = self.store.save(collection, name, replace, [obj for obj, _ in rows])
            members = self.store.members(collection)
            return {
                "collection": describe(saved),
                "items": [
                    describe(member, details=row[1])
                    for member, row in zip(members, rows, strict=True)
                ],
            }
        if source is None:
            records = self.store.select(selector.kinds, selector.matches)
        else:
            candidates = self._source(source)
            records = unique(r for r in candidates if selector.matches(r))
        return self._snapshot(records, name, replace)

    def _source(self, source: str) -> list[Record]:
        if source.startswith("#"):
            return self.store.tagged(tag_name(source))
        return self._members(source)

    def group(self, name: str, sources: list[str], replace: bool) -> View:
        records = unique(record for source in sources for record in self._source(source))
        if any(isinstance(record.resource, Collection) for record in records):
            raise RefError(
                "nested_collection", "Filter the tag to individual resources with select."
            )
        return self._snapshot(records, name, replace)

    def find(self, tag: str) -> View:
        return preflight(self.store.tagged(tag_name(tag)))

    def tag(
        self,
        token: str,
        raw: str | list[str],
        *,
        remove: bool,
        members: bool,
        confirm: Callable[[str, str, list[Record]], bool],
    ) -> View:
        labels: dict[str, str] = {}
        for value in [raw] if isinstance(raw, str) else raw:
            label = tag_name(value)
            labels.setdefault(label.lower(), label)
        tag = ",".join(labels.values())
        action = "untag" if remove else "tag"
        if members:
            records = unique(self._members(token))
            preflight(records)
            if records and not confirm(action, tag, records):
                raise RefError("approval_refused", "Member changes require confirmation.", 5)
            # Do not resolve an alias again after preview. Keep the approved UUIDs.
            items = preflight(records)["items"]
            assert isinstance(items, list)
        else:
            record = self._lookup(token)
            records = [record]
            items = [describe(record, summary=isinstance(record.resource, Pod | AWSResource))]
        updated = self.store.change_tags(records, list(labels.values()), remove)
        for item, current in zip(items, updated, strict=True):
            item["tags"] = current
        return {
            "operation": action,
            "tag": tag,
            "targets": len(records),
            "reference": token,
            "members": members,
            "items": items,
        }

    def note(self, token: str, text: str) -> View:
        value = checked_text(text, note=True) if text else None
        record = self._record(token)
        self.store.annotate(record, "note", value)
        return {"reference": token, "status": "saved" if value else "removed"}

    def meta(self, token: str, raw: str, *, value: str | None = None, unset: bool = False) -> View:
        key = metadata_key(raw)
        record = self._record(token)
        if unset:
            self.store.annotate(record, key, None)
            return {"key": key, "status": "removed"}
        if value is not None:
            self.store.annotate(record, key, checked_text(value))
            return {"key": key, "status": "saved"}
        if key not in record.metadata:
            raise RefError("missing_metadata", "No value stored for this key.", 3)
        return {"key": key, "value": record.metadata[key]}
