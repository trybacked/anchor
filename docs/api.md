# REST API

Version `v1`. The machine-readable contract is [`openapi.json`](openapi.json); a running server
serves it at `/openapi.json` with an interactive reference at `/docs`.

Base URL: your server's origin plus `/v1`. Send one Bearer key on every request except
`/v1/health`:

```
Authorization: Bearer <ANCHOR_API_KEY>
```

A workspace key administers its workspace: it can register sources, upload documents, change
model settings, build, read and export. Keep it on a server. Responses are `no-store`, carry
`X-Request-ID` and `X-Anchor-Version`, and are JSON unless noted.

## Operations

### Sources

| | | |
| --- | --- | --- |
| `POST` | `/v1/sources` | Register a read-only PostgreSQL source. Body: `{"url": "postgresql://…"}`. `201`. The URL is checked ([sources](sources.md)), encrypted and never returned. |
| `GET` | `/v1/sources` | List. |
| `GET` | `/v1/sources/{id}` | Get: `id`, `kind`, `host`, `port`, `database`, `status`. |
| `DELETE` | `/v1/sources/{id}` | Delete with its builds and publications. `204`. |

### Documents

| | | |
| --- | --- | --- |
| `POST` | `/v1/documents?name=<file name>` | Upload. The body is the **raw file bytes**, not multipart. `201`. Same bytes again return the existing document. |
| `GET` | `/v1/documents` | List. |
| `GET` | `/v1/documents/{id}` | Get: `id`, `name`, `media_type`, `bytes`, `sha256`, `pages`, `created_at`. |
| `DELETE` | `/v1/documents/{id}` | Delete. `204`. |

```sh
curl -sS -X POST "$ANCHOR_BASE_URL/v1/documents?name=policy.pdf" \
  -H "Authorization: Bearer $ANCHOR_API_KEY" \
  -H "Content-Type: application/octet-stream" \
  --data-binary @examples/store/policy.pdf
```

### Model settings

| | | |
| --- | --- | --- |
| `GET` | `/v1/settings/models` | The models in effect and where they come from: `workspace`, `server` or `none`. Keys are never returned. |
| `PUT` | `/v1/settings/models` | Store a provider key and the model choice for this workspace. |
| `DELETE` | `/v1/settings/models` | Forget them and use the server defaults. `204`. |
| `GET` | `/v1/settings/models/available` | Models the configured provider offers to the stored key. |
| `POST` | `/v1/settings/models/available` | Check a key and list its models **without storing anything**. Body: `{"provider", "api_key", "base_url"?}`. |

```json
PUT /v1/settings/models
{
  "chat": {"provider": "anthropic", "model": "<model id>", "api_key": "…", "effort": "high"},
  "embedding": {"provider": "openai", "model": "text-embedding-3-small", "api_key": "…"}
}
```

`provider` is `openai`, `anthropic` or `openai-compatible` (which requires `base_url`). Omit
`api_key` to keep the stored key for the same provider and endpoint. See [models](models.md).

### Builds

| | | |
| --- | --- | --- |
| `POST` | `/v1/builds` | Start a build. `202` with the queued build. |
| `GET` | `/v1/builds` | List, newest first. |
| `GET` | `/v1/builds/{id}` | Status, progress, usage and warnings. |
| `DELETE` | `/v1/builds/{id}` | Cancel. Returns the build. Work already sent to a provider cannot be recalled. |

```json
POST /v1/builds
{
  "source_id": "…",            // optional: omit to build from documents alone
  "document_ids": ["…"],       // optional: omit for every document, [] for none
  "mode": "auto",              // auto | llm | deterministic
  "instructions": "B2B SaaS. Amounts are in EUR.",
  "language": "Italian"
}
```

Send an `Idempotency-Key` header to make a retry return the original build instead of starting
another. One build runs per workspace at a time; a second returns `409 build_active`.

A build moves through `queued`, `ingesting`, `compiling`, `validating` and ends as `ready`,
`failed` or `cancelled`. Poll `GET /v1/builds/{id}`; do not hold a request open. `error` is a
safe one-line reason. `mode` reports what actually ran, `usage` the model requests and tokens,
`warnings` what was skipped or dropped. A client timeout does not cancel a build.

### Ontology

`GET /v1/readiness` returns `{"ready": bool, "build_id": …}` and is always `200` for a healthy
workspace. Every other operation here returns `409 not_ready` until a build is published.

| | | |
| --- | --- | --- |
| `GET` | `/v1/ontology` | The whole document as JSON. See [format](ontology-format.md). |
| `GET` | `/v1/ontology/terms` | Terms, each with its attributes and metrics. |
| `GET` | `/v1/ontology/terms/{id}` | One term. |
| `GET` | `/v1/ontology/relationships` | |
| `GET` | `/v1/ontology/metrics` | |
| `GET` | `/v1/ontology/rules` | |
| `POST` | `/v1/search` | Body: `{"query": "…", "limit": 50}`. Terms ranked for the phrase, each with a `score`. |
| `GET` | `/v1/overview?budget=30000` | The ontology as text for an agent: whole when it fits in `budget` characters (`complete: true`), otherwise a map. |
| `POST` | `/v1/context` | Body: `{"question": "…", "budget": 8000}`. What an agent needs to know for a question, as text. No model. |
| `POST` | `/v1/ask` | Body: `{"question": "…", "stream": false}`. Needs a model. |
| `POST` | `/v1/export` | The published YAML bytes. Body: `{}` or `{"digest": "<sha256>"}` to require a version. |

