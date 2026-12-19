"""Bounded agent workflow. Any returned IDs must be grounded in this invocation."""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from importlib import import_module
from typing import TypedDict, cast

from pydantic import ValidationError

from refshell.ai.contracts import Proposal, Proposals, Provider, Selection, Signal
from refshell.ai.inventory import Inventory
from refshell.ai.providers import CALL_SECONDS as CALL_SECONDS
from refshell.core.models import RefError

MAX_INPUT_BYTES = 16384
MAX_CALLS = 2


class State(TypedDict, total=False):
    source: list[Signal]
    selected: list[Signal]
    signals: list[Signal]
    proposals: list[Proposal]
    verified: list[Proposal]


def supported(edge: Proposal, facts: list[Signal]) -> bool:
    ids = set(edge.evidence_ids)
    cited = [s for s in facts if str(s.evidence_id) in ids]
    if len(cited) != len(edge.evidence_ids) or edge.src_id == edge.dst_id:
        return False
    if len(cited) == 1:
        s = cited[0]
        return (
            edge.src_id == str(s.src_id)
            and edge.dst_id == str(s.dst_id)
            and (
                (edge.relation == "reads_config" and s.kind in ("require_config", "open_config"))
                or (edge.relation == "calls" and s.kind == "http_request")
            )
        )
    peer = next((s for s in cited if s.kind == "socket_peer"), None)
    publication = next((s for s in cited if s.kind == "published_ports"), None)
    return (
        edge.relation == "calls"
        and peer is not None
        and publication is not None
        and str(peer.src_id) == edge.src_id
        and str(publication.src_id) == edge.dst_id
        and peer.dst_id == publication.dst_id
        and sum(s.kind == "published_ports" and s.dst_id == peer.dst_id for s in facts) == 1
    )


async def _run(provider: Provider, inventory: Inventory) -> State:
    graph = import_module("langgraph.graph")
    calls = 0
    remaining = MAX_INPUT_BYTES

    async def request(schema: type[Selection] | type[Proposals], signals: list[Signal]) -> object:
        nonlocal calls, remaining
        payload = json.dumps([s.model_dump(mode="json") for s in signals], separators=(",", ":"))
        calls += 1
        remaining -= len(payload.encode()) + len(json.dumps(schema.model_json_schema())) + 768
        if calls > MAX_CALLS or remaining < 0:
            raise RefError("ai_budget", "Analysis exceeded its request budget.", 6)
        async with asyncio.timeout(CALL_SECONDS):
            return await provider.ask(schema, payload)

    def collect(state: State) -> State:
        return {"source": inventory.source}

    async def select(state: State) -> State:
        facts = state["source"]
        if not facts:
            return {"selected": []}
        result = Selection.model_validate(await request(Selection, facts), strict=True)
        selected = set(result.evidence_ids)
        if not selected.issubset({str(s.evidence_id) for s in facts}):
            raise RefError("ai_evidence", "Unknown source evidence in model response.", 6)
        return {"selected": [s for s in facts if str(s.evidence_id) in selected]}

    def runtime(state: State) -> State:
        return {"signals": [*state["selected"], *inventory.runtime]}

    async def reason(state: State) -> State:
        facts = state["signals"]
        if not facts:
            return {"proposals": []}
        result = Proposals.model_validate(await request(Proposals, facts), strict=True)
        return {"proposals": result.edges}

    def verify(state: State) -> State:
        accepted: dict[tuple[str, str, str], Proposal] = {}
        for edge in state["proposals"]:
            if supported(edge, state["signals"]):
                accepted.setdefault((edge.src_id, edge.dst_id, edge.relation), edge)
        return {"verified": list(accepted.values())}

    workflow = graph.StateGraph(State)
    workflow.add_sequence([collect, select, runtime, reason, verify])
    workflow.set_entry_point("collect")
    workflow.set_finish_point("verify")
    return cast(State, await workflow.compile().ainvoke({}, config={"recursion_limit": 6}))


async def analyze(provider: Provider, inventory: Inventory) -> State:
    return await guarded(lambda: _run(provider, inventory))


async def guarded[T](run: Callable[[], Awaitable[T]]) -> T:
    # The CLI runs a single workflow. Keep SDK debug logging and environment-enabled
    # LangSmith tracing off even when the caller's environment requests them.
    previous = logging.root.manager.disable
    try:
        logging.disable(logging.CRITICAL)
        with import_module("langsmith").tracing_context(enabled=False):
            async with asyncio.timeout(32):
                return await run()
    except RefError:
        raise
    except ImportError:
        raise RefError("ai_missing", "Install RefShell with the ai extra.", 7) from None
    except TimeoutError:
        raise RefError("ai_timeout", "Analysis timed out. No proposals saved.", 6) from None
    except ValidationError:
        raise RefError("ai_response", "Invalid structured model response.", 6) from None
    except Exception:
        raise RefError(
            "ai_unavailable", "Analysis failed. Check model and provider access.", 6
        ) from None
    finally:
        logging.disable(previous)
