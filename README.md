<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-white.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/logo-black.png" />
    <img src="docs/assets/logo-black.png" alt="Anchor" width="420" />
  </picture>
</p>

<p align="center">
  <strong>The open-source ontology layer for AI agents.</strong><br />
  Give your agents a shared understanding of your business.
</p>

<p align="center">
  <a href="docs/typescript.md"><img src="https://img.shields.io/badge/TypeScript-3178C6?style=for-the-badge&amp;logo=typescript&amp;logoColor=white" alt="TypeScript SDK" /></a>
  <a href="docs/python.md"><img src="https://img.shields.io/badge/Python-3776AB?style=for-the-badge&amp;logo=python&amp;logoColor=white" alt="Python SDK" /></a>
  <a href="docs/mcp.md"><img src="https://img.shields.io/badge/MCP-stdio-000000?style=for-the-badge&amp;logo=modelcontextprotocol&amp;logoColor=white" alt="MCP over stdio" /></a>
  <a href="docs/protocol.md"><img src="https://img.shields.io/badge/REST_API-v1-1B4D3E?style=for-the-badge&amp;logo=openapiinitiative&amp;logoColor=white" alt="REST API v1" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-blue?style=for-the-badge" alt="License: Apache 2.0" /></a>
</p>

<p align="center">
  <a href="#quickstart">Quickstart</a> · <a href="docs/self-host.md">Self-hosting</a> · <a href="docs/architecture.md">Architecture</a> · <a href="examples/README.md">Examples</a>
</p>

When an agent asks for *net revenue*, which orders count? Where are refunds recorded? Anchor turns tables, columns and relationships into a searchable model of business concepts. Your agents can inspect the same definitions and query the underlying data without carrying a copy of the database schema in every prompt.

```ts
import Anchor from "@trybacked/anchor";

const anchor = new Anchor();

// Once, when you set up a workspace.
const source = await anchor.connect({ url: process.env.DATABASE_URL! });
const build = await anchor.build({ sourceId: source.id }).wait();
if (build.status !== "ready") throw new Error(build.error ?? build.status);

// Whenever your agent needs an answer.
const { answer } = await anchor.ask("Which customers generate the most revenue?");
console.log(answer);
```

`new Anchor()` reads `ANCHOR_API_KEY` and `ANCHOR_BASE_URL` from the environment. The key belongs to your Anchor installation. **You do not need a separate NVIDIA server, NVIDIA UI or Python installation to use the TypeScript SDK.**

> **Pre-release:** One trusted workspace and one read-only PostgreSQL source per installation. Docker startup, source registration and native catalog discovery have been tested. Model-backed compilation, semantic search and answers still need end-to-end verification.

## Quickstart

Start with the included [store database](examples/README.md). It contains customers, products, orders, order items, payments and refunds. **Steps 1 and 2 need no AI provider.** Step 3 enables inference.

### 1. Start Anchor

From this checkout, use Docker Compose with Linux containers, Node.js 22.24+ and pnpm 9.15.4. Keep port `8000` free. The first run downloads the engine and builds the API image.

```sh
docker compose up -d --wait
cd packages/typescript
pnpm install --frozen-lockfile --ignore-scripts
pnpm build
cd ../..
```

The SDK is built locally. For a separate Node.js app, [install the local tarball](docs/typescript.md). The legacy npm release does not implement this API.

### 2. Connect the demo database

Choose your shell. These commands load the generated workspace key and demo reader URL without printing them. Keep shell tracing off and use server-side code only.

**PowerShell**

```powershell
$env:ANCHOR_BASE_URL = "http://127.0.0.1:8000"
$env:ANCHOR_API_KEY = docker compose exec -T api cat /run/anchor/api_key
$env:DATABASE_URL = docker compose exec -T api cat /run/anchor/demo_url
```

**Bash / Zsh**

```sh
export ANCHOR_BASE_URL=http://127.0.0.1:8000
export ANCHOR_API_KEY="$(docker compose exec -T api cat /run/anchor/api_key)"
export DATABASE_URL="$(docker compose exec -T api cat /run/anchor/demo_url)"
```

Run the [TypeScript quickstart](packages/typescript/examples/quickstart.ts) from the repository root:

```sh
node --experimental-strip-types packages/typescript/examples/quickstart.ts
```

On a fresh installation you should see `Connected: anchor_demo`. The database is registered, but no ontology has been published yet. Running the example again reuses the existing source.

