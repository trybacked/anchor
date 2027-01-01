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
  Anchor reads your database and the documents that explain it, and builds a searchable ontology of<br />
  business terms, relationships, metrics and rules. Bring your own OpenAI or Claude key, pick the model,<br />
  and every agent gets the same definitions, each traced to the column or the page it came from.
</p>

<p align="center">
  <a href="docs/typescript.md"><img src="https://img.shields.io/badge/TypeScript-3178C6?style=for-the-badge&amp;logo=typescript&amp;logoColor=white" alt="TypeScript SDK" /></a>
  <a href="docs/python.md"><img src="https://img.shields.io/badge/Python-3776AB?style=for-the-badge&amp;logo=python&amp;logoColor=white" alt="Python SDK" /></a>
  <a href="docs/mcp.md"><img src="https://img.shields.io/badge/MCP-stdio-000000?style=for-the-badge&amp;logo=modelcontextprotocol&amp;logoColor=white" alt="MCP over stdio" /></a>
  <a href="docs/api.md"><img src="https://img.shields.io/badge/REST_API-v1-1B4D3E?style=for-the-badge&amp;logo=openapiinitiative&amp;logoColor=white" alt="REST API v1" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-blue?style=for-the-badge" alt="License: Apache 2.0" /></a>
</p>

<p align="center">
  <a href="docs/quickstart.md"><strong>Quickstart</strong></a> · <a href="docs/README.md">Documentation</a> · <a href="examples/README.md">Examples</a> · <a href="docs/models.md">Models</a> · <a href="docs/cloud.md">Anchor Cloud (Coming Soon)</a>
</p>

## What it does

```mermaid
flowchart LR
    db[(Database)] --> engine
    docs[PDF · Word · Excel<br/>PowerPoint · Markdown] --> engine
    key[Your OpenAI or Claude key<br/>and the model you choose] -.-> engine
    engine[Anchor engine] --> ontology[Ontology<br/>terms · relationships<br/>metrics · rules]
    ontology --> agents[Agents and apps<br/>SDK · REST · MCP · CLI]
```

Does *net revenue* exclude pending orders and subtract refunds? The schema does not say, but the
finance policy does. Anchor reads both. It links each business definition to the tables and
columns behind it, keeps the sentence and page that prove it, writes SQL for the metrics and
checks that SQL against your database before publishing. Every agent then consults one answer.

| | |
| --- | --- |
| **Any model** | Connect an OpenAI or Anthropic key, or any OpenAI-compatible endpoint, and choose the model per workspace. [How models are used](docs/models.md). |
| **Databases and documents** | PostgreSQL sources, plus PDF, Word, PowerPoint, Excel, HTML, Markdown and text. Build from either or both. [Documents](docs/documents.md). |
| **Grounded** | Every definition taken from a document carries a verbatim quote. Quotes that are not in the document are dropped, not published. |
| **Verified metrics** | Proposed SQL must pass a read-only gate and compile against the source. SQL that fails is never published; a documented metric then keeps its formula only. |
| **Works without a model** | No key? The deterministic mode still catalogs the schema, confirms joins on data and lifts glossaries out of documents. |
| **Yours** | Self-hosted, Apache-2.0. Keys are encrypted at rest and never returned. Data values can be kept out of prompts entirely. |

## Does it help?

We tested it instead of assuming it: 2,656 graded answers from agents on eight companies in eight
sectors, with rules written down before each round.

- Agents that do not know the business answer 42% of its questions. With Anchor 96%, and 97% in a
  group of eight companies with 338 documents.
- **Anchor is not more accurate than a complete, well-structured prompt. It equals it**, without
  anybody writing, choosing or updating that prompt for every agent.
- It pays off with many documents, several agents or teams, and departments that use the same word
  for different things. For one small company with a few pages of documentation, put them in the
  prompt. Agents that can open and search every file are as accurate without it.

[When it helps, when it does not, and how to repeat the test](benchmarks/README.md).

## Quickstart

