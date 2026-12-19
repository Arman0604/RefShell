CREATE TABLE collections (
    resource_id TEXT PRIMARY KEY NOT NULL REFERENCES resources(resource_id)
);
CREATE TABLE collection_members (
    collection_id TEXT NOT NULL REFERENCES collections(resource_id),
    ordinal INTEGER NOT NULL CHECK(ordinal >= 0),
    member_id TEXT NOT NULL REFERENCES resources(resource_id),
    PRIMARY KEY (collection_id, ordinal),
    CHECK(collection_id <> member_id)
);
