# Architecture

Anchor is a monorepo with one rule: **the engine knows nothing about the server, and the server
contains no ontology logic.** Everything else follows from it.

```mermaid
flowchart TB
    subgraph clients [Clients]
        py[Python SDK + CLI]
        ts[TypeScript SDK]
        mcp[MCP server]
    end
    subgraph server [apps/server · anchor-server]
        api[REST API · FastAPI]
        worker[Build worker]
        store[(PostgreSQL<br/>sources · documents<br/>jobs · publications)]
    end
    subgraph engine [packages/engine · anchor-engine]
        pipeline[Build pipeline]
        ask[Ask]
        retrieval[Search]
        llm[Model providers]
        documents[Document parsers]
        sources[Read-only sources]
        ontology[Ontology model + YAML]
    end
    py --> api
    ts --> api
    mcp --> py
    api --> store
    worker --> store
    api --> ask & retrieval
    worker --> pipeline
    pipeline --> llm & documents & sources & ontology
    ask --> llm & sources & retrieval
    llm -.HTTPS.-> provider[(OpenAI · Anthropic<br/>compatible endpoint)]
    sources -.read only.-> db[(Your database)]
```

## Packages

| Path | Distribution | Depends on | Role |
| --- | --- | --- | --- |
| `packages/engine` | `anchor-engine` | httpx, pydantic, PyYAML, sqlglot | Builds and queries ontologies. A library and a CLI. No web framework, no storage. |
| `apps/server` | `anchor-server` | engine, FastAPI, psycopg | HTTP, authentication, tenancy, persistence, the job queue. |
| `packages/python` | `trybacked-anchor` | httpx, pydantic | REST client and the `anchor` CLI. Does not import the engine. |
| `packages/typescript` | `@trybacked/anchor` | yaml | REST client, snapshots and `anchor-diff`. |
| `packages/mcp` | `anchor-mcp` | Python SDK, mcp | Read-only tools for agents. |

The SDKs depend only on the wire contract ([`openapi.json`](openapi.json)), which a test keeps in
sync with the server and another test keeps identical between Python and TypeScript.

## The engine

```
anchor_engine/
  ontology/     The document: model, canonical YAML codec, validation, naming, rendering for prompts
  llm/          Providers over plain HTTP: transport and retries, OpenAI, Anthropic,
                JSON-schema handling, validated structured output, settings
  documents/    Parsers (PDF, DOCX, PPTX, XLSX, HTML, Markdown, text) and chunking
  sources/      Read-only database access (PostgreSQL, SQLite), profiling, the SQL gate
  pipeline/     The build: knowledge extraction and grounding, schema inference,
                semantics, metrics, prompts, orchestration
  retrieval/    What agents read: context for a question and overview; BM25 index,
                packed embeddings, rank fusion
  ask/          Question answering
  errors.py     One hierarchy; messages are safe by construction
  testing.py    Scripted model and hashing embedder for offline tests
```

Design decisions:

- **No provider SDKs.** OpenAI and Anthropic are two small modules over one transport. The
  engine controls every byte it sends, has few dependencies and adding a provider is one file
  implementing `complete(request) -> response`.
- **Models return data, never actions.** Every model call asks for JSON matching a schema and is
  validated with Pydantic. A model has no tools and never touches the database.
- **Deterministic first.** The catalog, key inference, relationships and validation need no
  model. A model adds language and judgment on top, so a build degrades to something useful
  instead of failing.
