"""Single-turn semantic fallback. Only opaque, scoped candidates enter the graph."""

import asyncio
import json
import re
from importlib import import_module
from typing import TypedDict, cast

from refshell.ai import cloud, workflow
from refshell.ai.contracts import IntentChoice, Provider
from refshell.console import Output
from refshell.core.models import RefError
from refshell.core.privacy import redact
from refshell.interactive.catalog import CATALOG, Question, Response, Unsupported, single
from refshell.interactive.tools import Context

READ = ("list", "graph", "inspect", "logs", "dependencies", "dependents")


class State(TypedDict, total=False):
    request: str
    choice: IntentChoice


async def classify(provider: Provider, payload: str) -> IntentChoice:
    graph = import_module("langgraph.graph")

    async def choose(state: State) -> State:
        async with asyncio.timeout(workflow.CALL_SECONDS):
            response = await provider.ask(IntentChoice, state["request"])
        return {"choice": IntentChoice.model_validate(response, strict=True)}

    flow = graph.StateGraph(State)
    flow.add_node("choose", choose)
    flow.set_entry_point("choose")
    flow.set_finish_point("choose")
    result = await flow.compile().ainvoke({"request": payload}, config={"recursion_limit": 3})
    return cast(IntentChoice, result["choice"])


def interpret(text: str, ctx: Context, out: Output) -> Response:
    state = ctx.state
    if not state.provider:
        return Unsupported(
            message=(
                "Try a direct command, or start ref shell --provider groq "
                "or ref shell --provider openai for questions."
            )
        )
    if (
        len(text) > 512
        or redact(text) != text
        or re.search(
            r"[\\/=:]|[A-Za-z0-9_-]{36}|\b(password|token|secret|key|credentials?|bearer)\b",
            text,
            re.I,
        )
    ):
        return Unsupported(
            message="Remove sensitive details, URLs and paths before cloud interpretation."
        )
    aliases = ctx.candidates(text)
    candidates = {}
    for index, alias in enumerate(aliases, 1):
        from refshell.interactive.catalog import Step

        row = ctx.validate(Step(operation="inspect", target=alias))
        assert row
        key = f"R{index}"
        candidates[key] = (alias, str(row.resource.resource_id), row.resource.kind)
        text = re.sub(r"(?<![\w-])@?" + re.escape(alias[1:]) + r"(?![\w-])", key, text, flags=re.I)
    if "@" in text:
        return Question(message="Which existing reference do you mean?", choices=aliases)
    payload = json.dumps(
        {
            "request": text,
            "resources": {k: v[2] for k, v in candidates.items()},
            "operations": {
                op: {
                    "purpose": CATALOG[op].description,
                    "arguments": CATALOG[op].args,
                    "kinds": CATALOG[op].kinds,
                    "example": CATALOG[op].example,
                }
                for op in READ
            },
        },
        separators=(",", ":"),
    )
    if len(payload.encode()) > 4096:
        raise RefError("intent_budget", "Shorten the request.", 6)
    label, model, key = cloud.select(state.provider, state.model)
    notice = (
        f"Project {ctx.root}. Send this filtered phrase and resource types to {label} "
        f"({model}) once? Provider charges may apply. Phrase: {text}"
    )
    if not cloud.check(out.approve_ai, notice, "send"):
        raise RefError(
            "ai_consent",
            "Nothing sent. To approve, repeat the request in a terminal and enter "
            "the full send code shown for that request.",
            5,
        )
    connect = cloud.prepare(label, model, key, out.prompt_groq_key)
    try:
        choice = asyncio.run(workflow.guarded(lambda: classify(connect(), payload)))
    except RefError as exc:
        raise RefError(exc.code, str(exc) + " Try a direct RefShell command.", exc.status) from None
    op = choice.operation
    rid = choice.resource_id
    if op in ("list", "graph", "unsupported", "clarify"):
        if rid is not None:
            raise RefError("ai_evidence", "Unexpected target in response.", 6)
        if op == "clarify":
            return Question(message="Specify a resource and a supported operation.")
        if op == "unsupported":
            return Unsupported(message="This request has no supported read-only interpretation.")
        return single(op)
    if not rid or rid not in candidates or len(candidates) != 1:
        raise RefError("ai_evidence", "No unique, verified target in the request.", 6)
    alias, uid, _ = candidates[rid]
    if str(ctx.lookup(alias).resource.resource_id) != uid:
        raise RefError("stale_reference", "Alias changed during interpretation.", 3)
    return single(op, target=alias)
