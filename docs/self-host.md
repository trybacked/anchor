# Self-host one trusted Anchor workspace

Use Docker Engine with Linux containers, BuildKit and current Docker Compose.
From the repository root, with port 8000 free:

```sh
docker compose up -d
docker compose ps -a
curl --fail http://127.0.0.1:8000/v1/health
```

The first build downloads the [pinned engine and dependencies](engine-install.md).
No `.env`, provider key or GPU is needed. `bootstrap` should exit with code 0;
wait for `postgres`, `demo` and `api` to become healthy. Health is not
[ontology readiness](protocol.md). There is no web UI. Only the API publishes
a port, on IPv4 loopback. Keep it local; don't expose it to untrusted users.

## Access

Retrieve the bearer token in a private terminal:

```sh
docker compose exec -T api cat /run/anchor/api_key
```

To capture both secrets without printing them in a POSIX shell, disable shell
tracing and use:

```sh
export ANCHOR_BASE_URL=http://127.0.0.1:8000
export ANCHOR_API_KEY="$(docker compose exec -T api cat /run/anchor/api_key)"
DEMO_URL="$(docker compose exec -T api cat /run/anchor/demo_url)"
```

Use `DEMO_URL` as the secret `url` field when registering the
[synthetic source](../examples/README.md). `demo:5432` resolves inside Compose,
not on the host. Never log the URL or pass it as a command-line argument.
Set `ANCHOR_ALLOWED_SOURCES` to a comma-separated list of trusted endpoints;
an explicitly empty value denies all. Follow [source restrictions](sources.md).
Never allow `postgres:5432`: that is the privileged control and engine cluster.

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
