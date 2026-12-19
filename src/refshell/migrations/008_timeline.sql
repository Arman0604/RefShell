-- Store source identity and timestamps only. Read Git reachability afresh on every query.
CREATE TABLE timeline_events (
    event_id TEXT PRIMARY KEY NOT NULL,
    source TEXT NOT NULL,
    scope TEXT NOT NULL,
    source_id TEXT NOT NULL,
    source_time TEXT,
    observed_at TEXT NOT NULL,
    UNIQUE (source, scope, source_id)
);
CREATE INDEX timeline_window ON timeline_events(scope, COALESCE(source_time, observed_at), event_id);

-- Reuse the indexed execution journal, including pre-migration captures. No output streams.
CREATE VIEW timeline_executions AS
    SELECT e.execution_id, e.cwd, e.started_at, r.created_at, r.locator
    FROM executions e JOIN resources r ON r.resource_id = e.execution_id;
