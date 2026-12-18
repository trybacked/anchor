# Client and runtime configuration

## Where requests go

Resolve each option separately: explicit constructor value, then environment, then the default below. `apiKey` / `api_key` reads `ANCHOR_API_KEY`; `baseURL` / `base_url` reads `ANCHOR_BASE_URL`. TypeScript also accepts `baseUrl` if it does not conflict. CLI and MCP use the Python environment path.

- No key, whitespace, empty endpoint or malformed reserved prefix: configuration error before I/O.
- `anchor_local_…` and opaque legacy tokens: `http://localhost:8000`. Backed domains are rejected. The exact historical `anchor_` plus 43 URL-safe characters always wins over a prefix match.
- `anchor_live_…`: `https://api.backed.app` (future service). HTTPS is required even with overrides.
- `anchor_test_…`: no default. Set a trusted, explicit non-production origin. The production API is rejected. Use loopback for simulation.

Set both variables together when switching deployments. An explicit endpoint is a trust decision: never derive it from an agent, customer payload or untrusted environment. No DNS lookup can prove who operates a custom domain. Clients accept an origin with optional `/v1` and trailing slash; they send `/v1` once. No userinfo, path prefixes, queries, fragments, redirects or automatic retries. HTTP is limited to `localhost`, `127.0.0.1` and `[::1]` for non-live keys.

TypeScript `timeoutMs` defaults to 915000 per request including the body. Python `timeout` or `ANCHOR_TIMEOUT` defaults to 915 seconds for HTTPX transport phases. Build polling is independent: TypeScript `wait({timeoutMs})` defaults to 15 minutes and Python `wait(timeout=...)` to five. A wait timeout is not cancellation.

## Engine settings

Use [the Compose template](../.env.example) and [self-hosting guide](self-host.md) for mounts and example values. The server reads its own credential from a file, never from the SDK environment.

- `ANCHOR_HOST_PORT` (8000), `ANCHOR_METADATA_VOLUME` (project-scoped), `ANCHOR_DEMO_REPLICAS` (1; use 0 in private deployments) are Compose settings.
- `ANCHOR_SECRETS_DIR` (absolute, `/run/anchor`), `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB` and `POSTGRES_USER` locate [runtime state](cloud-integration.md).
- `ANCHOR_ALLOWED_SOURCES` defaults to `demo:5432` in Compose; empty denies all. `ANCHOR_MODELS_ENABLED=false` prevents model operations. [Configure providers](engine-install.md#configure-inference-at-runtime) on the server only.
- `ANCHOR_BUILD_TIMEOUT_SECONDS` (7200) and `ANCHOR_QUERY_TIMEOUT_SECONDS` (900) accept integers 1–86400. `ANCHOR_MAX_QUERIES` (2) accepts 1–64. `ANCHOR_SHUTDOWN_SECONDS` (15) accepts 1–300. `ANCHOR_MAX_SOURCES` (1) accepts 1–100 and caps how many sources a workspace may connect. Invalid values fail startup.
- `ANCHOR_USAGE_LOGS=true` opts into local structured events. Default off. No Backed analytics endpoint.
