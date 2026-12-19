CREATE TABLE resources (
    resource_id TEXT PRIMARY KEY NOT NULL,
    kind TEXT NOT NULL,
    identity_key TEXT NOT NULL,
    locator TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (kind, identity_key)
);
CREATE TABLE aliases (
    alias_key TEXT PRIMARY KEY NOT NULL,
    display_name TEXT NOT NULL,
    resource_id TEXT NOT NULL REFERENCES resources(resource_id),
    created_at TEXT NOT NULL,
    CHECK (alias_key = lower(display_name))
);
CREATE INDEX aliases_by_resource ON aliases(resource_id);
CREATE UNIQUE INDEX one_number_per_resource ON aliases(resource_id)
    WHERE alias_key GLOB '[0-9]*';
CREATE TABLE counters (
    name TEXT PRIMARY KEY NOT NULL,
    next_value INTEGER NOT NULL CHECK(next_value > 0)
);
INSERT INTO counters VALUES ('alias', 1);
