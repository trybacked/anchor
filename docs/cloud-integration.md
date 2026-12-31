# Private gateway integration contract

This is a handoff for `trybacked/anchor-cloud`, not a running hosted product. The public image
supplies a complete API, build worker and engine for one workspace, or for many in
[multi-tenant mode](multi-tenancy.md). The private platform owns accounts, OAuth, organizations,
external key lifecycle, authorization, provisioning, routing, monitoring, metering, entitlements,
billing and the dashboard. No public runtime calls a Backed control plane.

## Request boundary

1. Terminate TLS at the private gateway. Accept exactly one Bearer credential. Validate the full
   key, environment, revocation, workspace membership and operation permission **before**
   forwarding any body. Reject test keys on production and vice versa. Never issue tokens
   matching the legacy `^anchor_[A-Za-z0-9_-]{43}$` shape. Prefixes are not authentication.
2. Resolve the private upstream and its internal key from trusted provisioning state only. Reject
   unknown methods or routes; expose only the [v1 operations](api.md), not `/docs`,
   `/openapi.json`, `/v1/admin` or a generic proxy. Deny source, document, model-settings and
   build administration to ordinary agents. Authorize exports, raw SQL and row visibility
   explicitly. A read-only MCP surface is not a permission boundary.
3. Rebuild the upstream request with the dedicated workspace key. Drop inbound authorization,
   cookies, identity, routing, workspace and forwarding headers. Preserve only the validated
   path, query, body, content negotiation and `Idempotency-Key`. Never redirect credentials. Use
   authenticated private transport between hosts. Never give SDK users the internal key or
   network access to the runtime's listener.
4. Preserve [OpenAPI](openapi.json) status, content type, error envelope, download checksum and
   SSE framing. Disable response buffering for `/v1/ask`; do not retry a started stream. Document
   uploads are raw bodies up to `ANCHOR_MAX_DOCUMENT_BYTES`: stream them, do not buffer or log
   them. Map a fresh public request id to the runtime's `X-Request-ID`, keeping the public header
   and the error body consistent. Preserve `X-Anchor-Version`. Do not cache customer responses.
