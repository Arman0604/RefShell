"""One-run project consent, evidence revalidation and atomic graph augmentation."""

import asyncio
import json
import time
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

from refshell.ai import cloud, workflow
from refshell.ai.contracts import Proposal
from refshell.ai.inventory import Inventory, inventory
from refshell.core.models import RefError
from refshell.core.storage import Store
from refshell.graph import discovery, evidence, repository
from refshell.graph.evidence import Graph

type Approve = Callable[[str, str], bool]
CATEGORIES = (
    "Opaque resource and evidence IDs, code operation types, line numbers "
    "and optional socket and port binding relationships."
)
UNKNOWN = "Unknown. Check ref graph show and review the project scope or use --refresh."


def _save(store: Store, graph: Graph, inv: Inventory, decisions: list[tuple[Proposal, str]]) -> int:
    signals = {str(s.evidence_id): s for s in [*inv.source, *inv.runtime]}
    count = 0
    with store.connect(write=True) as db:
        when = evidence.now().isoformat()
        if not db.execute(
            "SELECT 1 FROM graph_runs WHERE run_id=? AND superseded_at IS NULL", (graph.run_id,)
        ).fetchone():
            raise RefError("graph_changed", "Snapshot changed. Review and retry.", 6)
        size = db.execute(
            "SELECT count(*) FROM relationships WHERE run_id=?", (graph.run_id,)
        ).fetchone()[0]
        for edge, status in decisions:
            expiry = min(inv.expires[key] for key in edge.evidence_ids)
            if expiry <= when:
                raise RefError("stale_graph", "Evidence expired. Use --refresh.", 3)
            key = (graph.run_id, edge.src_id, edge.dst_id, edge.relation)
            if db.execute(
                "SELECT 1 FROM relationships WHERE run_id=? AND src_id=? AND dst_id=? "
                "AND relation=? AND status IN ('declared','user_confirmed',?)",
                (*key, status),
            ).fetchone():
                continue
            if size + count >= 1500:
                raise RefError("graph_limit", "Graph relationship limit reached.", 6)
            eid = str(uuid4())
            db.execute(
                "INSERT INTO relationships VALUES (?,?,?,?,?,?,?,?)",
                (eid, *key, status, when, expiry),
            )
            for proof in edge.evidence_ids:
                signal = signals[proof]
                location = f"{signal.kind} line {signal.line}" if signal.line else signal.kind
                db.execute(
                    "INSERT INTO evidence VALUES (?,?,?,?,?)",
                    (str(uuid4()), eid, "ai", f"{location} [{proof}]", when),
                )
            count += 1
    return count


def discover(
    store: Store,
    path: Path,
    *,
    provider: str,
    prompt_key: Callable[[], str],
    model: str | None,
    preview: bool,
    refresh: bool,
    runtime: bool,
    confirm: bool,
    approve: Approve,
) -> dict[str, object]:
    label, model, key_name = cloud.select(provider, model)
    root = discovery.project(path)
    try:
        graph = (
            discovery.discover(store, path, runtime=runtime)
            if refresh
            else repository.load(store, root)
        )
    except RefError as exc:
        if exc.code != "missing_graph":
            raise
        graph = discovery.discover(store, path, runtime=runtime)
    inv = inventory(store, root, graph, runtime)
    signals = [*inv.source, *inv.runtime]
    report: dict[str, object] = {
        "run_id": graph.run_id,
        "provider": label,
        "model": model,
        "categories": CATEGORIES,
        "coverage_warnings": sorted(set(graph.warnings) | inv.warnings),
        "signals": [s.model_dump(mode="json") for s in signals],
        "preview": preview,
        "sent": False,
    }
    if not signals:
        report["assessment"] = UNKNOWN
    if preview or not signals:
        report["local_summary"] = [
            f"{graph.nodes[str(s.src_id)]['label']} -> {graph.nodes[str(s.dst_id)]['label']}"
            f" [{s.kind}" + (f", line {s.line}" if s.line else "") + "]"
            for s in signals
        ]
        return report
    connect = cloud.prepare(label, model, key_name, prompt_key)
    notice = (
        f"Send this project's signals to {label} ({model}) for this run? "
        f"Project {root.path}. Up to two requests. Your plan may incur charges. "
        f"{CATEGORIES} "
        "Filtering cannot guarantee privacy. Supported proposals are saved locally. "
        + json.dumps(report, sort_keys=True)
    )
    if not cloud.check(approve, notice, "send"):
        raise RefError(
            "ai_consent", "Cloud analysis requires interactive approval. Use --preview.", 5
        )

    def revalidate() -> None:
        latest = repository.load(store, root)
        if latest.run_id != graph.run_id or inventory(store, root, latest, runtime) != inv:
            raise RefError("graph_changed", "Evidence changed. Review and retry with --refresh.", 6)

    revalidate()
    state = asyncio.run(workflow.analyze(connect(), inv))
    decisions = []
    review_started = time.monotonic()
    for edge in state["verified"]:
        status = "inferred"
        if confirm:
            prompt = (
                f"Mark this inference as user-confirmed for {root.path}? "
                f"{graph.nodes[edge.src_id]['label']} {edge.relation} "
                f"{graph.nodes[edge.dst_id]['label']}. It will affect dependency queries. "
                f"Snapshot {graph.run_id}. " + edge.model_dump_json()
            )
            if cloud.check(approve, prompt, "confirm"):
                status = "user_confirmed"
        decisions.append((edge, status))
    revalidate()
    if confirm and time.monotonic() - review_started > 120:
        raise RefError("approval_expired", "Review expired. Run the command again.", 5)
    saved = _save(store, graph, inv, decisions)
    result = repository.load(store, root, run_id=graph.run_id).view()
    result.update(
        provider=label,
        model=model,
        sent=True,
        accepted=len(decisions),
        saved=saved,
        rejected=len(state["proposals"]) - len(decisions),
        coverage_warnings=report["coverage_warnings"],
        assessment="Evidence supports a possible link. Verify actual usage."
        if decisions
        else UNKNOWN,
    )
    return result
