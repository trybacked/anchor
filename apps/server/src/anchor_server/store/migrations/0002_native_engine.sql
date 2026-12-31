-- The native engine: documents as build inputs, richer job reports, worker leases
-- and per-build search vectors. Every statement is safe to run more than once.

-- A build can be made from documents alone.
ALTER TABLE anchor_jobs ALTER COLUMN source_id DROP NOT NULL;
-- What the caller asked for (mode, documents, instructions).
ALTER TABLE anchor_jobs ADD COLUMN IF NOT EXISTS request jsonb NOT NULL DEFAULT '{}'::jsonb;
-- What the worker observed (mode used, progress, model usage, warnings).
ALTER TABLE anchor_jobs ADD COLUMN IF NOT EXISTS report jsonb NOT NULL DEFAULT '{}'::jsonb;
-- Leases let several workers share the queue and detect a worker that died.
ALTER TABLE anchor_jobs ADD COLUMN IF NOT EXISTS worker text;
ALTER TABLE anchor_jobs ADD COLUMN IF NOT EXISTS lease_expires_at timestamptz;
ALTER TABLE anchor_jobs ADD COLUMN IF NOT EXISTS started_at timestamptz;
ALTER TABLE anchor_jobs ADD COLUMN IF NOT EXISTS finished_at timestamptz;
CREATE INDEX IF NOT EXISTS anchor_leases ON anchor_jobs (lease_expires_at)
    WHERE status IN ('ingesting', 'compiling', 'validating');

-- Uploaded documents. Content is encrypted with the tenant's data key.
CREATE TABLE IF NOT EXISTS anchor_documents (
    id uuid PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES anchor_tenants ON DELETE CASCADE,
    name text NOT NULL,
    media_type text NOT NULL,
    bytes bigint NOT NULL CHECK (bytes > 0),
    sha256 text NOT NULL,
    pages integer,
    content bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, sha256)
);

-- Search vectors of one published build. Absent when no embedding model is configured.
CREATE TABLE IF NOT EXISTS anchor_indexes (
    job_id uuid PRIMARY KEY REFERENCES anchor_jobs ON DELETE CASCADE,
    tenant_id uuid NOT NULL REFERENCES anchor_tenants ON DELETE CASCADE,
    vectors bytea NOT NULL
);

DO $$
DECLARE
    tenant_table text;
BEGIN
    FOREACH tenant_table IN ARRAY ARRAY['anchor_documents', 'anchor_indexes']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', tenant_table);
        EXECUTE format('DROP POLICY IF EXISTS anchor_tenant ON %I', tenant_table);
        EXECUTE format(
            'CREATE POLICY anchor_tenant ON %I USING '
            '(tenant_id = nullif(current_setting(''app.tenant_id'', true), '''')::uuid)', tenant_table);
    END LOOP;
END $$;

-- anchor_engine_databases is no longer written. It still lists the per-build
-- databases created by releases that embedded an external engine, so an operator
-- can find and drop them. See MIGRATION.md.
