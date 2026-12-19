CREATE TABLE executions (
    execution_id TEXT PRIMARY KEY NOT NULL REFERENCES resources(resource_id),
    operation TEXT NOT NULL,
    cwd TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    exit_code INTEGER NOT NULL,
    truncated INTEGER NOT NULL CHECK (truncated IN (0,1)),
    stdout TEXT NOT NULL,
    stderr TEXT NOT NULL
);
CREATE INDEX executions_by_time ON executions(started_at);
CREATE TABLE execution_rows (
    execution_id TEXT NOT NULL REFERENCES executions(execution_id),
    ordinal INTEGER NOT NULL,
    resource_id TEXT NOT NULL REFERENCES resources(resource_id),
    PRIMARY KEY (execution_id, ordinal)
);