To start with your own data instead, first configure the [PostgreSQL allowlist and reader privileges](docs/sources.md). Use your own `DATABASE_URL` instead of the demo URL.

### 3. Build the ontology

Configure chat, embedding and reranking models using [the provider guide](docs/engine-install.md#configure-inference-at-runtime) and [`.env.example`](.env.example). Set `ANCHOR_MODELS_ENABLED=true` in your private `.env` and run `docker compose up -d --wait` again. Model requests can incur costs and send schema, sample data and questions to your provider.

In your TypeScript application, reuse the source from step 2. Run this when you want a new model, **not on every question**.

```ts
import Anchor from "@trybacked/anchor";

const anchor = new Anchor();
const [source] = (await anchor.sources()).items;
if (!source) throw new Error("Connect a PostgreSQL source first.");

const job = await anchor.build({ sourceId: source.id });
console.log("Build started:", job.id);

const build = await job.wait({ timeoutMs: 1_800_000 });
if (build.status !== "ready") throw new Error(build.error ?? build.status);
```

Anchor discovers the schema, generates terms and relationships, then validates the model before publishing it. A failed rebuild leaves the previous version available. If your wait times out, check `await anchor.status(job.id)` instead of starting another build.

## Inside your agent

After publication, the agent only needs the Anchor URL and API key. It does not need the database password.

```ts
import Anchor from "@trybacked/anchor";

const anchor = new Anchor();
const { items } = await anchor.search("refunds");
const [term] = items;
if (term) console.log((await anchor.get(term.id)).description);

const { answer, sql, rows } = await anchor.ask(
  "What is net revenue for completed orders after refunds?"
);
console.log(answer);
```

The demo's [reference SQL](examples/reference.sql) gives **€140**: €170 in completed payments minus €30 in refunds. Inspect `sql` and `rows` to check the answer. Keep sensitive results out of logs.

Use `anchor.stream(question)` for progress and the final answer, `anchor.relationships()` to explore connections, or `anchor.export()` to save the native model. YAML is an export format, not something you need to write.

## Other ways to use Anchor

<details>
<summary>Python SDK</summary>

Install the [local Python package](docs/python.md). This example assumes a fresh workspace with models enabled.

```python
import os
from anchor import Anchor

with Anchor() as anchor:
    source = anchor.connect(url=os.environ["DATABASE_URL"])
    job = anchor.build(source_id=source.id)
    build = job.wait(timeout=1800)
    if build.status != "ready":
        raise RuntimeError(build.error or build.status)
    print(anchor.ask("Which customers generate the most revenue?").answer)
```

</details>

- **[MCP](docs/mcp.md)** · Connect an agent to `anchor-mcp` over stdio for five read-only tools. No database credentials in the agent config.
- **[REST](docs/protocol.md)** · Use the same API from any language. [OpenAPI JSON](http://127.0.0.1:8000/openapi.json) and [interactive reference](http://127.0.0.1:8000/docs) are available locally.
- **[CLI](docs/python.md#cli)** · Manage sources and builds, inspect terms and ask questions from your terminal.

## How it runs

Docker Compose starts the Anchor API, a private PostgreSQL/pgvector store and a separate demo database. The API runs durable jobs and embeds [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology/tree/48dd4938aacaa8d8a80b87399cb5247abed94058) in private Python processes. Your application talks only to Anchor. The model provider is configured on the server, not in the SDK.

The workspace key grants administrative access. Keep it out of browsers and untrusted clients. The API binds to `127.0.0.1:8000` by default. Run `docker compose stop` to stop the stack without deleting your data.

[Architecture](docs/architecture.md) · [Self-hosting and backups](docs/self-host.md) · [Migration](MIGRATION.md)

## Development

In `packages/typescript`, run `pnpm lint`, `pnpm typecheck`, `pnpm test` and `pnpm smoke`. `pnpm demo` runs an offline comparison of two synthetic metric definitions. It does not generate an ontology.

For backend development, use a Python 3.12 virtual environment from the repository root:

```sh
uv pip install -r apps/api/requirements.txt ./packages/python ./packages/mcp pytest pgserver ruff
ruff check apps engine tests
python -m pytest -q tests
```

[Docker acceptance tests](docs/acceptance.md) · [Verification status](IMPLEMENTATION.md)

## License

Copyright 2026 Backed. [Apache-2.0](LICENSE). [Acknowledgements and notices](NOTICE). NVIDIA Auto Ontology is an independent upstream project. No NVIDIA affiliation or endorsement is implied.