Start one workspace with a synthetic store to try it on. You need Docker and
[uv](https://docs.astral.sh/uv/).

```sh
docker compose up -d --wait

export ANCHOR_BASE_URL=http://127.0.0.1:8000
export ANCHOR_API_KEY="$(docker compose exec -T api cat /run/anchor/api_key)"
export DATABASE_URL="$(docker compose exec -T api cat /run/anchor/demo_url)"
```

Install the `anchor` command, register the database named by `DATABASE_URL` and add the document
that explains it:

```sh
uv tool install ./packages/python
anchor connect
anchor upload examples/store/policy.pdf
```

List the models your key can use, choose one and build. For OpenAI export `OPENAI_API_KEY` and
pass `--provider openai`. The key is checked with the provider, stored encrypted on your server
and never printed.

```sh
export ANTHROPIC_API_KEY=...
anchor models available --provider anthropic
anchor models set --model <model id>
anchor build --wait --timeout 1800
anchor ask "What is net revenue for completed orders after refunds?"
```

No key yet? `anchor build --mode deterministic --wait` builds from the schema and the document's
glossary alone. The [quickstart](docs/quickstart.md) walks through each step, and
[`examples/local_engine.py`](examples/local_engine.py) runs the engine with no server at all.

## Use it from code

```python
import os
from anchor import Anchor

with Anchor() as anchor:
    sources = anchor.sources().items
    source = sources[0] if sources else anchor.connect(os.environ["DATABASE_URL"])
    build = anchor.build(source.id).wait()
    if build.status != "ready":
        raise RuntimeError(build.error or build.status)
    print(anchor.ask("Which customers generate the most revenue?").answer)
```

```ts
import Anchor from "@trybacked/anchor";

const anchor = new Anchor();
const source = await anchor.connect({ url: process.env.DATABASE_URL! });
await anchor.upload("finance/revenue-policy.pdf");

const build = await anchor.build({ sourceId: source.id }).wait();
if (build.status !== "ready") throw new Error(build.error ?? build.status);

const { answer } = await anchor.ask("Which customers generate the most revenue?");
console.log(answer);
```

Both SDKs speak the same [REST API](docs/api.md). Agents in Cursor or Claude Desktop reach the
ontology through three read-only [MCP tools](docs/mcp.md): the whole of it, what matters for one
question, or an answer with its terms, SQL and rows.

## What gets built

```yaml
metrics:
- id: net_revenue
  name: Net revenue
  term: payment
  formula: amount paid on completed orders minus amount refunded
  sql: SELECT SUM(p.amount - COALESCE(r.amount, 0)) AS value FROM public.orders AS o JOIN ...
  verified: true          # compiled against the source before publishing
  evidence:
  - source: doc.policy
    quote: Net revenue is defined as the amount paid on completed orders minus the amount refunded.
    page: 1
```

The ontology is one YAML document in an open format, [`anchor.ontology/v1`](docs/ontology-format.md).
Each publication is immutable and identified by its SHA-256, so you can export it, review it in a
pull request and [diff two versions](docs/typescript.md#compare-two-exports) in CI.

## Repository

```
packages/engine       anchor-engine   The engine: ontology model, model providers, documents,
                                      sources, build pipeline, retrieval and answers. A library and CLI.
apps/server           anchor-server   REST API and build worker on PostgreSQL. Multi-tenant capable.
packages/python       trybacked-anchor  Python SDK and the `anchor` CLI.
packages/typescript   @trybacked/anchor Node.js SDK, offline snapshots and `anchor-diff`.
packages/mcp          anchor-mcp      Read-only MCP server for agents.
deploy/               Compose bootstrap. The stack itself is compose.yaml and Dockerfile.
examples/             A synthetic store, its revenue policy and runnable scripts.
benchmarks/           When agents answer better with Anchor: data, evidence and the tools to repeat it.
docs/                 Guides, reference and the OpenAPI contract.
tests/                One tree: engine, server, sdk and end-to-end.
```

[Architecture](docs/architecture.md) explains how the pieces fit and why.

## Status

`1.0.0-rc.2`. The engine, server, SDKs and CLI are covered by an automated suite that runs against
scripted models, mocked provider APIs and a real PostgreSQL. Requests to the live OpenAI and
Anthropic APIs are implemented from their current documentation but are **not** exercised by that
suite: run the [acceptance checks](docs/acceptance.md) with your own key before relying on a
model in production. Packages are installed from this repository; they are not published to
PyPI or npm yet.

## Deployment options

| | [Self-hosted](docs/self-hosting.md) | [Anchor Cloud](docs/cloud.md) (Coming Soon) |
| --- | --- | --- |
| Infrastructure | Your own: Docker Compose, Railway or any container host | Managed |
| Models | Your key, your choice of model | Managed |
| SDKs, REST, MCP | Yes | Yes |
| Updates | Manual | Managed |

## Documentation

[Index](docs/README.md) · [Concepts](docs/concepts.md) · [Models](docs/models.md) ·
[Documents](docs/documents.md) · [Sources](docs/sources.md) · [API](docs/api.md) ·
[Configuration](docs/configuration.md) · [Security](docs/security.md) ·
[Upgrading from rc.1](MIGRATION.md)

## Contributing

Start with the [development guide](CONTRIBUTING.md). Include a test for behavior changes and
update the SDK examples they touch. Report vulnerabilities [privately](SECURITY.md).

## License and acknowledgements

© 2026 [Backed](https://backed.app). Licensed under [Apache-2.0](LICENSE).

Earlier release candidates embedded [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology).
This release replaces it with Anchor's own engine and contains no NVIDIA code. The idea of
compiling a database into an ontology owes a debt to that project; no affiliation or endorsement
is implied. See [NOTICE](NOTICE).
