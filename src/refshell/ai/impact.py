"""Read-only impact analysis of a small command grammar. Never launch the input."""

import re
from pathlib import Path

from refshell.core.models import RefError
from refshell.core.storage import Store
from refshell.graph import discovery, queries, repository
from refshell.graph.evidence import Edge, Graph

_COMMAND = re.compile(r"docker (compose )?(stop|restart) ([A-Za-z0-9][A-Za-z0-9_.-]{0,127})")
_UNKNOWN = (
    "Unknown impact. Check ref graph show for this project and use --refresh "
    "to inspect current declarations and runtime coverage."
)


def _matches(graph: Graph, name: str, kind: str) -> list[str]:
    return [rid for rid, n in graph.nodes.items() if n["kind"] == kind and n["label"] == name]


def _mapping(graph: Graph, target: str) -> list[Edge]:
    links = [
        e
        for e in graph.edges
        if e["relation"] == "contains"
        and e["status"] == "inferred"
        and any(
            p["source"] == "docker" and p["locator"] == "compose.service" for p in e["evidence"]
        )
    ]
    matches = [e for e in links if e["dst_id"] == target]
    if len(matches) != 1 or sum(e["src_id"] == matches[0]["src_id"] for e in links) != 1:
        return []
    return matches


def impact(store: Store, path: Path, command: str, *, refresh: bool) -> dict[str, object]:
    parsed = _COMMAND.fullmatch(command)
    if not parsed:
        raise RefError(
            "unsupported_impact", "Use docker [compose] stop|restart NAME with one exact target."
        )
    compose, operation, name = parsed.groups()
    kind = "compose_service" if compose else "container"
    report: dict[str, object] = {
        "operation": operation,
        "target": name,
        "kind": kind,
        "executed": False,
        "assessment": _UNKNOWN,
        "items": [],
        "count": 0,
        "mapping": [],
        "coverage_warnings": [],
    }
    try:
        graph = (
            discovery.discover(store, path)
            if refresh
            else repository.load(store, discovery.project(path))
        )
    except RefError as exc:
        if exc.code != "missing_graph":
            raise
        report["coverage_warnings"] = ["missing_graph"]
        return report
    report.update(
        run_id=graph.run_id,
        observed_at=graph.observed_at,
        coverage_warnings=graph.warnings,
        stale_edges=sum(e["status"] == "stale" for e in graph.edges),
    )
    targets = _matches(graph, name, kind)
    if len(targets) != 1:
        return report
    target = targets[0]
    start = target
    if not compose:
        if not any(
            e["src_id"] == graph.project_id
            and e["dst_id"] == target
            and e["relation"] == "contains"
            and e["status"] == "observed"
            and any(
                p["source"] == "docker" and p["locator"] == "compose.working_dir"
                for p in e["evidence"]
            )
            for e in graph.edges
        ):
            return report
        # Prefer the actual container. Only bridge to a single service with explicit
        # label evidence. The bridge remains conditional in the report.
        mapping = _mapping(graph, target)
        if mapping:
            start = mapping[0]["src_id"]
            report["mapping"] = mapping
    results = queries.paths(graph, start, reverse=True, depth=512)
    if start != target:
        direct = queries.paths(graph, target, reverse=True, depth=512)
        rows = results["items"]
        others = direct["items"]
        assert isinstance(rows, list) and isinstance(others, list)
        rows.extend(others)
        results["count"] = len(rows)
    report.update(results)
    if results["count"]:
        duration = "until it returns" if operation == "stop" else "during restart"
        report["assessment"] = (
            f"Dependents may lose access {duration}. "
            "Paths reflect declarations or user confirmation. Availability and failure "
            "are unknown. Check service health and retry behavior."
        )
    if report["mapping"]:
        report["assessment"] = "Service mapping is inferred from the Compose label. " + str(
            report["assessment"]
        )
    return report
