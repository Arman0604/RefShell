"""Traverse only current, supported operational relationships within one project."""

from pathlib import Path

from refshell.core.models import Reference, RefError
from refshell.core.storage import Store
from refshell.graph import repository
from refshell.graph.discovery import project
from refshell.graph.evidence import Edge, Graph


def _target(store: Store, graph: Graph, token: str) -> str:
    if token.startswith("service:"):
        name = token.removeprefix("service:")
        matches = [
            rid
            for rid, node in graph.nodes.items()
            if node["kind"] == "compose_service" and node["label"] == name
        ]
        if len(matches) == 1:
            return matches[0]
    else:
        ref = Reference.parse(token)
        if ref.field:
            raise RefError("expected_resource", "Select a resource without a property.")
        rid = str(store.lookup(ref).resource.resource_id)
        if rid in graph.nodes:
            return rid
    raise RefError("missing_node", "Resource is not in this project's latest graph.", 3)


def traverse(
    store: Store, path: Path, token: str, *, reverse: bool, depth: int
) -> dict[str, object]:
    graph = repository.load(store, project(path))
    start = _target(store, graph, token)
    return paths(graph, start, reverse=reverse, depth=depth)


def paths(graph: Graph, start: str, *, reverse: bool, depth: int) -> dict[str, object]:
    import networkx as nx

    network: nx.DiGraph[str] = nx.DiGraph()
    network.add_nodes_from(graph.nodes)
    facts: dict[tuple[str, str], list[Edge]] = {}
    for edge in graph.edges:
        if not edge["operational"]:
            continue
        a, b = edge["src_id"], edge["dst_id"]
        if reverse:
            a, b = b, a
        network.add_edge(a, b)
        facts.setdefault((a, b), []).append(edge)
    routes = nx.single_source_shortest_path(network, start, cutoff=depth)
    rows = []
    for dest, route in routes.items():
        if dest == start:
            continue
        steps = [facts[a, b][0] for a, b in zip(route, route[1:], strict=False)]
        rows.append(
            {
                **graph.nodes[dest],
                "distance": len(steps),
                "direct": len(steps) == 1,
                "path": route,
                "path_labels": [graph.nodes[n]["label"] for n in route],
                "certainty": "declared"
                if any(e["status"] == "declared" for e in steps)
                else "user_confirmed",
                "steps": steps,
            }
        )
    return {
        "project_id": graph.project_id,
        "run_id": graph.run_id,
        "direction": "dependents" if reverse else "dependencies",
        "source": graph.nodes[start],
        "count": len(rows),
        "items": rows,
        "coverage_warnings": graph.warnings,
        "stale_edges": sum(e["status"] == "stale" for e in graph.edges),
    }
