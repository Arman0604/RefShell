"""Bounded local context. No CLI calls or provider-controlled file reads."""

import re
from pathlib import Path

from refshell.adapters import filesystem as fs
from refshell.core.models import (
    AWSResource,
    Collection,
    CommandResult,
    Commit,
    DockerObject,
    FileLocation,
    GitFile,
    Local,
    Record,
    Reference,
    RefError,
    Repository,
)
from refshell.core.references import References
from refshell.core.selectors import FIELDS, RELATIONS
from refshell.interactive.catalog import CATALOG, Question, Step
from refshell.interactive.session import State

# Keep collection indices and properties intact, but leave sentence punctuation out.
MENTION = re.compile(r"""(?<![\w@])@[^\s,?!'";:()]+""")


def mentions(text: str) -> list[str]:
    return list(dict.fromkeys(m[0].removesuffix(".") for m in MENTION.finditer(text)))


class Context:
    def __init__(self, state: State, refs: References):
        self.state = state
        self.refs = refs
        self.root = Path(state.cwd.path)
        self.calls = 0
        self._records: list[Record] | None = None
        self.choice: str | None = None

    def spend(self) -> None:
        self.calls += 1
        if self.calls > 12:
            raise RefError("intent_budget", "Too many lookups. Narrow the request.", 6)

    def records(self) -> list[Record]:
        if self._records is None:
            self.spend()
            store = self.refs.store
            self._records = store.records(257, 0) if store.path.is_file() else []
            if len(self._records) > 256:
                raise RefError(
                    "intent_limit", "Use a direct @reference with more than 256 resources.", 6
                )
        return self._records

    def lookup(self, alias: str) -> Record:
        if not self.refs.store.path.is_file():
            raise RefError("missing_reference", "No saved references in this store.", 3)
        return self.refs.store.lookup(Reference.parse(alias))

    def candidates(self, text: str, kinds: tuple[str, ...] = ()) -> list[str]:
        if self.choice:
            return [self.choice]
        explicit = mentions(text)
        if explicit:
            for token in explicit:
                if Reference.parse(token).field:
                    raise RefError("invalid_reference", "Choose a resource without a property.")
                self.lookup(token)
            return explicit[:8]
        words = re.findall(r"[a-z0-9_-]+", text.casefold())
        tokens = {
            w.lstrip("@")
            for w in words
            if w
            not in {
                "my",
                "the",
                "a",
                "all",
                "and",
                "in",
                "is",
                "as",
                "on",
                "of",
                "to",
                "for",
                "using",
            }
        }
        exact = []
        near = []
        for row in self.records():
            if kinds and row.resource.kind not in kinds:
                continue
            item = row.resource
            if isinstance(item, DockerObject) and row.aliases:
                names = set(item.name.casefold().split("-"))
                if (
                    item.name.casefold() in tokens
                    or names & tokens
                    or ("postgresql" in tokens and "postgres" in names)
                ):
                    near.append(
                        next((a for a in row.aliases if not a[1:].isdigit()), row.aliases[0])
                    )
            for alias in row.aliases:
                key = alias[1:].casefold()
                if key.isdigit():
                    continue
                if key in tokens or (key == "backendprocess" and {"backend", "process"} <= tokens):
                    exact.append(alias)
                    break
                if any(
                    len(t) >= 2
                    and (
                        key.startswith(t + "-")
                        or key.startswith(t + "_")
                        or (t == "postgresql" and key.startswith("postgres"))
                    )
                    for t in tokens
                ):
                    near.append(alias)
                    break
        return sorted(set(exact or near))[:8]

    def validate(self, step: Step) -> Record | None:
        if not step.target:
            return None
        row = self.lookup(step.target)
        spec = CATALOG[step.operation]
        item = row.resource
        if isinstance(item, AWSResource) and step.operation in {"inspect", "show"}:
            raise RefError(
                "explicit_aws", "Use ref inspect with the saved alias to request a live AWS read."
            )
        if spec.kinds and item.kind not in spec.kinds:
            raise RefError("intent_kind", f"{step.target} is incompatible with {step.operation}.")
        records = [row]
        if isinstance(item, Collection):
            if item.count > 1000:
                raise RefError("intent_limit", "Choose a smaller collection.", 6)
            records = self.refs.store.members(item)
            if not records:
                raise RefError("empty_selection", "The selected collection is empty.", 3)
        for member in records:
            resource = member.resource
            if step.operation == "follow" and step.value not in RELATIONS.get(resource.kind, ()):
                raise RefError(
                    "unsupported_relation", "This target does not support that relationship."
                )
            if step.operation == "enrich" and not set((step.value or "").split(",")) <= set(
                FIELDS.get(resource.kind, ())
            ):
                raise RefError("unsupported_field", "This target does not support that metadata.")
            if (
                step.operation == "open"
                and isinstance(item, Collection)
                and not isinstance(resource, FileLocation)
            ):
                raise RefError(
                    "intent_kind", "Open a collection of validated diagnostic locations."
                )
            if isinstance(resource, FileLocation):
                resource = resource.file
            path = None
            if isinstance(resource, Local):
                fs.properties(resource)
                path = resource.path
            if isinstance(resource, CommandResult):
                path = resource.cwd
            if isinstance(resource, (Repository, Commit, GitFile)):
                path = resource.repo.path
            if path and not Path(path).resolve().is_relative_to(self.root):
                raise RefError(
                    "intent_scope",
                    "Target outside this folder. Change directory or use an explicit command.",
                    5,
                )
        return row

    def pick(self, text: str, op: str, relation: str | None = None) -> str | Question:
        if not mentions(text) and re.search(r"\b(them|their|those|these|it)\b", text, re.I):
            last = self.state.last
            if not last or (last.kind != "collection" and not re.search(r"\bit\b", text, re.I)):
                return Question(message="Which saved collection do you mean?")
            if str(self.lookup(last.alias).resource.resource_id) != last.identity:
                raise RefError(
                    "stale_reference", "Previous result changed. Select it explicitly.", 3
                )
            return last.alias
        kinds = CATALOG[op].kinds
        if relation:
            kinds = tuple(k for k, v in RELATIONS.items() if relation in v) + ("collection",)
        if relation == "changed-files":
            kinds = ("git_commit",)
        if relation == "executable":
            kinds = ("process",)
        matches = self.candidates(text, kinds)
        if not matches and op == "resolve" and text == "test":
            matches = [
                r.aliases[0]
                for r in self.records()
                if r.aliases
                and isinstance(r.resource, CommandResult)
                and r.resource.activity == "test"
                and r.resource.cwd == str(self.root)
            ][:8]
        if (
            not matches
            and op == "enrich"
            and text.lower() in ("git status files", "files git status", "files last commit")
        ):
            matches = [
                r.aliases[0]
                for r in self.records()
                if r.aliases
                and isinstance(r.resource, Collection)
                and 0 < r.resource.count <= 100
                and self.file_group(r.resource)
            ][:8]
        if len(matches) == 1:
            return matches[0]
        return Question(message=f"Which saved resource should I use for {op}?", choices=matches)

    def file_group(self, collection: Collection) -> bool:
        self.spend()
        return all(m.resource.kind == "file" for m in self.refs.store.members(collection))
