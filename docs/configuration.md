# Configuration

Everything is configured through environment variables. With Compose, set them in `.env`
(start from [`.env.example`](../.env.example)) and apply with `docker compose up -d`: a restart
alone does not reload the environment. Empty values are treated as unset.

## Clients

Read by the SDKs, the CLI and the MCP server.

| Variable | |
| --- | --- |
| `ANCHOR_API_KEY` | The workspace key. Required. |
| `ANCHOR_BASE_URL` | The server origin, optionally ending in `/v1`. Defaults to `http://localhost:8000` for local keys. |
| `ANCHOR_TIMEOUT` | Python SDK and CLI: request timeout in seconds. Default 915. |
| `DATABASE_URL` | Read once by `anchor connect`. |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `ANCHOR_LLM_API_KEY`, `ANCHOR_EMBEDDING_API_KEY` | Read by `anchor models set` and sent to your server once. |

## Models

Server defaults, used by every workspace that has not stored its own
[model settings](models.md). All optional: without `ANCHOR_LLM_MODEL` builds are deterministic.

| Variable | Default | |
| --- | --- | --- |
| `ANCHOR_LLM_MODEL` | — | Chat model id. Enables model-written ontologies and answers. |
| `ANCHOR_LLM_PROVIDER` | inferred | `openai`, `anthropic` or `openai-compatible`. Inferred from the model name or from `ANCHOR_LLM_BASE_URL`. |
| `ANCHOR_LLM_API_KEY` | — | Key for the chat provider. Falls back to `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`. |
| `ANCHOR_LLM_BASE_URL` | provider's | Endpoint. Required for `openai-compatible`. |
| `ANCHOR_LLM_EFFORT` | provider's | `low`, `medium`, `high`, `xhigh` or `max`, where the model supports it. |
| `ANCHOR_LLM_MAX_OUTPUT_TOKENS` | 16000 | Output budget per request, including the model's reasoning. |
| `ANCHOR_ANTHROPIC_VERSION` | `2026-10-21` | The `anthropic-version` header. |
| `ANCHOR_EMBEDDING_MODEL` | — | Embedding model id. Enables semantic search. |
| `ANCHOR_EMBEDDING_PROVIDER` | `openai` | `openai` or `openai-compatible`. |
| `ANCHOR_EMBEDDING_API_KEY` | — | Falls back to `OPENAI_API_KEY`. |
| `ANCHOR_EMBEDDING_BASE_URL` | provider's | |
| `ANCHOR_EMBEDDING_DIMENSIONS` | model's | Shorter vectors, for models that support it. |
| `ANCHOR_SAMPLE_VALUES` | `true` | `false` keeps every data value out of the ontology and out of prompts. |
| `ANCHOR_WORKSPACE_MODELS` | `true` | `false` stops workspace keys from storing their own model settings. |
| `ANCHOR_MODEL_ENDPOINTS` | `*` single workspace, empty multi-tenant | Origins a workspace may use as a custom `base_url`, comma-separated, or `*`. |

A malformed model configuration stops the server at startup instead of failing a request later.

## Server

| Variable | Default | |
| --- | --- | --- |
| `ANCHOR_SECRETS_DIR` | `/run/anchor` | Directory with `api_key`, `encryption_key` and `db_password` files. Files win over the variables below. |
| `ANCHOR_API_KEY` | — | The workspace key, when not mounted as a file. |
| `ANCHOR_ENCRYPTION_KEY` | — | A Fernet key, when not mounted as a file. Losing it makes stored credentials unrecoverable. |
| `DATABASE_URL` | — | Anchor's own PostgreSQL. Also `DATABASE_PRIVATE_URL`, `DATABASE_PUBLIC_URL`, `POSTGRES_URL`. |
| `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_USER`, `POSTGRES_DB`, `POSTGRES_PASSWORD` | — | Alternative to `DATABASE_URL`. `PGHOST`… are accepted too. |
| `PORT` | 8000 | Listening port. |
| `ANCHOR_HOST` | `0.0.0.0` | Listening address. The container binds every interface; publish the port only where intended. |
| `ANCHOR_ALLOWED_SOURCES` | empty | `host:port` pairs a source may point at. Empty denies all. See [sources](sources.md). |
| `ANCHOR_WORKERS` | 1 | Build workers inside the API process. `0` runs none: start `anchor-server worker` separately. |
| `ANCHOR_BUILD_CONCURRENCY` | 4 | Model requests a build issues in parallel. |
| `ANCHOR_BUILD_TIMEOUT_SECONDS` | 7200 | Deadline for a build. |
| `ANCHOR_QUERY_TIMEOUT_SECONDS` | 900 | Deadline for a question. |
| `ANCHOR_MAX_QUERIES` | 4 | Concurrent searches and questions. Beyond it requests get `429 busy`. |
| `ANCHOR_JOB_LEASE_SECONDS` | 60 | How long a worker may go silent before its build is declared interrupted. |
| `ANCHOR_DB_POOL_SIZE` | 10 | Connections to Anchor's PostgreSQL per process. |
| `ANCHOR_MAX_DOCUMENT_BYTES` | 33554432 | Largest upload. |
| `ANCHOR_MAX_DOCUMENTS` | 200 | Documents per workspace. |
| `ANCHOR_SHUTDOWN_SECONDS` | 15 | Grace period for in-flight work on SIGTERM. |
| `ANCHOR_USAGE_LOGS` | `false` | One JSON line per request and per operation on stdout. Never includes bodies, prompts, SQL or rows. |
| `ANCHOR_DEBUG_ERRORS` | `false` | Print tracebacks of unexpected build failures to stderr. They can contain data: development only. |

## Multi-tenancy

| Variable | |
| --- | --- |
| `ANCHOR_MULTI_TENANT` | `true` resolves each key to its tenant. `ANCHOR_API_KEY` is then unused. |
| `ANCHOR_ADMIN_KEY` | At least 32 characters. Guards `/v1/admin`. Required in multi-tenant mode. |
| `ANCHOR_APP_ROLE` | A non-owner database role that tenant requests switch to, so PostgreSQL enforces row-level security. |

See [multi-tenancy](multi-tenancy.md).

## Compose only

| Variable | Default | |
| --- | --- | --- |
| `ANCHOR_HOST_PORT` | 8000 | Host port, bound to `127.0.0.1`. |
| `ANCHOR_DEMO_REPLICAS` | 1 | `0` omits the synthetic store. |
| `ANCHOR_METADATA_VOLUME` | `<project>_postgres_data` | Volume of Anchor's PostgreSQL. Never share it between projects. |

## Commands

| Command | |
| --- | --- |
| `anchor-server serve` | API plus in-process workers. |
| `anchor-server worker` | Workers only, for scaling builds separately. |
| `anchor-server migrate` | Apply schema migrations and exit. |
| `anchor-server openapi --out FILE` | Write the OpenAPI contract. `--check FILE` verifies it. |

`serve` applies pending migrations on startup. Migrations are versioned, transactional and
protected by an advisory lock, so several replicas can start at once.
