CREATE TABLE plans (
    plan_id TEXT PRIMARY KEY NOT NULL,
    body TEXT NOT NULL,
    created REAL NOT NULL,
    expires REAL NOT NULL,
    status TEXT NOT NULL CHECK(status IN
        ('pending','blocked','running','succeeded','failed','expired','invalidated','interrupted')),
    approved REAL,
    result_id TEXT REFERENCES resources(resource_id)
);
