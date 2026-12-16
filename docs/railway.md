# Deploy on Railway (headless API)

The API image is `Dockerfile.gateway` (same build as `engine/nvidia/Dockerfile`). Compose bootstrap volumes are **not** used on Railway; configuration comes from **environment variables**.

## 1. PostgreSQL

Add a **PostgreSQL** service and **connect** it to the API service (same project). Railway injects `DATABASE_URL` and `PGHOST` / `PGUSER` / `PGPASSWORD` / `PGDATABASE` on the API service.

The metadata store needs **pgvector** (with `halfvec`). Stock Railway Postgres may not include it; enable the extension in the database or use a Postgres image that ships pgvector before running builds.

## 2. Required variables (API service)

| Variable | Purpose |
|----------|---------|
| `ANCHOR_API_KEY` | Workspace Bearer key (`anchor_local_…`, length ≥ 32). |
| `ANCHOR_ENCRYPTION_KEY` | Fernet key (generate once, keep stable across deploys). |

Generate:

```sh
python -c "import secrets; from cryptography.fernet import Fernet; print('ANCHOR_API_KEY=anchor_local_' + secrets.token_urlsafe(32)); print('ANCHOR_ENCRYPTION_KEY=' + Fernet.generate_key().decode())"
```

If the database link does not expose `DATABASE_URL` on the API service, add a reference manually, for example `${{Postgres.DATABASE_URL}}` (use your Postgres service name in the Railway UI).

## 3. Recommended

| Variable | Value |
|----------|--------|
| `ANCHOR_ALLOWED_SOURCES` | Empty to deny all sources until you configure allowlist. |
| `ANCHOR_MODELS_ENABLED` | `false` until inference is configured. |
| `ANCHOR_DEMO_REPLICAS` | N/A on Railway (no demo container). |

Railway sets **`PORT`**; the API listens on that port (not a fixed 8000). Health checks use `/v1/health` (see `railway.toml`).

## 4. Deploy

Push a revision that includes `apps/api/runtime_env.py` (Postgres and secrets from env, not `KeyError` on `POSTGRES_HOST`). Redeploy after setting variables.

Local parity: `docker compose` still uses `POSTGRES_*` and files under `ANCHOR_SECRETS_DIR` (`/run/anchor`).