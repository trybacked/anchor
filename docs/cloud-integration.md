# Private gateway integration contract

This is a handoff for `trybacked/anchor-cloud`, not a running hosted product. The public image supplies a complete, single-workspace API, worker and pinned NVIDIA Auto Ontology adapter. The private platform owns accounts, OAuth, organizations, external key lifecycle, authorization, provisioning, routing, monitoring, metering, entitlements, billing and dashboard. No public runtime calls a Backed control plane.

## Request boundary

1. Terminate TLS at the private gateway. Accept exactly one Bearer credential. Validate the full key, environment, revocation, workspace membership and operation permission **before** forwarding any body. Reject test keys on production and vice versa. Never issue tokens matching the legacy `^anchor_[A-Za-z0-9_-]{43}$` shape. Prefixes are not authentication.
2. Resolve the private upstream and internal key from trusted provisioning state only. Reject unknown methods or routes; expose only the [v1 operations](protocol.md), not engine docs or a generic proxy. Deny source and build administration to ordinary agents. Authorize exports, raw SQL and row visibility explicitly. A read-only MCP surface is not a permission boundary.
3. Rebuild the upstream request with the dedicated workspace key. Drop inbound authorization, cookies, identity, routing, workspace and forwarding headers. Preserve only validated path, query, body, content negotiation and `Idempotency-Key`. Never redirect credentials. Use authenticated private transport between hosts. Never give SDK users the engine key or network access to its listener.
4. Preserve [OpenAPI](openapi.json) status, content type, error envelope, download checksum and SSE framing. Disable response buffering for `/v1/ask`; do not retry a started stream. Map a fresh public request ID to the engine's `X-Request-ID`, keeping the public header and error body consistent. Preserve `X-Anchor-Version`. Do not cache customer responses.
5. Use [documented errors](api-reference.md#errors) for gateway failures. Return 401 for invalid keys, 403 for insufficient scope and 503 `workspace_unavailable` for a provisioned but unreachable runtime. Never fall back to a shared workspace. Do not infer workspace identity from URL parameters, source IDs or model outputs.

## Provision one runtime

Pin the public revision and image digest per rollout. The image builds from [this Dockerfile](../engine/nvidia/Dockerfile) with upstream `48dd4938aacaa8d8a80b87399cb5247abed94058`. Use the [private Compose profile example](self-host.md#private-runtime-without-a-demo) with a unique project name, volume and port, demo disabled, and an initially empty source allowlist. For a scheduler, provide equivalent per-workspace network, CPU, memory, disk and egress isolation. Never share the metadata cluster, engine databases, encryption key or secret volume across workspaces.

- The metadata PostgreSQL cluster requires pgvector and a trusted role able to create and retire per-build databases and run the pinned migrations. Compose supplies `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_USER`, `POSTGRES_DB`. Use a separate reporting reader, never this privileged role, for customer data.
- Run bootstrap to completion before the first startup. Persist the matching [data and secret volumes](self-host.md#persistence-and-recovery). The API reads `api_key`, `db_password` and `encryption_key` (Fernet) from `ANCHOR_SECRETS_DIR`, default `/run/anchor`, read-only for UID 10001. Deliver **only** the internal `api_key` to the gateway's protected secret store. Use [rotation](self-host.md#rotate-the-workspace-key) independently of external key revocation.
- Start one API process and worker using the image command `python -m apps.api.main`. For embedding, `apps.api.main.application()` returns the ASGI app; enter its lifespan to migrate the store and start the worker. The image supplies `ENGINE_PYTHON` and `/opt/migrate.sh`. Build databases migrate on demand. No NVIDIA HTTP server, user account, browser or per-request workspace selector is involved.
- Probe anonymous `GET /v1/health` for process liveness. Then send authenticated `GET /v1/readiness` with the internal key: HTTP 200 and `ready:false` is a healthy **empty** workspace. Permit registration and builds. Only `ready:true` with a build ID indicates a published ontology. Neither probe tests provider availability.

## Data and model lifecycle

Approve a [source host and reader](sources.md) out of band. Set `ANCHOR_ALLOWED_SOURCES` and network egress policy, recreate the API, then register via `POST /v1/sources`. Do not log this request. Inference is off until `ANCHOR_MODELS_ENABLED=true` and credentials are present. Configure `REASONING`, `NON_REASONING`, `EMBED` and `RERANK` role triplets (`_API_KEY`, `_ENDPOINT`, `_MODEL`) or [supported defaults](engine-install.md#configure-inference-at-runtime). Require customer approval for provider data transfer. Never inject gateway secrets into the model environment.

Submit `POST /v1/builds` once per intended version with an idempotency key. Persist the returned job ID and poll it; do not keep a gateway request open for compilation. Set proxy deadlines consistently with [execution limits](configuration.md#engine-settings), including long intervals between SSE events. Enforce aggregate concurrency in the gateway. On timeout check job state; only `ready` publishes. A cancellation cannot recall work already dispatched to providers.

## Observability

With `ANCHOR_USAGE_LOGS=true`, collect local JSON stdout within the trusted runtime:

- `event: http.response`, `operation` (registered route name or `unmatched`), `request_id`, `http_status`, `time_to_headers_ms`. A 200 stream header does not prove completion.
- `operation` (`build`, `search`, `ask`), `build_id`, `duration_ms`, `status` (`success`, `failed`, `cancelled`, `timeout`, `busy`). Execution duration excludes queue time.

Attach workspace context from the scheduler, not request headers. Count requests separately from completed operations. Events are best effort, not an exactly-once billing ledger. Missing token and provider invocation counts are unknown, never zero. Do not capture bodies, prompts, SQL, rows, secrets or raw paths. No telemetry is sent to Backed.

## Drain, upgrade and recover

Stop new traffic, wait for active work, then send SIGTERM with at least `ANCHOR_SHUTDOWN_SECONDS` grace. Shutdown signals the worker and bounds child execution. On restart the worker lease protects recovery: queued work remains, interrupted jobs fail, and the previous publication survives. Reconcile by polling before a new attempt. Check capacity for the active database, a fresh build, history and backups. Never delete a customer's reporting database.

Take a cold encrypted backup of all matching volumes, restore into isolation, test the new image and migration, then roll out one workspace at a time. Rebuild before serving a changed embedding model or incompatible engine. Roll back the old image **and** matching backup as a unit. On missing secrets or inconsistent state withdraw routing and restore; do not regenerate keys over existing data. For deprovisioning revoke routing first, drain and apply the private retention policy.

## Release gates

Build the TypeScript SDK (`pnpm build` in `packages/typescript`), install the [Python test dependencies](../CONTRIBUTING.md) and run `python -m pytest tests/test_gateway.py tests/test_api.py`. The loopback simulator checks both SDKs, CLI and MCP without a real gateway. Run `python tests/acceptance.py --startup` for real model-free Docker checks.

Before launch, test two isolated workspaces, revocation and scopes, restore and rotation, network isolation, provider-backed compilation and answer accuracy, SSE disconnects, outage handling and observability redaction against staging. Use an explicit test origin. Publish clients and activate signup links only through separate approved release procedures.
