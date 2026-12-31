# Acceptance checks

The automated suite proves Anchor's logic against scripted models, mocked provider APIs and a
real PostgreSQL. It deliberately makes no billable calls. Two things therefore need a check with
real services before you rely on them: **your model provider** and **the container stack**.

## What the automated suite covers

The Python suites cover the engine, server, SDK, CLI, MCP and examples:

```sh
uv run pytest -q
```

The TypeScript suites cover the SDK, the diff tool and the packed tarball:

```sh
cd packages/typescript && pnpm install --frozen-lockfile && pnpm test && pnpm smoke
```

- Engine: document parsing for every format, grounding, schema inference, the SQL gate, metric
  verification and repair, search, answers, the YAML format.
- Providers: the exact requests sent to OpenAI and Anthropic, structured-output handling,
  retries, error mapping and model listing, against mock transports and a fake provider over
  real HTTP.
- Server: every route against a real PostgreSQL, migrations from an rc.1 database, encryption
  at rest, worker leases and crash recovery, multi-tenant isolation with row-level security.
- SDKs: identical requests from Python and TypeScript, and every code sample tagged `python` in
  the README, `docs/python.md`, `docs/cloud.md` and the package README, run as written.

## Check a real provider

This sends the synthetic store's schema, example values and policy document to your provider,
and costs a small amount: about a dozen requests. It uses only the engine: no server and no
Docker. For OpenAI export `OPENAI_API_KEY` and pass `--provider openai`.

```sh
export ANTHROPIC_API_KEY=...
uv run anchor-engine models --provider anthropic
export ANCHOR_LLM_MODEL=<model id>
uv run python tests/acceptance.py --live
```

Without `--live` the script only prints what it would do. With it, the script builds an ontology
from the [sample store](../examples/README.md) and its policy PDF, then checks that:

1. the key and the model id are accepted, and the provider can list models;
2. the build ran in `llm` mode and every term has a written description;
3. definitions taken from the PDF carry verified evidence;
4. at least one metric has SQL that compiled against the database;
5. the answer to *What is net revenue for completed orders after refunds?* contains **140**,
   the value [`reference.sql`](../examples/store/reference.sql) computes by hand.

A failure prints which check failed and the safe error. Step 5 depends on the model's reasoning:
a weak model can fail it while Anchor works as designed.

Add `ANCHOR_EMBEDDING_MODEL` to include semantic search in the build.

## Check the container stack

Requires Docker with Compose. Nothing here needs a provider. `anchor` below is
`uv run anchor` unless you installed the command.

```sh
docker compose config --quiet
docker compose up -d --build --wait
export ANCHOR_BASE_URL=http://127.0.0.1:8000
export ANCHOR_API_KEY="$(docker compose exec -T api cat /run/anchor/api_key)"
export DATABASE_URL="$(docker compose exec -T api cat /run/anchor/demo_url)"

anchor doctor
anchor connect && anchor upload examples/store/policy.pdf
anchor build --mode deterministic --wait
anchor terms --limit 3
anchor export /tmp/ontology.yaml
```

`doctor` reports `authenticated: true` and `ready: false`. The build ends `ready` in
`deterministic` mode. `terms` counts six, one per table. `export` verifies the checksum before it
writes the file. `docker compose down -v` then destroys this disposable workspace.

Then repeat the build with a model configured (`anchor models set`, `anchor build --wait`) and
ask the net-revenue question.

## Status of this release

`1.0.0-rc.2` was developed and tested without access to provider keys or a container runtime.
The automated suite passes; **neither of the two checks above has been run by the authors of
this release**. Run them in your environment and treat any failure as a bug to report.
