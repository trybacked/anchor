# Changelog

All notable changes to Anchor. Package-specific notes live next to each package.

## 1.0.0-rc.2 (unreleased)

Anchor now has its own engine. See [MIGRATION.md](MIGRATION.md) to upgrade from rc.1.

### Added

- **Bring your own model.** Connect an OpenAI or Anthropic key, or any OpenAI-compatible
  endpoint, and choose the model per workspace (`/v1/settings/models`, `anchor models`) or for
  the whole server (`ANCHOR_LLM_*`). Keys are encrypted at rest and never returned. A key can be
  checked and its models listed before anything is saved.
- **Documents.** Build from PDF, Word, PowerPoint, Excel, HTML, Markdown and text, alone or
  together with a database. Every definition taken from a document carries a verbatim quote that
  is checked against the document.
- **Metrics and rules.** Models propose SQL for metrics; Anchor publishes it only after it
  passes a read-only gate and compiles against the source. Business rules are extracted from
  documents.
- **Deterministic mode.** Build without any model from the schema, the data and explicit
  glossary lines.
- **`anchor-engine`**: the engine as a standalone Python library and CLI.
- **Open ontology format** `anchor.ontology/v1`, documented field by field.
- Build progress, token usage and warnings on every build. `GET /v1/builds`.
- Separate worker processes with leases and crash recovery (`anchor-server worker`).
- Versioned schema migrations (`anchor-server migrate`).
- A sixth MCP tool, `list_metrics`.

### Changed

- The repository is a workspace of five packages with one test tree: `packages/engine`,
  `apps/server`, `packages/python`, `packages/typescript`, `packages/mcp`.
- One `Dockerfile` and `compose.yaml`. Stock PostgreSQL replaces the pgvector image.
- The ontology document, terms and relationships have new shapes.
- `anchor-diff` and snapshots work on the new format.

### Removed

- The embedded NVIDIA Auto Ontology engine and everything that supported it.

### Fixed

- Date and amount columns are no longer mistaken for phone numbers and withheld from samples.
- A document's file type is detected from its content and name, not from the client's
  platform-dependent guess.

## 1.0.0-rc.1

Headless single-workspace API over NVIDIA Auto Ontology, Python and TypeScript SDKs, CLI, MCP,
multi-tenant mode. See `git show abec054:README.md`.
