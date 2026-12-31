# Quickstart

Run one Anchor workspace on your machine, build an ontology from a sample database and a PDF
with the model you choose, and ask a question. About ten minutes.

You need Docker with Compose, and [uv](https://docs.astral.sh/uv/) to install the command line.
A provider key is optional: without one, step 4 builds deterministically.

## 1. Start the stack

From the repository root, with port 8000 free:

```sh
docker compose up -d --wait
curl --fail http://127.0.0.1:8000/v1/health
```

This starts the API with its build worker, Anchor's own PostgreSQL and a small synthetic
[store](../examples/README.md). A one-shot `bootstrap` container generates the workspace key,
the encryption key and the database passwords into private volumes. No `.env` file is needed.

## 2. Load the workspace key

Load the key and the demo database URL into a private shell without printing them. The key
administers the workspace: never put it in a browser or a command-line argument.

**Bash or Zsh**

```sh
set +x
export ANCHOR_BASE_URL=http://127.0.0.1:8000
export ANCHOR_API_KEY="$(docker compose exec -T api cat /run/anchor/api_key)"
export DATABASE_URL="$(docker compose exec -T api cat /run/anchor/demo_url)"
```

**PowerShell**

```powershell
$env:ANCHOR_BASE_URL = "http://127.0.0.1:8000"
$env:ANCHOR_API_KEY = docker compose exec -T api cat /run/anchor/api_key
$env:DATABASE_URL = docker compose exec -T api cat /run/anchor/demo_url
```

Install the command line and check access:

```sh
uv tool install ./packages/python
anchor doctor
```

## 3. Connect a database and add a document

```sh
anchor connect
anchor upload examples/store/policy.pdf
```

The PDF is the finance policy that explains the data. `connect` registers `DATABASE_URL` and
verifies that the role is a locked-down reader before accepting it; see
[sources](sources.md). `upload` parses the file immediately, so an unreadable document is
rejected now and not in the middle of a build. Remove `DATABASE_URL` from your shell afterwards.

## 4. Choose a model and build

Anchor uses the provider key **you** supply and the model **you** pick. List what the key can use,
then choose. For OpenAI export `OPENAI_API_KEY` and pass `--provider openai`.

```sh
export ANTHROPIC_API_KEY=...
anchor models available --provider anthropic
anchor models set --model <model id>
```

`models set` checks the key and the model id with the provider, then stores them encrypted
on your server. The key is never returned by the API and never printed. Model requests cost
money and send schema, sample values, document text and questions to the provider: read
[what is sent](models.md#what-is-sent-to-the-provider) first.

```sh
anchor build --wait --timeout 1800
```

The timeout is how long the command waits, in seconds. If it expires the build goes on: check it
with `anchor status BUILD_ID`.

No key? Build without a model instead:

```sh
anchor build --mode deterministic --wait
```

The deterministic build catalogs the schema, confirms joins against the data and takes glossary
definitions from the document. It cannot write SQL for metrics or answer questions.

## 5. Use the ontology

```sh
anchor terms
anchor metrics
anchor search "revenue"
anchor ask "What is net revenue for completed orders after refunds?" --show-sql
anchor export ontology.yaml
```

The expected answer is **140.00**: [`reference.sql`](../examples/store/reference.sql) computes it
by hand. `metrics` shows the SQL Anchor wrote for *net revenue*, marked `verified` because it
compiled against the database, next to the sentence of the policy that defines it.

## Next

- Use it from code: [Python](python.md), [TypeScript](typescript.md), [REST](api.md).
- Give agents access: [MCP](mcp.md).
- Connect your own database: [sources](sources.md). Add your own documents: [documents](documents.md).
- Stop with `docker compose stop`; data and keys survive. See [self-hosting](self-hosting.md)
  for rotation, backups and upgrades, and [troubleshooting](troubleshooting.md) if a step fails.
