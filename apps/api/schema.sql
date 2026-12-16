CREATE TABLE IF NOT EXISTS anchor_sources (
    id uuid PRIMARY KEY,
    host text NOT NULL,
    port integer NOT NULL CHECK (port BETWEEN 1 AND 65535),
    database text NOT NULL,
    credential bytea NOT NULL
);

CREATE TABLE IF NOT EXISTS anchor_jobs (
    id uuid PRIMARY KEY,
    source_id uuid NOT NULL REFERENCES anchor_sources ON DELETE CASCADE,
    idempotency_key text UNIQUE,
    status text NOT NULL CHECK (status IN (
        'queued', 'ingesting', 'compiling', 'validating', 'ready', 'failed', 'cancelled'
    )),
    error text,
    digest text,
    CHECK ((status = 'failed') = (error IS NOT NULL)),
    CHECK ((status = 'ready') = (digest IS NOT NULL))
);

CREATE UNIQUE INDEX IF NOT EXISTS anchor_one_active
    ON anchor_jobs ((true)) WHERE status IN ('queued', 'ingesting', 'compiling', 'validating');
CREATE INDEX IF NOT EXISTS anchor_digest ON anchor_jobs (digest) WHERE digest IS NOT NULL;
CREATE INDEX IF NOT EXISTS anchor_source_jobs ON anchor_jobs (source_id);

-- Each build owns its bytes, even when another source produced identical output.
CREATE TABLE IF NOT EXISTS anchor_snapshots (
    job_id uuid PRIMARY KEY REFERENCES anchor_jobs ON DELETE CASCADE,
    native bytea NOT NULL
);

CREATE TABLE IF NOT EXISTS anchor_workspace (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    published uuid REFERENCES anchor_snapshots ON DELETE SET NULL
);
INSERT INTO anchor_workspace DEFAULT VALUES ON CONFLICT DO NOTHING;

-- Survives source deletion so the worker can retire only its own private databases.
CREATE TABLE IF NOT EXISTS anchor_engine_databases (
    job_id uuid PRIMARY KEY
);
