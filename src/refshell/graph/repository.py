"""Atomic snapshots. Keep prior evidence without letting it enter current traversal."""

import json
from datetime import timedelta
from uuid import uuid4

from refshell.adapters import filesystem as fs
from refshell.core.models import AWSNetwork, AWSResource, Local, Pod, RefError
from refshell.core.storage import Store, _register, identity_key
from refshell.graph import evidence
from refshell.graph.evidence import OPERATIONAL, SUPPORTED, Edge, Graph, Node, Snapshot


def save(store: Store, snapshot: Snapshot) -> str:
    fs.properties(snapshot.root)
    when = snapshot.started.isoformat()
    run = str(uuid4())
    with store.connect(write=True) as db:
        ids = {key: _register(db, item, when) for key, (item, _) in snapshot.nodes.items()}
        project = ids[identity_key(snapshot.root)]
        previous = db.execute(
            "SELECT observed_at FROM graph_runs WHERE project_id=? AND superseded_at IS NULL",
            (project,),
        ).fetchone()
        if previous and previous[0] > when:
            raise RefError("graph_changed", "A newer scan finished first. Retry discovery.", 6)
        db.execute(
            "UPDATE graph_runs SET superseded_at=? WHERE project_id=? AND superseded_at IS NULL",
            (when, project),
        )
        db.execute(
            "INSERT INTO graph_runs VALUES (?,?,?,NULL,?)",
            (run, project, when, json.dumps(sorted(snapshot.warnings))),
        )
        db.executemany(
            "INSERT INTO graph_nodes VALUES (?,?,?)",
            ((run, ids[key], label) for key, (_, label) in snapshot.nodes.items()),
        )
        for (src, dst, relation, state), sources in snapshot.facts.items():
            edge = str(uuid4())
            live = state == "observed" or any(
                isinstance(snapshot.nodes[key][0], Pod | AWSResource | AWSNetwork)
                for key in (src, dst)
            )
            ttl = timedelta(minutes=5) if live else timedelta(hours=24)
            db.execute(
                "INSERT INTO relationships VALUES (?,?,?,?,?,?,?,?)",
                (
                    edge,
                    run,
                    ids[src],
                    ids[dst],
                    relation,
                    state,
                    when,
                    (snapshot.started + ttl).isoformat(),
                ),
            )
            db.executemany(
                "INSERT INTO evidence VALUES (?,?,?,?,?)",
                (
                    (str(uuid4()), edge, source, locator, when)
                    for source, locator in sorted(sources)
                ),
            )
    return run


def load(store: Store, root: Local, *, history: bool = False, run_id: str | None = None) -> Graph:
    current = evidence.now().isoformat()
    with store.connect() as db:
        runs = db.execute(
            "SELECT g.run_id,g.project_id,g.observed_at,g.coverage_json,g.superseded_at "
            "FROM graph_runs g JOIN resources p ON p.resource_id=g.project_id "
            "WHERE p.kind='directory' AND p.identity_key=? AND (? IS NULL OR g.run_id=?) "
            "ORDER BY g.rowid DESC LIMIT ?",
            (identity_key(root), run_id, run_id, 5 if history else 1),
        ).fetchall()
        if not runs:
            raise RefError("missing_graph", "Run ref graph discover for this project first.", 3)
        nodes: dict[str, Node] = {}
        edges: dict[str, Edge] = {}
        for run, _, _, _, superseded in runs:
            for rid, kind, label, alias in db.execute(
                "SELECT n.resource_id,r.kind,n.label,a.display_name FROM graph_nodes n "
                "JOIN resources r USING(resource_id) LEFT JOIN aliases a USING(resource_id) "
                "WHERE n.run_id=? ORDER BY n.rowid,a.alias_key",
                (run,),
            ):
                node = nodes.setdefault(
                    rid, Node(resource_id=rid, kind=kind, label=label, aliases=[])
                )
                if alias and "@" + alias not in node["aliases"]:
                    node["aliases"].append("@" + alias)
            for eid, src, dst, relation, state, when, expiry, proof, source, locator in db.execute(
                "SELECT r.edge_id,src_id,dst_id,relation,status,r.observed_at,expires_at,"
                "e.evidence_id,source_kind,safe_locator FROM relationships r "
                "JOIN evidence e USING(edge_id) WHERE r.run_id=? ORDER BY r.rowid,e.rowid",
                (run,),
            ):
                status = "stale" if superseded or expiry <= current else state
                entry = edges.setdefault(
                    eid,
                    Edge(
                        edge_id=eid,
                        src_id=src,
                        dst_id=dst,
                        relation=relation,
                        status=status,
                        original_status=state,
                        observed_at=when,
                        expires_at=expiry,
                        evidence=[],
                        operational=relation in OPERATIONAL and status in SUPPORTED,
                    ),
                )
                entry["evidence"].append(
                    {
                        "evidence_id": proof,
                        "source": source,
                        "locator": locator,
                        "observed_at": when,
                    }
                )
    latest = runs[0]
    return Graph(
        latest[0], latest[1], latest[2], nodes, list(edges.values()), json.loads(latest[3])
    )
