# Multi-tenant mode

One API pool and one metadata database serve many tenants. Single-workspace deployments are unchanged: they run as the default tenant and keep `ANCHOR_API_KEY`.

## Enable

| Variable | Purpose |
| --- | --- |
| `ANCHOR_MULTI_TENANT=true` | Resolve each bearer key to its tenant. `ANCHOR_API_KEY` is not used. |
| `ANCHOR_ADMIN_KEY` | At least 32 characters. Guards `/v1/admin`. |
| `ANCHOR_APP_ROLE` | Optional non-owner database role. Tenant requests switch to it so row-level security is enforced by PostgreSQL itself. |

`ANCHOR_ENCRYPTION_KEY` stays the server key. Each tenant gets its own data key, stored wrapped by it, and source credentials are encrypted with that tenant key.

## Isolation

- Every table (`anchor_sources`, `anchor_jobs`, `anchor_snapshots`, `anchor_workspace`) has `tenant_id`. Each store method filters on it, and a store bound to a tenant cannot see another's rows.
- Row-level security policies match `app.tenant_id`, set per transaction. They bind only when connecting as a role that does not own the tables or bypass RLS, which is what `ANCHOR_APP_ROLE` is for. A superuser or the table owner always bypasses them.
- Idempotency keys and the one-active-build rule are per tenant, so tenants build concurrently.
- A tenant's allowed sources are its own list. A tenant without one cannot register any source; it never falls back to another tenant's list.

## Sources

A tenant may connect up to its `max_sources` sources, or `ANCHOR_MAX_SOURCES` (default 1) when it has none (`409 source_limit` beyond it). Each source is built and published independently. When more than one is published, ontology, search, ask and export calls must name one with `source_id` (query parameter on reads, body field on writes); otherwise they answer `409 source_required`. With one source the parameter is optional.

## Administration

Operator-only, hidden from the public contract.

| Call | Effect |
| --- | --- |
| `POST /v1/admin/tenants` `{id?, name, allowed_sources, models?, max_sources?}` | Create a tenant and return its key once. With a known `id` it keeps the data and issues a fresh key. |
| `PUT /v1/admin/tenants/{id}/allowed-sources` | Replace the allowlist. |
| `PUT /v1/admin/tenants/{id}/max-sources` `{max_sources}` | Set how many sources the tenant may keep connected (default: `ANCHOR_MAX_SOURCES`, itself 1). Lowering it keeps existing sources but blocks new ones. |
| `PUT /v1/admin/tenants/{id}/models` | Replace the tenant's provider settings (`ANCHOR_MODELS_ENABLED`, `<ROLE>_API_KEY`, `_ENDPOINT`, `_MODEL`). Stored encrypted. A tenant with settings never falls back to the operator's provider credentials; one without keeps using the process environment. |
| `POST /v1/admin/tenants/{id}/key` | Rotate the key. |
| `DELETE /v1/admin/tenants/{id}` | Delete the tenant and its rows. Refused while a build is active. |

## Limits

- One worker holds the build lock for the whole deployment and serves tenants oldest first. Queries scale with API replicas; builds are serial.
- Each build still creates its own `anchor_build_*` database on the shared PostgreSQL server, created by the pinned NVIDIA engine. Those databases are not row-shared.
- Model settings are deployment-wide.
