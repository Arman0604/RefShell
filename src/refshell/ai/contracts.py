"""Closed vocabulary for the two model calls. No file, execution or network tools."""

from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Signal(Contract):
    evidence_id: UUID
    src_id: UUID
    dst_id: UUID
    kind: Literal["require_config", "open_config", "http_request", "socket_peer", "published_ports"]
    line: int | None = None


class Selection(Contract):
    evidence_ids: list[str] = Field(max_length=24)


class Proposal(Contract):
    src_id: str
    dst_id: str
    relation: Literal["reads_config", "calls"]
    evidence_ids: list[str] = Field(min_length=1, max_length=2)


class Proposals(Contract):
    edges: list[Proposal] = Field(max_length=12)


class Hazard(Contract):
    before: int
    after: int
    reason: Literal["availability", "worktree", "overlap"]


class Findings(Contract):
    hazards: list[Hazard] = Field(max_length=28)


class Action(Contract):
    step_id: int
    after: list[int] = Field(max_length=16)


class Schedule(Contract):
    steps: list[Action] = Field(max_length=16)


class Citation(Contract):
    event_id: str
    time: str


class Hypothesis(Contract):
    change_id: str
    failure_id: str


class ChangeSummary(Contract):
    """A ranking over evidence. Explanations and timestamps are verified locally."""

    facts: list[Citation] = Field(max_length=8)
    impacts: list[str] = Field(max_length=6)
    hypotheses: list[Hypothesis] = Field(max_length=4)
    missing: list[str] = Field(max_length=8)


class IntentChoice(Contract):
    operation: Literal[
        "inspect", "logs", "dependencies", "dependents", "list", "graph", "clarify", "unsupported"
    ]
    resource_id: str | None


class Provider(Protocol):
    async def ask(self, schema: type[Contract], payload: str) -> object: ...
