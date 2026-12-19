CREATE TABLE tags (
    resource_id TEXT NOT NULL REFERENCES resources(resource_id),
    normalized_tag TEXT NOT NULL,
    display_tag TEXT NOT NULL,
    PRIMARY KEY (resource_id, normalized_tag),
    CHECK (normalized_tag = lower(display_tag))
);
CREATE INDEX tags_by_name ON tags(normalized_tag, resource_id);

CREATE TABLE annotations (
    resource_id TEXT NOT NULL REFERENCES resources(resource_id),
    key TEXT NOT NULL,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (resource_id, key)
);

CREATE TABLE enrichments (
    resource_id TEXT NOT NULL REFERENCES resources(resource_id),
    field TEXT NOT NULL,
    value_json TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    PRIMARY KEY (resource_id, field)
);
CREATE INDEX resources_by_kind ON resources(kind);
