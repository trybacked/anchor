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
  Anchor turns your database into a searchable ontology of business concepts, relationships and metrics.<br />
  Connect your data once and give every AI agent a consistent understanding of how your business works.
</p>

<p align="center">
  <a href="docs/typescript.md"><img src="https://img.shields.io/badge/TypeScript-3178C6?style=for-the-badge&amp;logo=typescript&amp;logoColor=white" alt="TypeScript SDK" /></a>
  <a href="docs/python.md"><img src="https://img.shields.io/badge/Python-3776AB?style=for-the-badge&amp;logo=python&amp;logoColor=white" alt="Python SDK" /></a>
  <a href="docs/mcp.md"><img src="https://img.shields.io/badge/MCP-stdio-000000?style=for-the-badge&amp;logo=modelcontextprotocol&amp;logoColor=white" alt="MCP over stdio" /></a>
  <a href="docs/api-reference.md"><img src="https://img.shields.io/badge/REST_API-v1-1B4D3E?style=for-the-badge&amp;logo=openapiinitiative&amp;logoColor=white" alt="REST API v1" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-blue?style=for-the-badge" alt="License: Apache 2.0" /></a>
</p>

<p align="center">
  <a href="docs/cloud.md"><strong>Anchor Cloud (Coming Soon)</strong></a> · <a href="docs/README.md">Documentation</a> · <a href="#sdk-examples">Examples</a> · <a href="#self-hosting">Self-hosting</a>
</p>

## Quickstart

**Anchor Cloud preview.** This is the planned hosted workflow. To run Anchor today, follow the [self-hosted quickstart](docs/local-quickstart.md).

### 1. Install

Install the release candidate from this repository: [TypeScript (`@trybacked/anchor`)](docs/typescript.md#install-from-this-repository) or [Python (`trybacked-anchor`)](docs/python.md#install-from-this-repository). Neither is published yet. The older npm `0.6.0` client is incompatible.

### 2. Get your API key

At launch, create a workspace in [Anchor Cloud](docs/cloud.md) and generate a key. Both SDKs read `ANCHOR_API_KEY` from your server environment. No Cloud URL is needed.

`ANCHOR_API_KEY=anchor_live_your_key` (placeholder)

### 3. Connect your data

Store a read-only PostgreSQL connection URL in `DATABASE_URL` and pass it to `anchor.connect()` once. Your agents never need the database password.

### 4. Build your ontology

`anchor.build()` starts a background job. Wait for `ready` before querying. Build during setup and after schema changes, not before each question.

### 5. Ask a question

Call `anchor.ask()` in natural language. Read the answer or inspect the generated SQL and rows behind it.

## SDK examples

### TypeScript

```ts
import Anchor from "@trybacked/anchor";

const anchor = new Anchor();
const source = await anchor.connect({
  url: process.env.DATABASE_URL!
});

const job = await anchor.build({ sourceId: source.id });
const build = await job.wait();
if (build.status !== "ready") {
  throw new Error(build.error ?? build.status);
}

const { answer } = await anchor.ask(
  "Which customers generate the most revenue?"
);
console.log(answer);
```

<details>
<summary>Python</summary>

```python
import os
from anchor import Anchor

with Anchor() as anchor:
    source = anchor.connect(url=os.environ["DATABASE_URL"])
    job = anchor.build(source_id=source.id)
    build = job.wait()
    if build.status != "ready":
        raise RuntimeError(build.error or build.status)
    print(anchor.ask("Which customers generate the most revenue?").answer)
```

</details>

## Core capabilities

| Capability | What you can do |
| --- | --- |
| Discover | Find tables, columns and keys automatically. |
| Build | Generate business concepts and relationships from your schema. |
| Search | Find relevant terms and their definitions. |
| Ask | Query business data in natural language. |
| Inspect | Trace terms to columns, relationships and generated SQL. |
| Export | Save the ontology as checksummed YAML. |
| Integrate | Give agents access through SDKs, REST or MCP. |

Discovery and export have been tested locally. Ontology generation, semantic search and answers are implemented but still need [end-to-end verification with real models](docs/acceptance.md).

## How it works

```mermaid
flowchart LR
    sources[Data Sources] --> anchor[Anchor] --> ontology[Shared Ontology] --> agents[AI Agents and Applications]
```

Does *net revenue* exclude pending orders and subtract refunds? Anchor links business definitions to the tables and columns behind them, so different agents can consult the same definition. [Explore the sample store](examples/README.md).

## Integrations

[TypeScript](docs/typescript.md) and [Python](docs/python.md) use the same [REST API](docs/api-reference.md). Connect Cursor or Claude Desktop through [five read-only MCP tools](docs/mcp.md), or manage builds and exports from the [CLI](docs/cli.md).

## Deployment options

| | [Anchor Cloud](docs/cloud.md) (Coming Soon) | [Self-hosted](docs/self-host.md) |
| --- | --- | --- |
| Infrastructure | Managed | Your own |
| Setup | API key | Docker Compose |
| Model configuration | Managed | Configurable |
| SDKs | TypeScript and Python | TypeScript and Python |
| REST API | v1 | v1 |
| MCP | Read-only tools | Read-only tools |
| Updates | Managed | Manual |

## Self-hosting

Run one trusted workspace with one PostgreSQL source, without a Backed account. From the repository root with [Docker Compose prerequisites](docs/self-host.md) installed:

```sh
docker compose up -d --wait
```

[Connect the demo database](docs/local-quickstart.md) or configure [model providers](docs/self-host.md#enable-inference-deliberately) and [database permissions](docs/sources.md).

## Documentation

[Documentation index](docs/README.md) · [Core concepts](docs/concepts.md) · [OpenAPI](docs/openapi.json) · [Architecture](docs/architecture.md) · [Security](docs/security.md)

## Contributing

Start with the [development guide](CONTRIBUTING.md). Include a test for behavior changes and update the relevant SDK examples.

## License and acknowledgements

© 2026 [Backed](https://backed.app). Licensed under [Apache-2.0](LICENSE). Anchor embeds [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology/tree/48dd4938aacaa8d8a80b87399cb5247abed94058), an independent upstream project. No NVIDIA affiliation or endorsement is implied. [Notices](NOTICE).
