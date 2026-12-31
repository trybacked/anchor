# Self-hosting

Run Anchor on your own infrastructure. This guide covers the Compose stack in this repository;
see [Railway](railway.md) for a single container with a managed database. For a first run follow
the [quickstart](quickstart.md).

## What runs

| Service | Image | Purpose |
| --- | --- | --- |
| `api` | built from [`Dockerfile`](../Dockerfile) | REST API and build worker. Runs as a non-root user with every capability dropped. |
| `postgres` | stock PostgreSQL 17 | Anchor's own state: sources, documents, builds, publications. No extensions needed. |
| `demo` | stock PostgreSQL 16 | A synthetic store to try Anchor on. Optional. |
| `bootstrap` | Python | Runs once, without network, to generate secrets. |

Only `api` publishes a port, on `127.0.0.1`. There is no web UI. `postgres` and `demo` sit on
internal networks; `api` alone has outbound access, which it needs to reach your model provider.

```sh
docker compose up -d --wait
docker compose ps -a
curl --fail http://127.0.0.1:8000/v1/health
```

`bootstrap` exits with code 0 and the other services become healthy. Health means the process is
alive. [Readiness](api.md#ontology) says whether an ontology is
published.

## Keys

`bootstrap` writes three private volumes. The API (UID 10001) mounts only its own, read-only, at
`/run/anchor`: `api_key`, `encryption_key` (Fernet), `db_password` and `demo_url`. Files are
owner-only. Host root and Docker administrators must be trusted.

Load the workspace key without printing it:

```sh
set +x
export ANCHOR_BASE_URL=http://127.0.0.1:8000
ANCHOR_API_KEY="$(docker compose exec -T api cat /run/anchor/api_key)" && export ANCHOR_API_KEY
```

### Rotate the workspace key

Drain requests, then, with the same project and environment as startup:

```sh
docker compose run --rm --no-deps bootstrap rotate-key &&
docker compose up -d --no-deps --force-recreate --wait api
```

The first command atomically replaces only `api_key`, without printing it. The running API
accepts the old key **until it is recreated**. Rotation does not change database passwords or
the encryption key, so stored sources and model keys stay readable.

### Externally managed secrets

Mount a read-only directory into `api` with a Compose override and point `ANCHOR_SECRETS_DIR` at
its container path. Provide `api_key`, `db_password` and `encryption_key`, readable by UID 10001.
Or supply `ANCHOR_API_KEY`, `ANCHOR_ENCRYPTION_KEY` and `DATABASE_URL` as environment variables,
as [Railway](railway.md) does.

## Models

Leave model variables unset to run without a model, or set server-wide defaults in `.env`:

```dotenv
ANCHOR_LLM_MODEL=<model id>
ANTHROPIC_API_KEY=...
```

```sh
docker compose up -d
```

Provider variables are visible to Docker administrators; avoid printing the resolved Compose
configuration (`docker compose config --quiet` validates without printing). Alternatively let
each workspace store its own key through the API, where it is encrypted at rest. Details and
data-sharing implications: [models](models.md).

## Your own database

1. Provision a [read-only role](sources.md#what-the-reader-role-must-look-like).
2. Allow its endpoint: `ANCHOR_ALLOWED_SOURCES=db.internal:5432`. The name must resolve from
   inside the `api` container; `localhost` there is not your host.
3. Give the container a route to it. Attach `api` to the right Docker network in a Compose
   override, or use the host gateway.
4. `docker compose up -d`, then `anchor connect`.

Never allow `postgres:5432`: that is Anchor's own database.

## A workspace without the demo

Use a separate Compose project, port and volume for each workspace:

```dotenv
# /secure/anchor-private.env
ANCHOR_HOST_PORT=18083
ANCHOR_METADATA_VOLUME=anchor-private-metadata
ANCHOR_DEMO_REPLICAS=0
ANCHOR_ALLOWED_SOURCES=
```

```sh
export COMPOSE_PROJECT_NAME=anchor-private
export COMPOSE_ENV_FILES=/secure/anchor-private.env
docker compose config --quiet
docker compose up -d --build --wait
```

Keep both exports for later commands, including rotation. Changing the volume name selects
different storage; it is not a migration.

## Scaling

- **Questions and searches** scale with API replicas. Each replica allows `ANCHOR_MAX_QUERIES`
  at a time and answers `429 busy` beyond that.
- **Builds** are jobs in PostgreSQL. Any number of workers can run: raise `ANCHOR_WORKERS`, or
  set it to `0` on the API and run `anchor-server worker` as its own service. One build runs per
  workspace at a time.
- A worker renews a lease while it builds. If it dies, the build is marked failed with
  *Build interrupted* after `ANCHOR_JOB_LEASE_SECONDS`, the previous publication stays live and
  nothing is retried automatically, so a provider is never billed twice without you asking.

## Persistence and recovery

`docker compose down` keeps all five named volumes. Keep the Compose project name stable.

For a backup, stop the stack and snapshot **both data volumes and all three secret volumes
together**. Encrypt backups and test restores. Restore the matching set before startup: changing
a password file does not rotate a database role, and losing the Fernet key makes stored source
credentials, model keys and documents unrecoverable.

If `bootstrap` reports incomplete or inconsistent secrets, restore; do not delete individual
files. `docker compose down -v` destroys all workspace data and keys.

## Upgrading

1. Back up the complete volume set.
2. Pull the new revision and read [MIGRATION.md](../MIGRATION.md) and the
   [changelog](../CHANGELOG.md).
3. `docker compose up -d --build --wait`. Schema migrations apply on startup.
4. Submit a fresh build when the release notes say the ontology format changed. Until then
   reads return `409 rebuild_required`, while `export` still returns the old document.

To roll back, restore the previous revision **and** its matching backup together.

## Shutdown

On SIGTERM the server stops accepting work, lets in-flight requests finish and gives a running
build `ANCHOR_SHUTDOWN_SECONDS` to stop cleanly. A build that does not finish in time is marked
interrupted on the next start.

## Logs

Apart from startup and shutdown lines the server logs nothing by default: no access log, no
request content. `ANCHOR_USAGE_LOGS=true` writes one JSON line per HTTP response
(`operation`, `request_id`, `http_status`, `time_to_headers_ms`) and per operation (`build`,
`search`, `ask` with `build_id`, `duration_ms` and `status`). Model requests and tokens are
recorded on each build (`usage`) and in each answer's `metadata`. Bodies, prompts, SQL, rows and
secrets are never logged. Nothing is sent to Backed.
