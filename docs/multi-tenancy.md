# Multi-tenancy

One deployment can serve many workspaces (tenants) from one API pool and one PostgreSQL
database. Single-workspace deployments are unchanged: they run as the default tenant and keep
`ANCHOR_API_KEY`.

## Enable

| Variable | |
| --- | --- |
| `ANCHOR_MULTI_TENANT=true` | Resolve each Bearer key to its tenant. `ANCHOR_API_KEY` is not used. |
| `ANCHOR_ADMIN_KEY` | At least 32 characters. Guards `/v1/admin`. |
| `ANCHOR_APP_ROLE` | A database role that does not own the tables. Tenant requests switch to it, so PostgreSQL itself enforces row-level security. Strongly recommended. |

`ANCHOR_ENCRYPTION_KEY` remains the server key. Each tenant gets its own data key, stored wrapped
by the server key. Source credentials, model keys and documents are encrypted with the tenant's key.

## Isolation

- Every tenant table (sources, documents, builds, publications, search indexes and workspace
  settings) carries `tenant_id`. Each store operation filters on it, and a store bound to one
  tenant cannot address another's rows.
- Row-level security policies match `app.tenant_id`, set per transaction. They bind only for a
  role that neither owns the tables nor bypasses RLS: that is what `ANCHOR_APP_ROLE` is for.
  A superuser or the table owner always bypasses them.
- Idempotency keys and the one-active-build rule are per tenant, so tenants build concurrently.
- A tenant's allowed sources are its own list. A tenant with an empty list cannot register a
  source and never falls back to another tenant's. `ANCHOR_ALLOWED_SOURCES` applies only to the
  default single workspace.
- **Models.** A tenant that stored its own provider settings uses exactly those and never the
  operator's key. A tenant without settings uses the server defaults, which means the operator
  pays for its usage.
- **Custom model endpoints** are refused by default, because a tenant-supplied `base_url` would
  make the server connect to an address the tenant chose. List trusted origins in
  `ANCHOR_MODEL_ENDPOINTS`. Set `ANCHOR_WORKSPACE_MODELS=false` to manage every tenant's models
  yourself.

## Administration

Operator-only routes, authenticated with `ANCHOR_ADMIN_KEY` and absent from the public contract.

| Call | Effect |
| --- | --- |
| `POST /v1/admin/tenants` `{id?, name, allowed_sources, models?}` | Create a tenant and return its key **once**. With a known `id` it keeps the data and issues a fresh key. |
| `PUT /v1/admin/tenants/{id}/allowed-sources` `{allowed_sources}` | Replace the allowlist. |
| `PUT /v1/admin/tenants/{id}/models` `{chat?, embedding?}` | Set the tenant's provider settings, encrypted. Same body as `PUT /v1/settings/models`. No endpoint allowlist applies: the operator chooses deliberately. |
| `DELETE /v1/admin/tenants/{id}/models` | Return the tenant to the server defaults. |
| `POST /v1/admin/tenants/{id}/key` | Rotate the tenant's key. |
| `DELETE /v1/admin/tenants/{id}` | Delete the tenant and all its rows. Refused while a build is active. |

```sh
curl -sS -X POST "$ANCHOR_BASE_URL/v1/admin/tenants" \
  -H "Authorization: Bearer $ANCHOR_ADMIN_KEY" -H "Content-Type: application/json" \
  -d '{"name": "acme", "allowed_sources": ["db.acme.internal:5432"]}'
```

## Capacity

- Questions and searches scale with API replicas.
- Builds are jobs claimed from a queue with row locks, so any number of workers can run across
  replicas (`ANCHOR_WORKERS`, or dedicated `anchor-server worker` processes). Tenants are served
  oldest job first.
- Each tenant's data lives in shared tables. There are no per-build databases.

## Not included

Accounts, sign-up, billing, metering, quotas and a dashboard are outside this repository. Put
them in a gateway in front of Anchor; the [private gateway contract](cloud-integration.md)
describes that boundary.
