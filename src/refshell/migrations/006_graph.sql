CREATE TABLE graph_runs (
    run_id TEXT PRIMARY KEY NOT NULL,
    project_id TEXT NOT NULL REFERENCES resources(resource_id),
    observed_at TEXT NOT NULL,
    superseded_at TEXT,
    coverage_json TEXT NOT NULL
);
CREATE UNIQUE INDEX current_graph ON graph_runs(project_id) WHERE superseded_at IS NULL;
CREATE INDEX graph_history ON graph_runs(project_id, observed_at);
CREATE TABLE graph_nodes (
    run_id TEXT NOT NULL REFERENCES graph_runs(run_id),
    resource_id TEXT NOT NULL REFERENCES resources(resource_id),
    label TEXT NOT NULL,
    PRIMARY KEY (run_id, resource_id)
);
CREATE TABLE relationships (
    edge_id TEXT PRIMARY KEY NOT NULL,
    run_id TEXT NOT NULL REFERENCES graph_runs(run_id),
    src_id TEXT NOT NULL,
    dst_id TEXT NOT NULL,
    relation TEXT NOT NULL,
    status TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    FOREIGN KEY (run_id, src_id) REFERENCES graph_nodes(run_id, resource_id),
    FOREIGN KEY (run_id, dst_id) REFERENCES graph_nodes(run_id, resource_id),
    UNIQUE (run_id, src_id, dst_id, relation, status)
);
CREATE INDEX incoming_edges ON relationships(run_id, dst_id);
CREATE TABLE evidence (
    evidence_id TEXT PRIMARY KEY NOT NULL,
    edge_id TEXT NOT NULL REFERENCES relationships(edge_id),
    source_kind TEXT NOT NULL,
    safe_locator TEXT NOT NULL,
    observed_at TEXT NOT NULL
);
CREATE INDEX evidence_edges ON evidence(edge_id);