5. Use [documented errors](api.md#errors) for gateway failures. Return 401 for invalid keys, 403
   for insufficient scope, 402 `insufficient_credits`, 429 `usage_limit_exceeded` and 503
   `workspace_unavailable` for a provisioned but unreachable runtime. Both SDKs recognize those
   codes. Never fall back to a shared workspace. Do not infer workspace identity from URL
   parameters, source ids or model outputs.

## Provision a runtime

Pin the public revision and the image digest per rollout. The image builds from
[this Dockerfile](../Dockerfile). Choose one isolation model:

- **One runtime per workspace.** Use the [private Compose profile](self-hosting.md#a-workspace-without-the-demo)
  or an equivalent scheduler unit with a unique project name, volume and port, the demo disabled
  and an initially empty source allowlist. Never share the metadata database, encryption key or
  secret volume across workspaces.
- **One multi-tenant runtime.** Enable [multi-tenancy](multi-tenancy.md) with `ANCHOR_APP_ROLE`,
  create tenants through `/v1/admin` and keep `ANCHOR_ADMIN_KEY` in the control plane only.

In both cases:

- The metadata database is stock PostgreSQL. No extensions and no per-build databases are needed.
  Use a separate reporting reader, never the metadata role, for customer data.
- The API reads `api_key`, `db_password` and `encryption_key` (Fernet) from `ANCHOR_SECRETS_DIR`,
  default `/run/anchor`, read-only for UID 10001, or `ANCHOR_API_KEY`, `ANCHOR_ENCRYPTION_KEY`
  and `DATABASE_URL` from the environment. Deliver **only** the internal `api_key` to the
  gateway's protected secret store. Use [rotation](self-hosting.md#rotate-the-workspace-key)
  independently of external key revocation.
- Run `anchor-server serve` for the API with in-process workers, or `ANCHOR_WORKERS=0` on the
  API plus dedicated `anchor-server worker` processes. `anchor_server.app.application()` returns
  the ASGI app; entering its lifespan migrates the store and starts the workers.
- Probe anonymous `GET /v1/health` for liveness. Then send authenticated `GET /v1/readiness`
  with the internal key: HTTP 200 with `ready: false` is a healthy **empty** workspace. Only
  `ready: true` with a build id indicates a published ontology. Neither probe tests provider
  availability.

## Data and model lifecycle

Approve a [source host and reader](sources.md) out of band. Set the allowlist and the network
egress policy, then register via `POST /v1/sources`. Do not log this request, document uploads
or `PUT /v1/settings/models`.

Models are either operator defaults (`ANCHOR_LLM_*`, `ANCHOR_EMBEDDING_*`) or per-workspace
settings stored through the API or the admin API, encrypted at rest. A workspace with its own
settings never uses the operator's key. Decide per plan who pays: set
`ANCHOR_WORKSPACE_MODELS=false` to manage models centrally, and keep `ANCHOR_MODEL_ENDPOINTS`
empty so tenants cannot point the runtime at arbitrary endpoints. Require customer approval for
provider data transfer ([what is sent](models.md#what-is-sent-to-the-provider)). Never inject
gateway secrets into the model environment.

Submit `POST /v1/builds` once per intended version with an idempotency key. Persist the returned
build id and poll it; do not keep a gateway request open for a build. Set proxy deadlines
consistently with the [execution limits](configuration.md#server), including long intervals
between SSE events. Enforce aggregate concurrency in the gateway. On timeout check the build's
state; only `ready` publishes. A cancellation cannot recall work already sent to a provider.

## Metering

Each build reports `usage` (`requests`, `input_tokens`, `output_tokens`) on `GET /v1/builds/{id}`,
and each answer reports the same under `metadata.usage`. These are the provider's own counts
where it returns them. Treat a missing count as unknown, never as zero.

## Observability

With `ANCHOR_USAGE_LOGS=true`, collect JSON lines from stdout within the trusted runtime:

- `event: http.response` with `operation` (the registered route name or `unmatched`),
  `request_id`, `http_status` and `time_to_headers_ms`. A 200 stream header does not prove
  completion.
- `operation` (`build`, `search`, `ask`) with `build_id`, `duration_ms` and `status` (`success`,
  `failed`, `cancelled`, `timeout`, `busy`). Execution duration excludes queue time.

Attach workspace context from the scheduler, not from request headers. Count requests separately
from completed operations. Events are best effort, not an exactly-once billing ledger. Do not
capture bodies, prompts, SQL, rows, secrets or raw paths. No telemetry is sent to Backed.

## Drain, upgrade and recover

Stop new traffic, wait for active work, then send SIGTERM with at least
`ANCHOR_SHUTDOWN_SECONDS` of grace. On restart the worker lease protects recovery: queued work
remains, interrupted builds fail, and the previous publication survives. Reconcile by polling
before a new attempt. Never delete a customer's reporting database.

Take a cold encrypted backup of all matching volumes, restore into isolation, test the new image
and its migrations, then roll out one workspace at a time. A release that changes the ontology
format requires a rebuild: reads return `409 rebuild_required` until then. Roll back the old
image **and** its matching backup as a unit. On missing secrets or inconsistent state withdraw
routing and restore; do not regenerate keys over existing data. For deprovisioning revoke
routing first, drain and apply the private retention policy.

## Release gates

Build the TypeScript SDK (`pnpm build` in `packages/typescript`), then run
`uv run pytest tests/sdk/test_gateway.py tests/server -q`. The loopback simulator checks both
SDKs, the CLI and MCP without a real gateway, and asserts that Python and TypeScript put
identical requests on the wire. Run the [acceptance checks](acceptance.md) for a real provider
and for the container stack.

Before launch, test two isolated workspaces, revocation and scopes, restore and rotation,
network isolation, model-backed builds and answer accuracy, document uploads, SSE disconnects,
outage handling and observability redaction against staging. Use an explicit test origin.
Publish clients and activate signup links only through separate approved release procedures.
