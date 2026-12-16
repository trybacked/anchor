# Self-host one trusted Anchor workspace

For a guided setup with TypeScript, [start with the local quickstart](local-quickstart.md). It includes PowerShell and Bash commands, local SDK installation and a sample database. This guide covers operating the server independently of Anchor Cloud.

For Railway (single API container, env-based config), see [railway.md](railway.md).

Use Docker Engine with Linux containers, BuildKit and current Docker Compose.
From the repository root, with port 8000 free:

```sh
docker compose up -d --wait
docker compose ps -a
curl --fail http://127.0.0.1:8000/v1/health
```

The first build downloads the [pinned engine and dependencies](engine-install.md).
No `.env`, provider key or GPU is needed. `bootstrap` should exit with code 0;
wait for `postgres`, `demo` and `api` to become healthy. Health is not
[ontology readiness](protocol.md). There is no web UI. Only the API publishes
a port, on IPv4 loopback. Keep it local; don't expose it to untrusted users.

## Access

Capture the mounted credentials in a private POSIX shell without printing
them. Do not use shell tracing or include secrets in command arguments.

```sh
set +x
export ANCHOR_BASE_URL=http://127.0.0.1:8000
ANCHOR_API_KEY="$(docker compose exec -T api cat /run/anchor/api_key)" && export ANCHOR_API_KEY
DEMO_URL="$(docker compose exec -T api cat /run/anchor/demo_url)"
```

Use `DEMO_URL` as the secret `url` field when registering the
[synthetic source](../examples/README.md). `demo:5432` resolves inside Compose,
not on the host. Never log the URL or pass it as a command-line argument.
Set `ANCHOR_ALLOWED_SOURCES` to a comma-separated list of trusted endpoints;
an explicitly empty value denies all. Follow [source restrictions](sources.md).
Never allow `postgres:5432`: that is the privileged control and engine cluster.

## Rotate the workspace key

For bootstrap-managed installations, drain requests, then run these commands
with the same project and environment as startup. Do not run concurrent rotations.

```sh
docker compose run --rm --no-deps bootstrap rotate-key &&
docker compose up -d --no-deps --force-recreate --wait api
```

The first command atomically replaces only `api_key` without printing it.
The running API still accepts the old key **until recreated**. If recreation
fails, stop `api` and retry the second command before resuming traffic.
Refresh client credentials using the capture command above and update any
gateway secret mount. A file bind mount may need remounting after replacement.
New keys use `anchor_local_` plus 43 URL-safe characters. Startup preserves
legacy `anchor_` keys with 43 characters, even when their random suffix starts
with `local_`. Rotation does not change database passwords or encryption keys.

## Private runtime without a demo

Use a separate Compose project, host port and metadata volume for each trusted
workspace. For example, place the following non-secret settings in
`/secure/anchor-private.env`:

```dotenv
ANCHOR_HOST_PORT=18083
ANCHOR_METADATA_VOLUME=anchor-private-metadata
ANCHOR_DEMO_REPLICAS=0
ANCHOR_ALLOWED_SOURCES=
ANCHOR_MODELS_ENABLED=false
ANCHOR_SECRETS_DIR=/run/anchor
ANCHOR_BUILD_TIMEOUT_SECONDS=7200
ANCHOR_QUERY_TIMEOUT_SECONDS=900
ANCHOR_MAX_QUERIES=2
ANCHOR_USAGE_LOGS=false
ANCHOR_SHUTDOWN_SECONDS=15
```

```sh
export COMPOSE_PROJECT_NAME=anchor-private
export COMPOSE_ENV_FILES=/secure/anchor-private.env
docker compose config --quiet
docker compose up -d --build --wait
curl --fail http://127.0.0.1:18083/v1/health
```

Keep both exports for subsequent commands, including rotation. Use
`ANCHOR_BASE_URL=http://127.0.0.1:18083` for a gateway on the host and
capture only `api_key`. Never share the entire API secret volume with the
gateway. No synthetic database runs; Compose may still create empty storage
and bootstrap prepares demo credentials so it can be enabled later. Set the
allowlist explicitly before registering a real source. The engine runs inside
the API container; neither PostgreSQL nor an engine listener is published.
Loopback does not isolate untrusted local users or prevent outbound traffic.

The default host port is `8000`, the metadata and engine data volume defaults
to `<project>_postgres_data`, and the demo defaults to one replica. Changing
the volume name selects different storage, not a migration. The limits above
are the defaults: build and query deadlines, concurrent query count, usage
logging and shutdown timeout. Keep the host port unique and leave the bind
address fixed at loopback.

Workspace credentials are files, not raw environment values. For externally
managed credentials, mount a read-only directory into `api` using a Compose
override and set `ANCHOR_SECRETS_DIR` to its **container** path. Supply
`api_key`, `db_password` and `encryption_key` readable by UID 10001. Use the
matching PostgreSQL password and existing Fernet key; changing the path alone
does not provision a mount or change PostgreSQL. Rotate externally managed
keys in the secret manager, then recreate `api`, not via bootstrap.

## Enable inference deliberately

`ANCHOR_MODELS_ENABLED` defaults to `false`. Enabling model operations can
incur charges and send schema, sample data and questions to providers. Review
data policy, endpoints and spending limits first. For NVIDIA Integrate, set
`ANCHOR_MODELS_ENABLED=true` and `DEFAULT_MODELS_API_KEY` to your `nvapi-` key
in a protected environment file **outside the repository**. Start from
[.env.example](../.env.example). Leave other model settings blank for the
pinned role-specific defaults. `sk-` selects NVIDIA Inference API, not OpenAI.
For custom providers configure the [four role triplets](engine-install.md#configure-inference-at-runtime).

```sh
docker compose --env-file /secure/anchor.env up -d
```

Use the same file on future updates. Shell variables override file settings.
Provider variables are visible to Docker administrators; avoid printing
resolved Compose configuration. Use `docker compose config --quiet` to validate.
To disable inference remove provider credentials, set the flag to `false` and
reapply with `up -d`. A restart alone does not update environment variables.

## Persistence and recovery

See [troubleshooting](troubleshooting.md) before resetting or replacing volumes.
`postgres` hosts `anchor` as user `anchor` plus private build databases.
`demo` is a separate PostgreSQL 16 cluster seeded only on first initialization.
Its administrator password is never mounted into the API. The bootstrap writes
three separate secret volumes. UID 10001 gets only `api_key`, `db_password`,
`encryption_key` (Fernet) and `demo_url`, mounted read-only at `/run/anchor`.
Files are owner-only; host root and Docker administrators must be trusted.

`docker compose down` preserves all five named volumes. Keep the Compose project
name stable. For a cold backup, stop the stack and securely snapshot both data
volumes and all three secret volumes together. Encrypt backups and test restores.
Restore the matching set before startup; changing password files does not rotate
database roles and losing the Fernet key makes encrypted sources unrecoverable.
If bootstrap reports incomplete or inconsistent secrets, restore rather than
deleting individual files. `docker compose down -v` destroys all workspace
data and keys; use it only to reset a disposable installation.