`/v1/export` answers `application/x-yaml` with the header `X-Content-SHA256`. Verify it; both
SDKs do.

### Service

`GET /v1/health` is anonymous and reports only that the process is alive. Use
`/v1/readiness` to learn whether an ontology is published.

## Context for agents

An agent that writes its own SQL does not need Anchor to answer: it needs to know what the
question means here. `POST /v1/context` returns that, and no model is involved:

```json
{
  "query": "How many active customers do we have?",
  "text": "Defined here: Active customer.\n\nDEFINITIONS\n- Active customer: …",
  "terms": ["active_customer", "customer"],
  "metrics": ["active_customers"],
  "rules": ["test_customers_never_count"],
  "tables": ["public.customers", "public.orders"],
  "passages": [],
  "domains": [],
  "named": ["term:active_customer"],
  "unknown": [],
  "truncated": false,
  "build_id": "…"
}
```

`text` is what the agent should read; the other fields say what is in it. It never exceeds
`budget` characters (1,000 to 60,000), whatever the size of the ontology. `named` lists the terms
and metrics the question mentions, `domains` the parts of the organization it names, `unknown` the
words found nowhere: a hint that something is not defined. `truncated` means that something
relevant did not fit.

## Asking

```json
{
  "answer": "Net revenue for completed orders is 140.00.",
  "sql": "SELECT SUM(…) AS value FROM …",
  "columns": ["value"],
  "rows": [{"value": "140.00"}],
  "terms": ["payment", "order", "refund"],
  "sources": ["<source id>"],
  "metadata": {"build_id": "…", "attempts": 1, "truncated": false, "usage": {…}}
}
```

`sql` is `null` when the answer comes from definitions alone. Rows are capped at 200 and
`metadata.truncated` says whether more existed. Treat `sql` and `rows` as sensitive.

With `"stream": true` the response is `text/event-stream`:

```
data: {"type":"progress","stage":"searching"}

data: {"type":"progress","stage":"planning"}

data: {"type":"progress","stage":"querying"}

data: {"type":"progress","stage":"answering"}

data: {"type":"result","answer":"…","sql":"…", …}

data: [DONE]
```

Exactly one `result` precedes `[DONE]`. A failure before the first event is a normal HTTP error.
A failure afterwards arrives in band as `{"type":"error","code":"…"}` followed by `[DONE]`. Do
not retry a stream that has started, and disable response buffering in any proxy.

## Pagination

List operations take `skip` (default 0) and `limit` (default 50, maximum 100) and return

```json
{"items": [...], "total": 12, "skip": 0, "limit": 50}
```

## Errors

```json
{"error": {"code": "not_ready", "message": "Publish a successful build first.", "request_id": "…"}}
```

Branch on `code`, never on `message`. Messages are written to be safe to show: they never
contain SQL, row values, connection details or provider diagnostics. Validation errors do not
echo the request, because it can contain secrets.

| Status | Codes |
| --- | --- |
| 400 | `invalid_key` (malformed `Idempotency-Key`) |
| 401 | `unauthorized` |
| 403 | `models_locked`, `endpoint_not_allowed` |
| 404 | `not_found` |
| 409 | `not_ready`, `rebuild_required`, `build_active`, `source_exists`, `source_busy`, `source_moved`, `document_limit`, `invalid_transition`, `models_outdated` |
| 413 | `document_too_large` |
| 422 | `invalid_request`, `invalid_source`, `invalid_document`, `invalid_models`, `nothing_to_build`, `unsafe_sql`, `ask_failed`, `model_refused` |
| 429 | `busy` (all query slots in use), `model_rate_limited` |
| 502 | `model_error`, `model_authentication`, `model_invalid_output`, `source_error`, `engine_failed`, `no_answer` |
| 503 | `models_disabled`, `store_unavailable` |
| 504 | `engine_timeout` |

`rebuild_required` means the published ontology predates this engine: start a new build.
`models_disabled` means no model is configured: [configure one](models.md) or build with
`mode: deterministic`.

A gateway in front of Anchor may add `402 insufficient_credits`, `429 usage_limit_exceeded` and
`503 workspace_unavailable`. The SDKs recognize them.

## Limits

| | Default | Setting |
| --- | --- | --- |
| Build deadline | 7200 s | `ANCHOR_BUILD_TIMEOUT_SECONDS` |
| Question deadline | 900 s | `ANCHOR_QUERY_TIMEOUT_SECONDS` |
| Concurrent searches and questions | 4 | `ANCHOR_MAX_QUERIES` |
| Document size | 32 MiB | `ANCHOR_MAX_DOCUMENT_BYTES` |

The server never queues a question: when every slot is busy it answers `429 busy` at once.

## Administration

In [multi-tenant mode](multi-tenancy.md) a separate admin key manages workspaces under
`/v1/admin/tenants`. Those routes are not part of the public contract and do not appear in
`openapi.json`.
