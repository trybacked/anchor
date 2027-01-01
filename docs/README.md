# Anchor documentation

Anchor builds a business ontology from your database and your documents with the model you
choose, and serves it to agents. New here? Start with the [quickstart](quickstart.md).

## Start

| | |
| --- | --- |
| [Quickstart](quickstart.md) | Run the stack, connect a database, add a PDF, choose a model, build and ask. |
| [Concepts](concepts.md) | Terms, relationships, metrics, rules and evidence. How a build works. |
| [Examples](../examples/README.md) | A synthetic store, its policy and runnable scripts. |
| [Evidence](../benchmarks/README.md) | When agents answer better with Anchor, when they do not, and how to repeat the test. |

## Build ontologies

| | |
| --- | --- |
| [Models](models.md) | Connect an OpenAI or Anthropic key, choose the model, use a compatible endpoint. What is sent. |
| [Documents](documents.md) | PDF, Word, PowerPoint, Excel, HTML, Markdown. How definitions are grounded. |
| [Sources](sources.md) | PostgreSQL reader requirements and the checks a source must pass. |
| [Ontology format](ontology-format.md) | The `anchor.ontology/v1` document, field by field. |
| [The engine](engine.md) | Use the engine as a Python library or CLI, without a server. |

## Integrate

| | |
| --- | --- |
| [REST API](api.md) | Every operation, errors, pagination, streaming. [OpenAPI](openapi.json). |
| [Python SDK](python.md) · [TypeScript SDK](typescript.md) | Typed clients with the same wire protocol. |
| [CLI](cli.md) | The `anchor` command. |
| [MCP](mcp.md) | Three read-only tools for Cursor, Claude Desktop and other agents. |

## Operate

| | |
| --- | --- |
| [Self-hosting](self-hosting.md) | Compose, keys, rotation, backups, upgrades, scaling workers. |
| [Railway](railway.md) | One container and a managed PostgreSQL. |
| [Configuration](configuration.md) | Every environment variable. |
| [Multi-tenancy](multi-tenancy.md) | Many workspaces in one deployment, isolated by row-level security. |
| [Security](security.md) | What is protected, how, and what is not. |
| [Architecture](architecture.md) | Components, data flow and design decisions. |
| [Troubleshooting](troubleshooting.md) | Symptoms and fixes. |
| [Acceptance](acceptance.md) | Checks to run with a real provider key before production. |

## Anchor Cloud (Coming Soon)

[Cloud preview](cloud.md) · [Private gateway contract](cloud-integration.md) ·
[Launch checklist](cloud-launch-checklist.md)

## Project

[Upgrading from rc.1](../MIGRATION.md) · [Changelog](../CHANGELOG.md) ·
[Contributing](../CONTRIBUTING.md) · [Security policy](../SECURITY.md)
