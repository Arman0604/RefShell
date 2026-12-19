-- Snapshot payload and references commit together. No project files are written.
CREATE TABLE tracking_sessions (
    id TEXT PRIMARY KEY,
    scope TEXT NOT NULL,
    root TEXT NOT NULL,
    started REAL NOT NULL,
    ready REAL,
    heartbeat REAL NOT NULL,
    expires REAL NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('starting','active','stopped','interrupted')),
    content INTEGER NOT NULL,
    files INTEGER NOT NULL DEFAULT 0,
    skipped TEXT NOT NULL DEFAULT '{}',
    gaps INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX tracking_lease ON tracking_sessions(scope)
    WHERE state IN ('starting','active');
CREATE INDEX tracking_root ON tracking_sessions(root,heartbeat);
CREATE TABLE tracking_blobs (
    digest TEXT PRIMARY KEY,
    data BLOB NOT NULL
);
CREATE TABLE tracking_events (
    id TEXT PRIMARY KEY,
    session TEXT NOT NULL REFERENCES tracking_sessions(id) ON DELETE CASCADE,
    observed REAL NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('baseline','created','modified','renamed','deleted')),
    path TEXT NOT NULL,
    previous TEXT,
    before_hash TEXT REFERENCES tracking_blobs(digest),
    after_hash TEXT REFERENCES tracking_blobs(digest),
    size INTEGER NOT NULL,
    reason TEXT
);
CREATE INDEX tracking_window ON tracking_events(session,observed);
CREATE INDEX tracking_before ON tracking_events(before_hash);
CREATE INDEX tracking_after ON tracking_events(after_hash);
