-- Direct run/restart results have no argv, environment, output or alias allocation.
CREATE TABLE runtime_commands (
    id TEXT PRIMARY KEY,
    cwd TEXT NOT NULL,
    started REAL NOT NULL,
    ended REAL NOT NULL,
    activity TEXT NOT NULL CHECK(activity IN ('start','restart','test')),
    status TEXT NOT NULL,
    exit_code INTEGER
);
CREATE INDEX runtime_window ON runtime_commands(started);

ALTER TABLE tracking_sessions ADD COLUMN runtime INTEGER NOT NULL DEFAULT 0;
ALTER TABLE tracking_sessions ADD COLUMN runtime_gaps INTEGER NOT NULL DEFAULT 0;
CREATE TABLE runtime_samples (
    id TEXT PRIMARY KEY,
    session TEXT NOT NULL REFERENCES tracking_sessions(id) ON DELETE CASCADE,
    observed REAL NOT NULL,
    action TEXT NOT NULL,
    process TEXT NOT NULL,
    port INTEGER
);
CREATE INDEX sample_window ON runtime_samples(session,observed);
