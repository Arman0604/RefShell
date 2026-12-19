"""One consented ranking call over a closed, read-only timeline projection."""

import asyncio
import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from refshell.adapters import filesystem as fs
from refshell.ai import cloud, workflow
from refshell.ai.contracts import ChangeSummary, Provider
from refshell.core.models import Local, RefError
from refshell.core.storage import Store
from refshell.graph import repository
from refshell.graph.evidence import Graph
from refshell.timeline.events import Timeline, TimelineEvent

MAX_EVENTS = 24
GAPS = {
    "no_failure": "No failed command or container failure was recorded in this evidence.",
    "no_history": "No dated events were found in the available history.",
    "no_graph": "No relevant current dependency path was found.",
    "no_runtime": "No process or TCP observations are available for this period.",
    "no_tracker": "File edits outside tracker sessions are unknown.",
    "incomplete": "Only part of the history was available for review.",
    "no_match": "No named resource matched this question in the available events.",
    "no_cause": "Timing alone cannot establish a cause.",
}


@dataclass
class Evidence:
    events: dict[str, TimelineEvent]
    paths: dict[str, tuple[str, str, str, str]]
    candidates: list[tuple[str, str]]
    gaps: list[str]
    payload: str


def _time(event: TimelineEvent) -> str:
    return event.sort_key()[0].isoformat(timespec="seconds")


def _describe(event: TimelineEvent) -> str:
    if event.source == "file":
        return (
            f"{event.operation.title() if event.operation else 'Observed'} {event.changes[0].path}"
        )
    if event.source == "git":
        return f"Commit {event.source_id[:8]}  {event.summary}"
    return event.summary


def _graph(store: Store, root: Local) -> Graph | None:
    if root.kind != "directory":
        return None
    try:
        return repository.load(store, root)
    except RefError as exc:
        if exc.code != "missing_graph":
            raise
        return None


def _paths(
    graph: Graph | None, events: dict[str, TimelineEvent]
) -> dict[str, tuple[str, str, str, str]]:
    result: dict[str, tuple[str, str, str, str]] = {}
    if graph is None:
        return result
    for eid, event in reversed(events.items()):
        names = {c.path for c in event.changes}
        for edge in graph.edges:
            if not edge["operational"] or edge["status"] not in ("declared", "user_confirmed"):
                continue
            source = graph.nodes[edge["src_id"]]
            dest = graph.nodes[edge["dst_id"]]
            direct = dest["kind"] == "file" and dest["label"] in names
            declared = any(
                p["source"] == "compose" and p["locator"].partition(":")[0] in names
                for p in edge["evidence"]
            )
            if not (direct or declared):
                continue
            pair = (eid, source["label"], edge["relation"], dest["label"])
            if pair not in result.values():
                result[f"P{len(result) + 1}"] = pair
            if len(result) >= 8:
                return result
    return result


def _focus(question: str | None) -> str:
    if question is None:
        return "summary"
    if not question.strip() or not question.isprintable() or len(question) > 500:
        raise RefError("invalid_question", "Use a single question of up to 500 characters.")
    for intent, pattern in (
        ("failure", "why|fail|broken|error|crash|down"),
        ("impact", "impact|affect|depend"),
        ("tests", "test"),
        ("runtime", "port|process|restart|container"),
        ("files", "file|edit|commit"),
    ):
        if re.search(pattern, question, re.I):
            return intent
    return "summary"


def collect(store: Store, root: Local, report: Timeline, question: str | None) -> Evidence:
    focus = _focus(question)
    events = {f"E{i}": e for i, e in enumerate(report.events[-MAX_EVENTS:], 1)}
    paths = _paths(_graph(store, root), events)
    terms = set(re.findall(r"[a-z0-9_-]{3,}", (question or "").lower()))
    failures = []
    changes = []
    records = []
    for eid, event in events.items():
        names = [c.path for c in event.changes]
        names.extend(name for e, a, _, b in paths.values() if e == eid for name in (a, b))
        matched = any(
            terms.intersection(re.findall(r"[a-z0-9_-]+", name.lower())) for name in names
        )
        status = (
            event.status
            if event.status
            in ("failed", "timeout", "succeeded", "acknowledged", "skipped", "interrupted")
            else None
        )
        operation = event.activity or event.operation
        failure = status in ("failed", "timeout") or operation == "oom"
        if failure:
            failures.append(eid)
        elif (
            event.source in ("git", "file")
            or operation in ("listener_absent", "process_absent")
            or (operation in ("start", "restart", "stop") and status != "skipped")
        ):
            changes.append(eid)
        counts = (
            {
                sign: sum(
                    1 for line in (event.diff or "").splitlines()[2:] if line.startswith(sign)
                )
                for sign in ("+", "-")
            }
            if event.diff is not None
            else None
        )
        records.append(
            {
                "event_id": eid,
                "time": _time(event),
                "source": event.source,
                "observed": event.source_time is None,
                "operation": operation,
                "result": status,
                "exit": event.exit_code,
                "changes": len(event.changes),
                "diff_line_counts": counts,
                "partial_diff": event.diff_truncated,
                "matched": matched,
            }
        )
    pairs = [
        (a, b)
        for b in reversed(failures)
        for a in reversed(changes)
        if events[a].sort_key()[0] < events[b].sort_key()[0]
    ][:12]
    cov = report.coverage
    gaps = []
    if not events:
        gaps.append("no_history")
    if focus == "failure":
        gaps.append("no_cause" if failures else "no_failure")
    if not paths:
        gaps.append("no_graph")
    if not cov.runtime_available:
        gaps.append("no_runtime")
    if not cov.tracking:
        gaps.append("no_tracker")
    if (
        len(report.events) > MAX_EVENTS
        or cov.truncated
        or cov.shallow
        or any(s["gaps"] for s in cov.runtime + cov.tracking)
    ):
        gaps.append("incomplete")
    if question and not any(r["matched"] for r in records) and focus == "failure":
        gaps.append("no_match")
    payload = json.dumps(
        {
            "focus": focus,
            "events": records,
            "gaps": gaps,
            "paths": [
                {"path_id": pid, "event_id": eid, "relation": relation}
                for pid, (eid, _, relation, _) in paths.items()
            ],
            "candidates": [{"change_id": a, "failure_id": b} for a, b in pairs],
        },
        separators=(",", ":"),
    )
    if (
        len(payload.encode()) + len(json.dumps(ChangeSummary.model_json_schema())) + 1024
        > workflow.MAX_INPUT_BYTES
    ):
        raise RefError("ai_budget", "Timeline exceeded the request limit.", 6)
    return Evidence(events, paths, pairs, gaps, payload)


