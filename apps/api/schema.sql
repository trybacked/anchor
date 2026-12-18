-- One shared metadata database serves many tenants. Every row below carries a tenant_id.
-- A deployment without tenants uses only the default tenant (all zeros).

CREATE TABLE IF NOT EXISTS anchor_tenants (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    -- SHA-256 of the tenant API key. The default tenant authenticates with the process key.
    key_digest text UNIQUE,
    -- Per-tenant Fernet key wrapped by the server key. NULL means the server key itself.
    data_key bytea,
    -- Exact host:port endpoints this tenant may register. NULL defers to ANCHOR_ALLOWED_SOURCES.
    allowed_sources text[],
    -- Encrypted JSON of this tenant's model environment. NULL defers to the process environment.
    models bytea,
    -- How many sources the tenant may keep connected. The Cloud plan sets it.
    max_sources integer NOT NULL DEFAULT 1 CHECK (max_sources BETWEEN 1 AND 100),
    created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE anchor_tenants ADD COLUMN IF NOT EXISTS models bytea;
ALTER TABLE anchor_tenants ADD COLUMN IF NOT EXISTS max_sources integer NOT NULL DEFAULT 1
    CHECK (max_sources BETWEEN 1 AND 100);
INSERT INTO anchor_tenants (id, name)
    VALUES ('00000000-0000-0000-0000-000000000000', 'default') ON CONFLICT DO NOTHING;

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
    idempotency_key text,
    status text NOT NULL CHECK (status IN (
        'queued', 'ingesting', 'compiling', 'validating', 'ready', 'failed', 'cancelled'
    )),
    error text,
    digest text,
    CHECK ((status = 'failed') = (error IS NOT NULL)),
    CHECK ((status = 'ready') = (digest IS NOT NULL))
);

-- Each build owns its bytes, even when another source produced identical output.
CREATE TABLE IF NOT EXISTS anchor_snapshots (
    job_id uuid PRIMARY KEY REFERENCES anchor_jobs ON DELETE CASCADE,
    native bytea NOT NULL
);

-- Deployments created before tenants kept one singleton row. It becomes the default tenant's row.
DO $$
BEGIN
    IF EXISTS (SELECT FROM information_schema.columns
               WHERE table_schema = current_schema()
                 AND table_name = 'anchor_workspace' AND column_name = 'singleton') THEN
        ALTER TABLE anchor_workspace DROP COLUMN singleton;
        ALTER TABLE anchor_workspace ADD COLUMN tenant_id uuid NOT NULL
            DEFAULT '00000000-0000-0000-0000-000000000000' PRIMARY KEY;
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS anchor_workspace (tenant_id uuid PRIMARY KEY);

-- The build each source currently serves. A source without a row has nothing published.
CREATE TABLE IF NOT EXISTS anchor_published (
    tenant_id uuid NOT NULL,
    source_id uuid NOT NULL REFERENCES anchor_sources ON DELETE CASCADE,
    job_id uuid NOT NULL REFERENCES anchor_snapshots ON DELETE CASCADE,
    PRIMARY KEY (tenant_id, source_id)
);

-- Existing rows belong to the default tenant. The default is dropped so an insert
-- that forgets its tenant fails instead of landing in someone else's workspace.
DO $$
DECLARE
    tenant_table text;
BEGIN
    FOREACH tenant_table IN ARRAY ARRAY['anchor_sources', 'anchor_jobs', 'anchor_snapshots', 'anchor_workspace', 'anchor_published']
    LOOP
        EXECUTE format(
            'ALTER TABLE %I ADD COLUMN IF NOT EXISTS tenant_id uuid NOT NULL '
            'DEFAULT ''00000000-0000-0000-0000-000000000000''', tenant_table);
        EXECUTE format('ALTER TABLE %I ALTER COLUMN tenant_id DROP DEFAULT', tenant_table);
        IF NOT EXISTS (SELECT FROM pg_constraint
                       WHERE conrelid = tenant_table::regclass AND conname = tenant_table || '_tenant') THEN
            EXECUTE format(
                'ALTER TABLE %I ADD CONSTRAINT %I FOREIGN KEY (tenant_id) '
                'REFERENCES anchor_tenants ON DELETE CASCADE', tenant_table, tenant_table || '_tenant');
        END IF;
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', tenant_table);
        EXECUTE format('DROP POLICY IF EXISTS anchor_tenant ON %I', tenant_table);
        EXECUTE format(
            'CREATE POLICY anchor_tenant ON %I USING '
            '(tenant_id = nullif(current_setting(''app.tenant_id'', true), '''')::uuid)', tenant_table);
    END LOOP;
END $$;

INSERT INTO anchor_workspace (tenant_id)
    VALUES ('00000000-0000-0000-0000-000000000000') ON CONFLICT DO NOTHING;

-- Workspaces kept one published build; it now belongs to its source.
DO $$
BEGIN
    IF EXISTS (SELECT FROM information_schema.columns
               WHERE table_schema = current_schema()
                 AND table_name = 'anchor_workspace' AND column_name = 'published') THEN
        INSERT INTO anchor_published (tenant_id, source_id, job_id)
            SELECT w.tenant_id, j.source_id, j.id FROM anchor_workspace w
            JOIN anchor_jobs j ON j.id = w.published ON CONFLICT DO NOTHING;
        ALTER TABLE anchor_workspace DROP COLUMN published;
    END IF;
END $$;

-- Idempotency keys and the single active build are scoped to one tenant.
ALTER TABLE anchor_jobs DROP CONSTRAINT IF EXISTS anchor_jobs_idempotency_key_key;
DROP INDEX IF EXISTS anchor_one_active;
CREATE UNIQUE INDEX IF NOT EXISTS anchor_job_key ON anchor_jobs (tenant_id, idempotency_key);
CREATE UNIQUE INDEX IF NOT EXISTS anchor_tenant_active
    ON anchor_jobs (tenant_id) WHERE status IN ('queued', 'ingesting', 'compiling', 'validating');
ALTER TABLE anchor_jobs ADD COLUMN IF NOT EXISTS created_at timestamptz NOT NULL DEFAULT now();
CREATE INDEX IF NOT EXISTS anchor_queue ON anchor_jobs (created_at) WHERE status = 'queued';
CREATE INDEX IF NOT EXISTS anchor_digest ON anchor_jobs (digest) WHERE digest IS NOT NULL;
CREATE INDEX IF NOT EXISTS anchor_source_jobs ON anchor_jobs (source_id);

-- Survives source deletion so the worker can retire only its own private databases.
CREATE TABLE IF NOT EXISTS anchor_engine_databases (
    job_id uuid PRIMARY KEY
);
