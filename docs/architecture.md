# One workspace, one model

The TypeScript and Python SDKs, CLI and MCP all speak [REST v1](api-reference.md).
The planned Cloud gateway routes requests to isolated instances of this same
engine. Self-hosted clients connect directly. Neither mode needs a separate
NVIDIA HTTP service.

## Runtime

Docker Compose runs the API, a private PostgreSQL/pgvector cluster for metadata
and build databases, and an optional demo database. The API embeds
[NVIDIA Auto Ontology](../engine/nvidia/README.md) in private Python processes.
The operator configures [chat, embedding and reranking providers](engine-install.md#configure-inference-at-runtime)
on the server. Inference is disabled by default. See [execution limits](configuration.md#engine-settings)
for concurrency and deadlines.

Anchor is a single FastAPI application with a PostgreSQL-backed worker. One
workspace key authorizes all operations, including source deletion and exports.
Only use it within a single trust boundary. The system is not multi-tenant.
API clients never receive engine credentials. No browser session or NVIDIA
web account is created. No internal NVIDIA HTTP service is exposed or called.

## Why embed the engine?

At [48dd493](https://github.com/NVIDIA/auto-ontology/tree/48dd4938aacaa8d8a80b87399cb5247abed94058),
the official Compose topology includes a Next.js auth gateway, FastAPI,
ingestion scheduler and two migration systems. Its compilation toggle triggers
global work best-effort; a calculated flag can reflect an older term. Polling
those endpoints cannot prove that a particular build completed.

Instead the image installs the frozen Python environment and invokes the
[private adapter](../engine/nvidia/README.md) in a new interpreter for each
operation. The child receives one validated connector and one engine database.
The source URL never travels in argv. Private stdout carries only a typed
operation result and coarse progress; upstream logs and errors are suppressed.
The child uses the same trusted container and metadata cluster as Anchor,
not a sandbox. Do not allow untrusted plugins or share it across customers.

There are no patches to upstream sources or identity checks. Anchor runs
library functions, not the upstream HTTP application. The migration script
supplies a small compatibility subset of upstream settings tables. This is
a version-pinned integration, not a stable upstream SDK. Review the adapters,
locking, migrations, model settings, vendor dependencies and notices before
changing the pin. Run the [acceptance tests](acceptance.md) on each change.

## Build contract

1. Registration checks the operator allowlist and real reader grants. The
   encrypted credential is held in PostgreSQL; its Fernet key lives in the
   secret volume. `connected` means validated at registration, not continuous
   availability. The worker checks credentials, address and permissions again.
2. One active build is allowed. A caller-provided `Idempotency-Key` repeats
   the same job, including failures. Use a new key to request a new attempt.
   A worker session holds an advisory lock. Restart fails interrupted work
   and preserves queued jobs. No failed model request is automatically retried.
3. `ingesting` creates a new engine database, runs Alembic and starts native
   ingestion. A fresh catalog prevents incremental compilation from reusing
   terms, at the cost of rebuilding every table and its embeddings.
4. `compiling` runs NVIDIA's semantic pipeline including its relationship
   resolution and configured SQL attribute stages. `validating` checks the
   scoped export, table coverage, references, fallback state and vector IDs.
   A source for which the engine deliberately skips a table may therefore
   fail validation. Generated does not mean certified.
5. A transaction stores the original native YAML, SHA-256 and active pointer
   and marks the job `ready`. Cancellation prevents publication; a child may
   take time to stop and provider work already dispatched cannot be recalled.
   Failed or cancelled rebuilds leave the previous published model active.
6. `ask` and `search` select the published engine database for vector and SQL
   work. Read APIs project the same native export without an independent
   ontology schema. Metrics are grouped by native source. The answer includes
   build and source IDs. `terms` is empty when upstream supplies no explicit
   term citations; use search for related terms. Streaming exposes stage
   events and the final result, not a reasoning trace or token stream.

The worker retires tracked, inactive engine databases periodically. Allow
storage for overlapping builds and snapshot history. The worker registers
the database before creating it so recovery can retire partial builds.
Inspect backups and ownership before manual maintenance. Removing a source
deletes its registration, jobs and retained exports. It never changes the
reporting database. Existing queries can finish. Save needed exports first.
Comparisons require compatible IDs; fresh engine IDs can cause apparent
additions/removals or incompatible scopes. A snapshot is not live enforcement.

## Integration boundary

Self-hosting is independent of Backed. The [private gateway contract](cloud-integration.md)
defines external authentication, isolated provisioning and routing without changing
the engine's single-workspace trust boundary.

PostgreSQL is the only source admitted today. NVIDIA includes other connectors
but each needs its own permission, network, discovery and query tests before
admission. Replicate warehouse records, application events or structured memory
provider exports into dedicated reporting tables upstream. Preserve source IDs
and timestamps in those tables. Rebuild explicitly after schema changes.
`add()` and `ingest()` for arbitrary text are intentionally absent: the
native pipeline catalogs relational sources, not arbitrary event writes.

For MCP, NVIDIA's hosted implementation delegates identity to the upstream
gateway via OAuth. The local stdio adapter uses corresponding read tools over
the authenticated Anchor API instead of starting a second identity system.
It never implements retrieval or SQL itself.
