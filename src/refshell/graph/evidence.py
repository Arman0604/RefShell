"""Evidence contracts shared by discovery, storage and graph queries."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal, TypedDict

from refshell.core.models import Local, RefError, Resource
from refshell.core.storage import identity_key

type State = Literal["declared", "observed", "inferred", "user_confirmed", "unknown"]
type Relation = Literal[
    "contains",
    "includes",
    "runs_from",
    "uses_image",
    "listens_on",
    "publishes",
    "connects_to",
    "calls",
    "reads_config",
    "depends_on",
]
# Membership, port bindings and observed sockets do not establish dependencies.
OPERATIONAL = frozenset({"depends_on", "calls", "reads_config"})
SUPPORTED = frozenset({"declared", "user_confirmed"})


def now() -> datetime:
    return datetime.now(UTC)


@dataclass
class Snapshot:
    root: Local
    started: datetime = field(default_factory=now)
    nodes: dict[str, tuple[Resource, str]] = field(default_factory=dict)
    facts: dict[tuple[str, str, Relation, State], set[tuple[str, str]]] = field(
        default_factory=dict
    )
    warnings: set[str] = field(default_factory=set)

    def add(self, item: Resource, label: str) -> str:
        key = identity_key(item)
        self.nodes.setdefault(key, (item, label))
        if len(self.nodes) > 512:
            raise RefError("graph_limit", "Project exceeds 512 graph nodes.", 6)
        return key

    def link(
        self, src: str, dst: str, relation: Relation, state: State, source: str, locator: str
    ) -> None:
        if src not in self.nodes or dst not in self.nodes:
            raise RefError("missing_node", "Relationship refers to an unknown resource.", 3)
        self.facts.setdefault((src, dst, relation, state), set()).add((source, locator))
        if len(self.facts) > 1500:
            raise RefError("graph_limit", "Project exceeds 1500 relationships.", 6)


class Node(TypedDict):
    resource_id: str
    kind: str
    label: str
    aliases: list[str]


class Evidence(TypedDict):
    evidence_id: str
    source: str
    locator: str
    observed_at: str


class Edge(TypedDict):
    edge_id: str
    src_id: str
    dst_id: str
    relation: str
    status: str
    original_status: str
    observed_at: str
    expires_at: str
    evidence: list[Evidence]
    operational: bool


@dataclass
class Graph:
    run_id: str
    project_id: str
    observed_at: str
    nodes: dict[str, Node]
    edges: list[Edge]
    warnings: list[str]

    def view(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "project_id": self.project_id,
            "observed_at": self.observed_at,
            "nodes": list(self.nodes.values()),
            "edges": self.edges,
            "coverage_warnings": self.warnings,
        }
