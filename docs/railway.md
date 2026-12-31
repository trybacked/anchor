# Deploy on Railway

One container built from the repository [`Dockerfile`](../Dockerfile) and a managed PostgreSQL.
Configuration comes from environment variables; the Compose bootstrap volumes are not used.
[`railway.toml`](../railway.toml) points Railway at the Dockerfile and the health check.

## 1. PostgreSQL

Add a **PostgreSQL** service to the project and connect it to the API service. Railway injects
`DATABASE_URL`. Stock PostgreSQL is enough: Anchor needs no extensions.

If the link does not expose `DATABASE_URL` on the API service, reference it explicitly, for
example `${{Postgres.DATABASE_URL}}`.

## 2. Required variables

| Variable | Purpose |
| --- | --- |
| `ANCHOR_API_KEY` | The workspace Bearer key: `anchor_local_` followed by at least 32 URL-safe characters. |
| `ANCHOR_ENCRYPTION_KEY` | A Fernet key. Generate it once and keep it stable across deploys. |

Generate both locally and paste them into Railway's variable editor. Do not commit them:

```sh
python -c "import secrets; from cryptography.fernet import Fernet; print('ANCHOR_API_KEY=anchor_local_' + secrets.token_urlsafe(32)); print('ANCHOR_ENCRYPTION_KEY=' + Fernet.generate_key().decode())"
```

## 3. Recommended variables

| Variable | Value |
| --- | --- |
| `ANCHOR_ALLOWED_SOURCES` | The `host:port` of your reporting database. Empty denies every source. |
| `ANCHOR_LLM_MODEL` and a provider key | Optional server-wide [model](models.md). Or let the workspace store its own with `anchor models set`. |
| `ANCHOR_MODEL_ENDPOINTS` | Leave unset unless workspaces need custom model endpoints. |

Railway sets `PORT`; the API listens on it. Health checks use `/v1/health`.

## 4. Deploy and use

Deploy, then from your machine, with the key of step 2 from your secret manager:

```sh
export ANCHOR_BASE_URL=https://<your-service>.up.railway.app
export ANCHOR_API_KEY=...
anchor doctor
```

Schema migrations run on startup. To scale builds separately, add a second service from the same
image with the start command `anchor-server worker` and set `ANCHOR_WORKERS=0` on the API.