def validate(evidence: Evidence, summary: ChangeSummary) -> dict[str, object]:
    def reject() -> RefError:
        return RefError("ai_evidence", "The summary cited unsupported or duplicate evidence.", 6)

    events = evidence.events
    ids = set()
    facts = []
    for citation in summary.facts:
        eid = citation.event_id
        if eid not in events or eid in ids or citation.time != _time(events[eid]):
            raise reject()
        ids.add(eid)
        event = events[eid]
        facts.append(
            {
                "event_id": event.event_id,
                "time": citation.time,
                "source": event.source,
                "text": _describe(event),
            }
        )
    if (
        len(set(summary.missing)) != len(summary.missing)
        or not set(summary.missing).issubset(evidence.gaps)
        or len(set(summary.impacts)) != len(summary.impacts)
        or len(set(summary.hypotheses)) != len(summary.hypotheses)
    ):
        raise reject()
    impacts = []
    for pid in summary.impacts:
        if pid not in evidence.paths:
            raise reject()
        eid, a, relation, b = evidence.paths[pid]
        if eid not in ids:
            raise reject()
        verb = {"depends_on": "depends on", "reads_config": "reads", "calls": "calls"}[relation]
        impacts.append(
            {
                "event_ids": [events[eid].event_id],
                "path": [a, relation, b],
                "text": f"Check {a}. The current project graph shows it {verb} {b}.",
            }
        )
    hypotheses = []
    for pair in summary.hypotheses:
        x, y = pair.change_id, pair.failure_id
        if (x, y) not in evidence.candidates or not {x, y} <= ids:
            raise reject()
        hypotheses.append(
            {
                "event_ids": [events[x].event_id, events[y].event_id],
                "text": f"Review the earlier change ({_describe(events[x])}) "
                f"when investigating the later failure ({_describe(events[y])}).",
            }
        )
    gaps = list(dict.fromkeys([*summary.missing, *evidence.gaps]))
    if hypotheses and "no_cause" not in gaps:
        gaps.append("no_cause")
    return {
        "facts": facts,
        "possible_impacts": impacts,
        "hypotheses": hypotheses,
        "missing_information": [GAPS[g] for g in gaps],
    }


async def _ask(provider: Provider, evidence: Evidence) -> dict[str, object]:
    async with asyncio.timeout(workflow.CALL_SECONDS):
        data = await provider.ask(ChangeSummary, evidence.payload)
    return validate(evidence, ChangeSummary.model_validate(data, strict=True))


def analyze(
    store: Store,
    report: Timeline,
    *,
    provider: str,
    model: str | None,
    question: str | None,
    preview: bool,
    approve: cloud.Approve,
    prompt_key: Callable[[], str],
) -> dict[str, object]:
    label, model, key_name = cloud.select(provider, model)
    root = fs.local(Path(report.coverage.target))
    evidence = collect(store, root, report, question)
    result: dict[str, object] = {
        "provider": label,
        "model": model,
        "sent": False,
        "preview": preview,
        "reviewed": len(evidence.events),
    }
    if preview:
        result["payload"] = json.loads(evidence.payload)
        return result
    if not evidence.events:
        result["summary"] = validate(
            evidence, ChangeSummary(facts=[], hypotheses=[], impacts=[], missing=[])
        )
        return result
    connect = cloud.prepare(label, model, key_name, prompt_key)
    digest = hashlib.sha256(evidence.payload.encode()).hexdigest()[:12]
    notice = (
        f"Send {len(evidence.events)} timeline entries for {root.path} to {label} ({model})? "
        "One request with UTC times, event categories, outcomes, change and diff counts, "
        "relationship types, coverage gaps and question focus. No text, paths or raw question. "
        f"Review {digest}. Provider charges may apply."
    )
    if not cloud.check(approve, notice, "send"):
        raise RefError("ai_consent", "Timeline analysis needs approval. Use --ai --preview.", 5)
    fs.properties(root)
    if collect(store, root, report, question) != evidence:
        raise RefError("stale_evidence", "Timeline graph changed. Review the request again.", 5)
    result["summary"] = asyncio.run(workflow.guarded(lambda: _ask(connect(), evidence)))
    result["sent"] = True
    return result