- **Checks instead of trust.** Quotes are searched in the source text, SQL is parsed and
  compiled, references are validated. See [concepts](concepts.md#what-keeps-a-model-honest).
- **Links, not only similarity.** A look-up starts from the words of a question and is completed
  by the links of the ontology: definitions bring what they rest on, measures their tables and
  rules, tables the ones they join. Its length has a limit that does not depend on the size of
  the organization, and entries of parts that the question does not name are never visited.
- **Bounded requests.** Every step of a build sends a model a piece of bounded size: a passage, a
  table, a group of related tables with the rules that concern them. A larger organization means
  more requests, not longer ones.
- **Safe errors.** `str(EngineError)` never contains provider output, SQL or data. Details are
  in `.detail` for logs. The server can therefore return engine messages verbatim.
- **Cooperative cancellation.** The pipeline calls a `checkpoint()` between model requests and
  database reads. The server uses it for deadlines, cancellation and lease loss.

## The server

```
anchor_server/
  app.py              ASGI app: middleware, error envelope, routers, lifespan
  routes/             resources (sources, documents, builds) · ontology · models · admin
  schemas.py          Wire models: the source of the OpenAPI contract
  contract.py         API version and contract serialization
  auth.py             Single-workspace and multi-tenant key resolution
  models.py           Which provider a workspace uses; endpoint allowlist; client cache
  runtime.py          Per-process services: published-ontology cache, query slots, deadlines, logs
  worker.py           Claims builds, heartbeats a lease, runs the engine, publishes
  source_admission.py Checks that a PostgreSQL role is a locked-down reader
  settings.py         Environment and secret files into one immutable object
  store/              core (pool, tenant scope, encryption) · tenants · sources · documents · jobs
    migrations/       Versioned SQL, applied in order under an advisory lock
```

- **PostgreSQL is the only state.** No broker, no cache server, no object store, no vector
  database. Jobs are rows claimed with `FOR UPDATE SKIP LOCKED`; documents and search vectors
  are `bytea`. Stock PostgreSQL is enough.
- **Leases, not locks held across work.** A worker renews a lease while it builds. A dead
  worker's build is failed by whoever notices the expired lease. Builds are never retried
  automatically, so a provider is never billed twice without the caller asking.
- **Atomic publication.** A build writes its YAML and then moves the workspace's published
  pointer in one transaction. Readers switch from the old ontology to the new one, never to a
  partial one.
- **Tenancy at the bottom.** Every store call goes through a tenant-scoped transaction that
  sets `app.tenant_id`, which row-level security policies enforce. Route code cannot forget it.
- **Per-tenant encryption.** Source URLs, provider keys and documents are sealed with a data
  key per tenant, itself wrapped by the server key.
- **Thin routes.** A route validates input, calls the store or the engine and shapes the output.
  Engine errors map to HTTP in one table (`errors.py`).

## Request flows

**Build.** `POST /v1/builds` validates the request and inserts a job. A worker claims it,
re-checks the source, loads the documents, resolves the workspace's models and calls
`anchor_engine.build` with a progress callback (persisted on the job) and a checkpoint (deadline,
cancellation, lease). The result is validated, stored with its vectors and published.

**Context.** The route loads the published ontology from the same cache and runs
`anchor_engine.look_up`. No chat model is involved. With stored vectors it embeds the question,
which is the only call that leaves the server.

**Ask.** The route loads the published ontology from a per-process cache keyed by digest, takes
a query slot, and runs `anchor_engine.ask`, streaming its progress as server-sent events. The
first event is produced before headers are sent, so a missing model or an unreachable source is
a real HTTP error and not a 200 that fails later.

## Testing

One tree, mirroring the packages:

| | |
| --- | --- |
| `tests/engine` | Unit and pipeline tests with a scripted model, mocked provider transports, SQLite and an embedded PostgreSQL. |
| `tests/server` | Every route, migrations, worker leases and tenancy against an embedded PostgreSQL. |
| `tests/sdk` | SDK, CLI and MCP against mock transports; a loopback server that proves both SDKs issue identical requests and that documentation samples run. |
| `tests/e2e` | The examples, run as written. |
| `benchmarks/tests` | The bench: grading, statistics, and whether the published numbers follow from the evidence. |
| `packages/typescript/tests` | The TypeScript client, the diff tool and the packed tarball. |

No test makes a billable call. [Acceptance](acceptance.md) covers real providers and containers.

## History

Release candidate 1 wrapped NVIDIA Auto Ontology in a child process, with a database per build
and a pgvector image. This release replaces that with the in-process engine described here. The
last revision of the previous design is `abec054`; [MIGRATION.md](../MIGRATION.md) lists what
changed for operators.
