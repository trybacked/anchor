# Live acceptance checks

From the repository root, use Python 3.11+, the [local SDK](python.md), and a
local Linux-container Docker daemon with BuildKit and current Compose v2.
Leave `127.0.0.1:8000` free. The first build downloads images and dependencies.

```sh
uv run --no-project --with ./packages/python python tests/acceptance.py
uv run --no-project --with ./packages/python python tests/acceptance.py --startup
```

The first command skips without contacting Docker. The second builds and
starts a new UUID-named project with fresh volumes. It disables models,
clears provider settings and ignores Compose `.env` files. Startup has a
30-minute overall bound including a 240-second Compose health wait. The
test compares the running OpenAPI contract and version to the checked-in
artifact. It checks anonymous health, rejection of missing and invalid tokens,
authenticated unpublished readiness, an empty workspace and registration,
lookup and listing of the [demo source](../examples/README.md). It exercises
the CLI and, if built, the TypeScript quickstart (Node 22.24+, run `pnpm build`
in `packages/typescript` beforehand). It checks
that a build is rejected when providers are disabled, runs the reference SQL,
then executes real NVIDIA migrations, catalog discovery, five foreign-key
checks and scoped export in a disposable engine database. It removes the
test registration afterwards. This is not a semantic compilation test.

## Optional real inference

Only use this mode with **verified non-billable, self-hosted inference**.
The extra flag confirms that you checked the services, including any upstream
routing. Private addresses alone cannot guarantee zero charges. Use an
environment with outbound access restricted to those services for inference.
Do not use paid keys, hosted fallbacks, mocks or production data.

Supply all twelve settings through a protected process environment. For each
role `REASONING`, `NON_REASONING`, `EMBED` and `RERANK`, set
`ACCEPTANCE_<ROLE>_ENDPOINT`, `ACCEPTANCE_<ROLE>_MODEL` and
`ACCEPTANCE_<ROLE>_API_KEY`. Use nonempty values and the
[engine's role-specific URL formats](engine-install.md#configure-inference-at-runtime).
Endpoints must use HTTP or HTTPS with `host.docker.internal` or a literal
RFC 1918 IPv4 address reachable from the API container. Ordinary provider
variables and shared defaults are not used.

```sh
uv run --no-project --with ./packages/python python tests/acceptance.py --startup --non-billable-e2e
```

This repeats startup, runs `examples/reference.sql` through `psql` as
`anchor_reader` inside `demo`, waits up to two hours for a ready build,
checks publication, generated terms, relationships and semantic search,
then asks for net revenue on completed orders after refunds. A single
numeric cell must equal the SQL result exactly (currently `140.00`).
Only when rows are absent may the entire answer be a decimal number.
The SDK verifies the export checksum header; the test also compares the
exported bytes' SHA-256 to the published build digest.

## Retained resources and diagnostics

The runner captures credentials via `docker compose exec -T api cat` from
`/run/anchor/api_key` and `/run/anchor/demo_url` without printing them.
It reports stages and short Compose hints (for example BuildKit or registry
rate limits), not full command output or tracebacks. Exit codes:
0 passed or skipped, 1 failed, 2 invalid invocation.

On success or failure it attempts to stop only the printed project. It never
removes containers, networks or volumes. Each run retains data and secrets,
including provider settings in stopped container metadata. Use a trusted
Docker host. After interruption or failure, substitute the printed name
below to check status and stop any remaining services:

```sh
docker compose -f docker-compose.yml -p PROJECT_NAME ps -a
docker compose -f docker-compose.yml -p PROJECT_NAME stop
```
